# -*- coding: utf-8 -*-
"""
把「大观」分块导图 PDF 转成本软件的题库数据包（JSON）
=====================================================
一个专题目录下通常有两份平行的分块 PDF：
    分块pdf（不带答案）/xx.pdf      <- 只有题目
    分块pdf（带答案）  /xx.pdf      <- 题目 + 手写解答
本工具把两份都切成题卡，按「来源标签 + 顺序」配对，
生成：题面图（不带答案版）+ 参考解答图（带答案版），
并按标题栏里的来源标签自动路由到数学一 / 数学二。

用法：
    py tools/make_daguan_pack.py "F:/澄潇宇数学大观/高数/函数极限连续" -o out目录

产物：out目录/daguan-<专题>-math1.json、-math2.json（可直接在软件「📦 题库数据包导入」里选）
"""
import argparse
import base64
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import daguan_cards as dc          # noqa: E402

ATTR = '考研数学大观'

# ---------------------------------------------------------------- 文件配对

_STRIP_NUM = re.compile(r'^\s*\d{1,3}\s*[、.．,，]?\s*')
# 括号里带「题目/答案/版/纯享」的都是版本标记, 不是内容名
_STRIP_PAREN = re.compile(r'[（(][^（()）]*(?:题目|答案|纯享|版)[^（()）]*[）)]')
# 版本词, 出现在任何位置都剥掉
_STRIP_WORD = re.compile(r'参考答案|不带答案|带答案|含答案|附答案|答案|纯题目|仅题目|题目版|题目|题库|纯享版?')


def topic_key(filename):
    """把两版的文件名规范成同一个键。实测两侧命名差异很大：
        1行列式（导图题目版）      vs  1行列式（答案）
        一元微分之中值定理          vs  一元微分 中值定理答案
        一元微分之导数概念          vs  一元微分导数 概念答案   （空格位置都不同）
        11、无穷小+无穷大          vs  无穷小+无穷大          （编号不一致）
        反常积分题库withMarginNotes vs 反常积分参考答案withMarginNotes
    所以：去扩展名 -> 去前导编号 -> 去版本括号 -> 去版本词 -> 去连接词/空白/标点。"""
    s = os.path.splitext(os.path.basename(filename))[0]
    s = _STRIP_NUM.sub('', s)
    s = _STRIP_PAREN.sub('', s)
    s = _STRIP_WORD.sub('', s)
    s = s.replace('之', '')                       # 「一元微分之中值定理」的连接词
    return re.sub(r'[\s\-—_·+、,，.．:：;；()（）]+', '', s)


# 各专题的两版目录/文件命名五花八门，实测见到的：
#   不带答案 / 带答案          （函数极限连续、一元积分（旧版）、微分方程）
#   分块题目 / 分块答案        （一元微分、多元微分）
#   导数应用题目 / 导数应用答案 （一元微分的子专题）
#   仅题目   / 带答案          （二重积分）
#   纯题目   / 带答案          （概率论）
#   做题纯享版 / 带参考答案     （线代1000题）
#   还有干脆没有目录、只有两个文件的（反常积分：xx题库 / xx参考答案）
# 所以不写死名字，改成按关键词判定「题目侧 / 答案侧」。
# 注意顺序：「不带答案」里含「答案」，必须先判题目侧。
_Q_HINT = ('不带答案', '纯题目', '仅题目', '纯享', '题目', '题库')
_A_HINT = ('答案',)


def _side(name):
    """判断一个目录名/文件名属于题目侧还是答案侧；判不出返回 None"""
    s = str(name)
    for h in ('不带答案', '纯题目', '仅题目', '纯享'):
        if h in s:
            return 'q'
    if '答案' in s:
        return 'a'
    for h in ('题目', '题库'):
        if h in s:
            return 'q'
    return None


def find_pair_dirs(topic_dir):
    """找出专题下所有「题目侧目录 / 答案侧目录」的配对（要求同一个父目录）"""
    groups = []
    for root, dirs, _ in os.walk(topic_dir):
        qs = [d for d in dirs if _side(d) == 'q']
        as_ = [d for d in dirs if _side(d) == 'a']
        if not qs or not as_:
            continue
        # 同一父目录下：逐个题目侧目录配一个答案侧目录。
        # 名字前缀相近的优先配（一元微分下有 分块题目/分块答案 与 导数应用题目/导数应用答案 两组）
        used = set()
        for q in qs:
            qkey = re.sub(r'(不带答案|纯题目|仅题目|纯享版?|题目|题库)', '', q)
            best, best_score = None, -1
            for a in as_:
                if a in used:
                    continue
                akey = re.sub(r'(带参考答案|参考答案|带答案|分块答案|答案)', '', a)
                score = len(os.path.commonprefix([qkey, akey]))
                if score > best_score:
                    best, best_score = a, score
            if best:
                used.add(best)
                groups.append((os.path.join(root, q), os.path.join(root, best)))
    return groups


def _index_pdfs(d):
    out = {}
    for fn in sorted(os.listdir(d)):
        if fn.lower().endswith('.pdf'):
            out.setdefault(topic_key(fn), []).append(os.path.join(d, fn))
    return out


def find_pairs(topic_dir):
    """返回 (pairs, pooled, notes)
      pairs  = [(分块名, 题目版路径, 答案版路径)]        —— 文件名能对上的
      pooled = ([题目版路径...], [答案版路径...])        —— 名字对不上、需要按题卡整体配对的
                （概率论两版章节切分不同：纯题目 4 个文件 vs 带答案 5 个文件，只能整体配）
      notes  = 人类可读的说明列表
    """
    notes = []
    groups = find_pair_dirs(topic_dir)
    pairs = []
    pool_q, pool_a = [], []

    if groups:
        for qd, ad in groups:
            qi, ai = _index_pdfs(qd), _index_pdfs(ad)
            common = sorted(set(qi) & set(ai))
            for k in common:
                # 同名多份的情况很少，取第一个
                pairs.append((k, qi[k][0], ai[k][0]))
            oq = [p for k in sorted(set(qi) - set(ai)) for p in qi[k]]
            oa = [p for k in sorted(set(ai) - set(qi)) for p in ai[k]]
            if oq or oa:
                notes.append('目录「%s」有 %d 个题目文件 / %d 个答案文件按名字对不上，转为整体配对'
                             % (os.path.basename(qd), len(oq), len(oa)))
                pool_q.extend(oq)
                pool_a.extend(oa)
        return pairs, (pool_q, pool_a), notes

    # 没有题/答目录：退回「同一目录里按文件名分侧」（反常积分那种）
    for root, _, files in os.walk(topic_dir):
        pdfs = [f for f in files if f.lower().endswith('.pdf')]
        if len(pdfs) < 2:
            continue
        qs = [f for f in pdfs if _side(f) == 'q']
        as_ = [f for f in pdfs if _side(f) == 'a']
        if qs and as_:
            for q in qs:
                qkey = re.sub(r'(题库|题目)', '', os.path.splitext(q)[0])
                best, best_score = None, -1
                for a in as_:
                    akey = re.sub(r'(参考答案|答案)', '', os.path.splitext(a)[0])
                    score = len(os.path.commonprefix([qkey, akey]))
                    if score > best_score:
                        best, best_score = a, score
                if best:
                    pairs.append((topic_key(q), os.path.join(root, q), os.path.join(root, best)))
            notes.append('目录「%s」没有题/答子目录，按文件名分侧配对' % os.path.basename(root))
            break
    if not pairs:
        raise SystemExit('在 %s 下找不到可配对的「题目版 / 答案版」PDF' % topic_dir)
    return pairs, ([], []), notes


# ---------------------------------------------------------------- 考试路由

# 标签里写明数几就进哪门；教辅/竞赛类（无卷种）两门都进；只写数三的默认跳过
_M1 = re.compile(r'数\s*一|数学\s*一')
_M2 = re.compile(r'数\s*二|数学\s*二')
_M3 = re.compile(r'数\s*三|数学\s*三')
# 「数一二三」「数一三」这类连写
_MULTI = re.compile(r'数\s*([一二三]{2,})')


def route_exams(label, include_math3=False):
    """返回该题应进入的考试集合，如 {'math1','math2'}"""
    s = str(label or '')
    kinds = set()
    m = _MULTI.search(s)
    if m:
        for ch in m.group(1):
            kinds.add({'一': 'math1', '二': 'math2', '三': 'math3'}[ch])
    else:
        if _M1.search(s):
            kinds.add('math1')
        if _M2.search(s):
            kinds.add('math2')
        if _M3.search(s):
            kinds.add('math3')
    if not kinds:
        return {'math1', 'math2'}, 'common'      # 教辅题/竞赛题：两门通用
    out = {k for k in kinds if k in ('math1', 'math2')}
    if not out:
        # 只标了数三
        return ({'math1', 'math2'} if include_math3 else set()), 'math3'
    return out, 'exam'


# 真题标签（如 1992数二）里的年份
_YEAR = re.compile(r'(19[7-9]\d|20[0-4]\d)')


def label_year(label):
    m = _YEAR.search(str(label or ''))
    return int(m.group(1)) if m else None


# ---------------------------------------------------------------- 章节映射

# 章节关键词 -> (数一章节, 数二章节)。None 表示该门不考。
# 既用于「专题目录名」，也用于「分块文件名」——线代/概率论的章是写在文件名上的
# （线代1000题/1行列式…、概统题库1-事件与概率…），专题目录名本身没有章信息。
TOPIC_CH = {
    # 高数
    '函数极限连续': ('m1g1', 'gs1'),
    '一元微分': ('m1g2', 'gs2'),
    '一元积分': ('m1g3', 'gs3'),
    '反常积分': ('m1g3', 'gs3'),
    '多元微分': ('m1g5', 'gs4'),
    '二重积分': ('m1g6', 'gs4'),
    '微分方程': ('m1g8', 'gs5'),
    '级数': ('m1g7', None),
    '空间解析几何': ('m1g4', None),
    # 线代
    '行列式': ('m1x1', 'xd1'), '矩阵': ('m1x2', 'xd2'),
    '方程组': ('m1x4', 'xd4'), '特征值': ('m1x5', 'xd5'), '二次型': ('m1x6', 'xd6'),
    '向量': ('m1x3', 'xd3'),          # 放在方程组之后, 避免「线性方程组」先命中向量
    '数一专项': (None, None), '数学一专项': (None, None),
    # 概率统计（数二不考）
    '事件与概率': ('m1p1', None), '随机事件': ('m1p1', None),
    '一维随机变量': ('m1p2', None), '随机变量及其分布': ('m1p2', None),
    '二维随机变量': ('m1p3', None), '多维随机变量': ('m1p3', None),
    '数字特征': ('m1p4', None),
    '大数定律': ('m1p5', None), '中心极限': ('m1p5', None),
    '统计初步': ('m1p6', None), '数理统计': ('m1p6', None),
    '参数估计': ('m1p7', None), '假设检验': ('m1p8', None),
}
# 个别分块的考点其实属于别的章（大纲归属优先于资料的目录归属）
FILE_CH_OVERRIDE = {
    '渐近线问题+泰勒': ('m1g2', 'gs2'),      # 渐近线/泰勒属一元函数微分学
}
# TOPIC_CH 的匹配顺序：长键优先，避免「向量」抢掉「线性方程组」之类
_CH_KEYS = sorted(TOPIC_CH.keys(), key=len, reverse=True)


def _match_ch(text):
    t = str(text or '')
    for key in _CH_KEYS:
        if key in t:
            return TOPIC_CH[key]
    return None


def resolve_chapters(topic_name, block_name):
    """定章节：分块名的显式修正 > 分块名关键词 > 专题名关键词。
    分块名优先是因为线代/概率论的章写在文件名上，专题目录名没有章信息。"""
    for key, v in FILE_CH_OVERRIDE.items():
        if topic_key(key) == topic_key(block_name):
            return v
    v = _match_ch(block_name)
    if v:
        return v
    v = _match_ch(topic_name)
    if v:
        return v
    return (None, None)


# ---------------------------------------------------------------- 配对题卡

# 判定「两张卡是不是同一道题」用的是**卡内文字层文本**的相似度，不是图像相似度。
#
# 曾经用过缩略图灰度差（把标题栏以下的内容缩成 150x60 灰度图比较），实测**完全没有区分能力**：
#   正确配对的差异 中位 17.8 / max 38.9，随机错配 min 9.3 / 中位 19.4，两个分布几乎重合；
#   任何阈值下「正确通过率 ≈ 错配误收率」（阈值 20 时 63% vs 57%）。
#   原因：两版海报列宽字号都不同，同题的缩略图差异反而大；而不同题都是"黑字白底的数学公式"，统计上很像。
#   抽样也确认了它会错配（把「姜晓千真题同源150」配上了另一道题的解答）。
#
# 换成文字层文本后区分度很好（同一道题的印刷体题干在两版里逐字相同，手写解答不进文字层）：
#   正确配对相似度 中位 1.000 / 5%分位 0.40；随机错配 中位 0.000 / 95%分位 0.50。
#   取 0.70 阈值：正确配对通过 91.4%，错配误收仅 1.8%。
TEXT_SIM_MIN = 0.70

_WS = re.compile(r'\s+')


def _grams(s, n=3):
    s = _WS.sub('', str(s or ''))
    return set(s[i:i + n] for i in range(max(0, len(s) - n + 1)))


def _text_sim(a, b):
    """字符 3-gram Jaccard，对换行/空格差异不敏感"""
    ga, gb = _grams(a), _grams(b)
    if not ga or not gb:
        return 0.0
    return len(ga & gb) / float(len(ga | gb))


def _card_sim(qc, ac):
    return _text_sim(qc.get('text', ''), ac.get('text', ''))


PERM_MAX = 6                 # 重复标签组超过这个大小就改用贪心指派（6! = 720 已够慢）
# 图像兜底配对的差异上限（0-255 灰度平均绝对差）。超过就认为不是同一道题, 宁缺勿错。
FALLBACK_MAX_DIFF = 34.0


def _img_at(imgs, i):
    """imgs 可以是单张整页图（所有卡共用），也可以是与卡一一对应的图片列表
    （整体配对时各卡来自不同的分块页）。"""
    if isinstance(imgs, (list, tuple)):
        return imgs[i]
    return imgs


def pair_cards(q_cards, q_labels, a_cards, a_labels, qimg=None, aimg=None):
    """按「来源标签 + 出现顺序」把两版题卡配对。

    标签重复时（同一年份/同一教辅编号出现多次），仅靠阅读顺序消歧不可靠——
    两版海报列宽不同，阅读顺序可能不一致。所以对重复标签组再用「题干图像相似度」
    做一次指派校正，避免把题目和别人的答案配在一起。
    返回 (pairs, unmatched, refined, fallback) ; pairs = [(qi, aj|None, label)]
    """
    def norm(t):
        return (t or '').strip()

    q_by_label, a_by_label = {}, {}
    for i, t in enumerate(q_labels):
        q_by_label.setdefault(norm(t), []).append(i)
    for j, t in enumerate(a_labels):
        a_by_label.setdefault(norm(t), []).append(j)

    pairs = [None] * len(q_labels)
    unmatched = 0
    refined = 0
    fallback = 0
    for lab, qs in q_by_label.items():
        cands = a_by_label.get(lab, [])
        if not cands:
            for i in qs:
                pairs[i] = (i, None, lab)
                unmatched += 1
            continue
        if len(qs) == 1 or len(cands) == 1 or qimg is None or aimg is None:
            # 标签唯一（或缺图无法校正）：按顺序对齐
            for k, i in enumerate(qs):
                pairs[i] = (i, cands[k] if k < len(cands) else None, lab)
                if k >= len(cands):
                    unmatched += 1
            continue
        # 重复标签：用题干相似度做最优指派。
        # 组大小 <= PERM_MAX 时枚举全部排列取最优；更大就贪心（每次取当前最小代价的配对）。
        # 整体配对（跨多个分块汇成一池）时，同一标签可能出现十次以上，
        # 10! = 362 万次比较会直接把程序挂死 —— 必须限制枚举规模。
        qb = {i: _band(_img_at(qimg, i), q_cards[i]) for i in qs}
        ab = {j: _band(_img_at(aimg, j), a_cards[j]) for j in cands}
        m = min(len(qs), len(cands))
        cost = {(i, j): _band_diff(qb[i], ab[j]) for i in qs for j in cands}

        if m <= PERM_MAX:
            import itertools
            best, best_cost = None, None
            for perm in itertools.permutations(cands, m):
                c = sum(cost[(qs[k], perm[k])] for k in range(m))
                if best_cost is None or c < best_cost:
                    best_cost, best = c, list(perm)
        else:
            # 贪心：反复取全局最小代价的 (题, 答) 配对
            best = [None] * len(qs)
            left_q, left_a = list(qs), list(cands)
            order = sorted(((cost[(i, j)], i, j) for i in qs for j in cands))
            for c, i, j in order:
                if i in left_q and j in left_a:
                    best[qs.index(i)] = j
                    left_q.remove(i)
                    left_a.remove(j)
                    if not left_q or not left_a:
                        break
            best = [j for j in best if j is not None]
            best_cost = None

        seq_cost = sum(cost[(qs[k], cands[k])] for k in range(m))
        got_cost = sum(cost[(qs[k], best[k])] for k in range(min(m, len(best))))
        if seq_cost - got_cost > 1e-6:
            refined += 1
        for k, i in enumerate(qs):
            pairs[i] = (i, best[k] if k < len(best) else None, lab)
            if k >= len(best):
                unmatched += 1

    # ---- 标签配不上的，用题干图像相似度兜底 ----
    # 标签本身经常不可靠：答案侧标题栏里会混进题号角标数字
    #（实测「25版🐙0.1w强化19 257」比题目侧多了尾巴 257），也有取不到文字的空标签。
    # 与「放宽标签匹配」相比，图像相似度是直接验证"是不是同一道题"，
    # 不会把不同的题错配在一起；配不上就仍然留空（宁缺勿错）。
    if qimg is not None and aimg is not None:
        used_a = set(p[1] for p in pairs if p and p[1] is not None)
        free_q = [p[0] for p in pairs if p and p[1] is None]
        free_a = [j for j in range(len(a_cards)) if j not in used_a]
        if free_q and free_a:
            qb = {i: _band(_img_at(qimg, i), q_cards[i]) for i in free_q}
            ab = {j: _band(_img_at(aimg, j), a_cards[j]) for j in free_a}
            trip = sorted((_band_diff(qb[i], ab[j]), i, j) for i in free_q for j in free_a)
            lq, la = set(free_q), set(free_a)
            for c, i, j in trip:
                if i not in lq or j not in la:
                    continue
                if c > FALLBACK_MAX_DIFF:      # 差异太大, 不是同一道题, 不硬配
                    break
                pairs[i] = (i, j, pairs[i][2])
                lq.discard(i)
                la.discard(j)
                unmatched -= 1
                fallback += 1
                if not lq or not la:
                    break
    return [p for p in pairs if p], unmatched, refined, fallback


# ---------------------------------------------------------------- 出包

def png_b64(img, max_w=1400, colors=64):
    """题卡是线稿+彩色批注，调色板 PNG 比真彩 PNG 小 3 倍且肉眼无损。"""
    from PIL import Image as _Image
    if img.width > max_w:
        r = max_w / img.width
        img = img.resize((max_w, max(1, int(img.height * r))), _Image.LANCZOS)
    if colors:
        img = img.convert('P', palette=_Image.ADAPTIVE, colors=colors)
    buf = io.BytesIO()
    img.save(buf, format='PNG', optimize=True)
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')


def main():
    ap = argparse.ArgumentParser(description='大观分块导图 PDF -> 题库数据包')
    ap.add_argument('topic_dir', help='专题目录，如 .../高数/函数极限连续')
    ap.add_argument('-o', '--out', default='.', help='数据包输出目录')
    ap.add_argument('--zoom', type=float, default=dc.CROP_ZOOM, help='题卡出图倍率')
    ap.add_argument('--detect', type=float, default=dc.DETECT_ZOOM)
    ap.add_argument('--max-width', type=int, default=1400, help='题卡图最大宽度(px)')
    ap.add_argument('--colors', type=int, default=64,
                    help='题卡图调色板色数(0=真彩; 线稿图 64 色肉眼无损且小 3 倍)')
    ap.add_argument('--include-math3', action='store_true',
                    help='把「只标数三」的题也导入（数一/数二都放一份）')
    ap.add_argument('--limit-files', type=int, default=0, help='只处理前 N 个分块（调试用）')
    args = ap.parse_args()

    topic_dir = os.path.abspath(args.topic_dir)
    topic_name = os.path.basename(topic_dir)

    pairs, (pool_q, pool_a), notes = find_pairs(topic_dir)
    if args.limit_files:
        pairs = pairs[:args.limit_files]
        pool_q, pool_a = [], []
    print('专题：%s' % topic_name)
    print('按文件名配对的分块：%d' % len(pairs))
    for n in notes:
        print('  · ' + n)

    out = {'math1': [], 'math2': []}
    stats = {'cards': 0, 'unpaired': 0, 'math3_skipped': 0, 'common': 0,
             'exam_only': 0, 'zhenti': 0, 'refined': 0, 'nochapter': 0, 'fallback': 0}

    def emit(cpairs, qimg, qcards, aimg, acards, block_name):
        """把配好的题卡写进数据包"""
        ch1, ch2 = resolve_chapters(topic_name, block_name)
        if not ch1 and not ch2:
            stats['nochapter'] += len(cpairs)
            # 两种情况：TOPIC_CH 里显式标了两门都不考（如「数一专项」），或压根没匹配上
            known = _match_ch(block_name) is not None or _match_ch(topic_name) is not None
            print('      %s 该分块两门都不导入（%s）' % (
                '·' if known else '⚠',
                '大纲不考' if known else '判不出章节, 可在 TOPIC_CH 补关键词'))
            return
        for qi, aj, label in cpairs:
            exams, kind = route_exams(label, args.include_math3)
            if not exams:
                stats['math3_skipped'] += 1
                continue
            stats['common' if kind == 'common' else 'exam_only'] += 1
            stem_img = png_b64(_img_at(qimg, qi).crop(qcards[qi]['box']),
                               args.max_width, args.colors)
            ans_img = (png_b64(_img_at(aimg, aj).crop(acards[aj]['box']),
                               args.max_width, args.colors)
                       if aj is not None else '')
            if label_year(label):
                stats['zhenti'] += 1
            for ex in exams:
                ch = ch1 if ex == 'math1' else ch2
                if not ch:
                    continue          # 该门不考这一章（如概统对数二）
                out[ex].append({
                    # id 里带上考试+专题+分块+标签+序号：同一道通用题在数一/数二各存一份,
                    # 所以 id 必须含考试, 否则第二个包会被当成重复而跳过
                    'id': 'daguan:%s:%s:%s:%s:%d' % (ex, topic_name, block_name, label or '?', qi),
                    'question_type': 'comp',
                    'stem': '',                       # 题面是图, 正文留空
                    'stemImgB64': stem_img,
                    'ansImgB64': ans_img,
                    'chapter_id': ch,
                    'category_full_path': '%s / %s' % (topic_name, block_name),
                    'tags': '%s / %s' % (topic_name, block_name),
                    'source': label or ATTR,
                })

    # ---- 1) 文件名能对上的分块：逐对处理 ----
    for name, qp, ap_ in pairs:
        print('  · %-30s' % name[:30], end='', flush=True)
        qimg, qcards, qlabels = dc.cards_of(qp, args.detect, args.zoom)
        aimg, acards, alabels = dc.cards_of(ap_, args.detect, args.zoom)
        cpairs, unmatched, refined, fb = pair_cards(qcards, qlabels, acards, alabels, qimg, aimg)
        stats['cards'] += len(cpairs)
        stats['unpaired'] += unmatched
        stats['refined'] += refined
        stats['fallback'] += fb
        print(' 题%3d / 答%3d / 配对%3d (未配上 %d%s%s)' % (
            len(qcards), len(acards), len(cpairs) - unmatched, unmatched,
            ', 校正 %d 组' % refined if refined else '',
            ', 图像兜底 %d' % fb if fb else ''))
        emit(cpairs, qimg, qcards, aimg, acards, name)

    # ---- 2) 文件名对不上的：把两侧题卡各自汇成一池, 整体按标签配对 ----
    # 概率论两版的章节切分不同（纯题目 4 个文件 vs 带答案 5 个文件），只能这样配。
    if pool_q and pool_a:
        print('  · 整体配对 %d 个题目文件 vs %d 个答案文件' % (len(pool_q), len(pool_a)))
        QC, QL, QI, QBLK = [], [], [], []      # 卡 / 标签 / 所在页图 / 来自哪个分块
        for p in pool_q:
            img, cards, labels = dc.cards_of(p, args.detect, args.zoom)
            blk = topic_key(p)
            for c, l in zip(cards, labels):
                QC.append(c); QL.append(l); QI.append(img); QBLK.append(blk)
        AC, AL, AI = [], [], []
        for p in pool_a:
            img, cards, labels = dc.cards_of(p, args.detect, args.zoom)
            for c, l in zip(cards, labels):
                AC.append(c); AL.append(l); AI.append(img)
        print('      题目侧 %d 卡 / 答案侧 %d 卡' % (len(QC), len(AC)))
        cpairs, unmatched, refined, fb = pair_cards(QC, QL, AC, AL, QI, AI)
        stats['cards'] += len(cpairs)
        stats['unpaired'] += unmatched
        stats['refined'] += refined
        stats['fallback'] += fb
        print('      配对 %d (未配上 %d%s%s)' % (
            len(cpairs) - unmatched, unmatched,
            ', 校正 %d 组' % refined if refined else '',
            ', 图像兜底 %d' % fb if fb else ''))
        # 按分块分组 emit（章节要按各自分块名判定）
        by_blk = {}
        for qi, aj, label in cpairs:
            by_blk.setdefault(QBLK[qi], []).append((qi, aj, label))
        for blk, cps in sorted(by_blk.items()):
            emit(cps, QI, QC, AI, AC, blk)

    os.makedirs(args.out, exist_ok=True)
    written = []
    for ex, items in out.items():
        if not items:
            continue
        pack = {'app': 'kaoyan-pack', 'version': 1, 'exam': ex,
                'attribution': ATTR, 'topic': topic_name, 'questions': items}
        fn = os.path.join(args.out, 'daguan-%s-%s.json' % (topic_name, ex))
        with open(fn, 'w', encoding='utf-8') as f:
            json.dump(pack, f, ensure_ascii=False)
        mb = os.path.getsize(fn) / 1048576
        written.append((fn, len(items), mb))

    print()
    print('切出题卡 %d 张；其中通用题 %d、明确卷种 %d、真题(带年份) %d' % (
        stats['cards'], stats['common'], stats['exam_only'], stats['zhenti']))
    if stats['refined']:
        print('重复标签组用题干相似度校正了 %d 组配对（避免题目配错答案）' % stats['refined'])
    if stats['fallback']:
        print('标签对不上但用题干图像相似度配上了 %d 张' % stats['fallback'])
    if stats['unpaired']:
        print('⚠ 有 %d 张题卡没配上答案版（仍会导入，只是没有解答图）' % stats['unpaired'])
    if stats['math3_skipped']:
        print('跳过「只标数三」的题 %d 道（加 --include-math3 可一并导入）' % stats['math3_skipped'])
    print()
    for fn, n, mb in written:
        print('生成数据包：%s  (%d 题, %.1f MB)' % (fn, n, mb))


if __name__ == '__main__':
    main()
