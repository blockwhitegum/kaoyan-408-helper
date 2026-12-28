# -*- coding: utf-8 -*-
"""
导图海报切卡模块
================
「大观」题库的分块 PDF 是单页看板式导图：整页铺着上百张题卡，每张卡以一条
饱和蓝色标题栏开头（栏内文字是题目来源，如「1992数二」「880第一章综合填空2」）。

本模块把这样一页切成一张张题卡，并取出每张卡的来源标签。
被 make_daguan_pack.py 调用，也可单独运行做可视化检查：

    py tools/daguan_cards.py "某个分块.pdf" --out 预览目录
"""
import os
import re
import sys
import unicodedata

import numpy as np
import pypdfium2 as pdfium
from PIL import Image, ImageDraw

# ---------------------------------------------------------------- 参数

DETECT_ZOOM = 2.0           # 版式检测用低倍率就够, 快
CROP_ZOOM = 5.0             # 题卡只有约 65pt 宽, 出图要高倍率才清晰
DEFAULT_ZOOM = CROP_ZOOM

MIN_BAR_WIDTH_PT = 24.0     # 标题栏最小宽度(pt)
MIN_BAR_HEIGHT_PT = 2.5     # 标题栏最小高度(pt)
MIN_CARD_HEIGHT_PT = 12.0   # 太矮的不算题卡
# 实测：卡与卡之间的空白最大仅 ~9pt，而卡内（题目↔手写解答）空白 95% 分位就有 6pt，
# 两者重叠，无法用阈值区分。所以卡片下边界一律以「下一张卡的标题栏」为准；
# 只有每列最后一张卡没有下一张，才用空白规则收尾——它到页脚的空白有 195pt 以上，很好区分。
GAP_LAST_PT = 12.0
OVERLAP_MIN = 0.6           # 两行蓝段属于同一条标题栏所需的横向重叠比


def _blue_mask(arr):
    """题卡标题栏的蓝色横条。

    实测标题栏用色跨度很大：深蓝 (0,62,179)、中蓝 (173,210,255)、更浅的蓝 (205,226,251)。
    条件必须宽到覆盖最浅的一档——漏检会让上一张卡的下边界越过它、把两三张卡粘成一张。
    但也不能放成"任何彩色"：那样卡内的彩色角标、高亮公式都会被当成标题栏，
    实测会产生近千对重叠框。所以仍然锁定蓝色调（b 明显大于 r 和 g）。
    """
    a = arr[:, :, :3].astype(np.int16)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    return (b > 150) & ((b - r) >= 40) & ((b - g) >= 14) & (r < 235)


def _row_runs(mask_row, min_w):
    """一行里连续 True 的区间 [(x0, x1), ...]"""
    idx = np.flatnonzero(np.diff(np.concatenate(([0], mask_row.view(np.int8), [0]))))
    out = []
    for a, b in zip(idx[0::2], idx[1::2]):
        if b - a >= min_w:
            out.append((int(a), int(b - 1)))
    return out


def find_headers(img, zoom):
    """找出所有蓝色标题栏，返回 [{x0,x1,top,bot}]（图像像素坐标）。
    用「横向重叠度」把纵向相邻的蓝段并成一条栏，与缩放倍率无关。"""
    arr = np.asarray(img)
    H, W = arr.shape[:2]
    mask = _blue_mask(arr)
    min_w = max(6, int(MIN_BAR_WIDTH_PT * zoom))
    min_h = max(2, int(MIN_BAR_HEIGHT_PT * zoom))

    open_bars = []      # 尚在延伸的栏
    done = []
    for y in range(H):
        runs = _row_runs(mask[y], min_w)
        still = []
        matched = set()
        for bar in open_bars:
            hit = None
            for k, (a, b) in enumerate(runs):
                if k in matched:
                    continue
                ov = min(bar['x1'], b) - max(bar['x0'], a) + 1
                if ov <= 0:
                    continue
                # 与较窄的一方比, 避免宽度差异过大时误判
                narrow = min(bar['x1'] - bar['x0'], b - a) + 1
                if ov / max(1, narrow) >= OVERLAP_MIN:
                    hit = k
                    break
            if hit is None:
                if y - bar['bot'] > 1:          # 断了
                    done.append(bar)
                else:
                    still.append(bar)
            else:
                a, b = runs[hit]
                matched.add(hit)
                bar['x0'] = min(bar['x0'], a)
                bar['x1'] = max(bar['x1'], b)
                bar['bot'] = y
                still.append(bar)
        for k, (a, b) in enumerate(runs):
            if k not in matched:
                still.append({'x0': a, 'x1': b, 'top': y, 'bot': y})
        open_bars = still
    done.extend(open_bars)

    # 两行（甚至三行）的标题栏：栏内白色文字会把中间若干行的蓝色打断，
    # 上面的逐行合并会把一条栏拆成上下两三段。拆出来的短段高度不够会被丢弃，
    # 于是卡片上边界落到第二行 —— 结果标题栏第一行既被切出画面、
    # 又让来源标签缺字（实测出现过 880第一章基础选择6 只剩「基础选择6」，
    # 甚至把「数一三」截成「数三」而改变考试路由）。
    # 所以这里再做一次「纵向相邻 + 左右对齐」的合并。
    # 阈值取 6pt：同一条栏的行间空隙远小于此，而两张卡的标题栏之间隔着整个卡身
    # （至少 MIN_CARD_HEIGHT_PT=12pt），不会被误并。
    gap_merge = max(2, int(6.0 * zoom))
    done.sort(key=lambda h: (h['x0'], h['top']))
    merged = []
    for h in done:
        hit = None
        for m in merged:
            ov = min(m['x1'], h['x1']) - max(m['x0'], h['x0']) + 1
            narrow = min(m['x1'] - m['x0'], h['x1'] - h['x0']) + 1
            if ov > 0 and ov / max(1, narrow) >= OVERLAP_MIN and \
                    0 <= h['top'] - m['bot'] <= gap_merge:
                hit = m
                break
        if hit is None:
            merged.append(dict(h))
        else:
            hit['x0'] = min(hit['x0'], h['x0'])
            hit['x1'] = max(hit['x1'], h['x1'])
            hit['top'] = min(hit['top'], h['top'])
            hit['bot'] = max(hit['bot'], h['bot'])
    merged = [h for h in merged if h['bot'] - h['top'] + 1 >= min_h]

    # 把每条栏的左右边界扩到蓝色的真实边界。
    # 逐行扫描时，栏左端可能因渐变/图标/反锯齿而未被计入，
    # 结果卡框比卡片本身窄，左侧内容被切掉（实测出现过标题栏 880第一章基础选择6
    # 只剩「基础选择6」、选项 (A) 也被切出画面）。
    # 做法：在栏所占的行范围内，取「任意一行为蓝」的列集合，
    # 再取包含原栏的那一段连续列 —— 列与列之间的白色装订沟自然会截住，不会串到邻列。
    for h in merged:
        band = mask[h['top']:h['bot'] + 1, :]
        if band.size == 0:
            continue
        colblue = band.any(axis=0)
        x0 = h['x0']
        while x0 - 1 >= 0 and colblue[x0 - 1]:
            x0 -= 1
        x1 = h['x1']
        while x1 + 1 < mask.shape[1] and colblue[x1 + 1]:
            x1 += 1
        h['x0'], h['x1'] = x0, x1
    return merged


def segment_cards(img, zoom=DETECT_ZOOM):
    """把整页切成题卡。返回 [{box:(x0,y0,x1,y1), header:(...)}]（img 的像素坐标）

    卡片上边 = 标题栏上边；左右 = 标题栏左右；下边：
      · 同列还有下一张卡 -> 取到下一张标题栏之前的最后一行墨迹（精确，含手写解答）
      · 该列最后一张卡   -> 用 GAP_LAST_PT 空白规则收尾，避免一路窜到页脚
    """
    arr = np.asarray(img)
    H, W = arr.shape[:2]
    bg = arr[2, 2].astype(np.int16)
    diff = np.abs(arr.astype(np.int16) - bg[None, None, :]).sum(axis=2)
    ink = diff > 40                      # 每个像素是否有内容
    gap_last = max(3, int(GAP_LAST_PT * zoom))
    min_card_h = max(6, int(MIN_CARD_HEIGHT_PT * zoom))

    # 按「横向重叠度」把标题栏聚成列。
    # 不能用 x0//固定像素 分列：同一视觉列里标题栏起点相差几个像素就会被分到两列，
    # 两列各自独立算下边界、互相越界，实测会产生上百对重叠框。
    headers = find_headers(img, zoom)
    headers.sort(key=lambda h: (h['x0'], h['top']))
    cols = []          # [{'x0','x1','items':[...]}]
    for h in headers:
        placed = False
        for c in cols:
            ov = min(c['x1'], h['x1']) - max(c['x0'], h['x0'])
            narrow = min(c['x1'] - c['x0'], h['x1'] - h['x0']) + 1
            if ov > 0 and ov / max(1, narrow) >= 0.5:
                c['x0'] = min(c['x0'], h['x0'])
                c['x1'] = max(c['x1'], h['x1'])
                c['items'].append(h)
                placed = True
                break
        if not placed:
            cols.append({'x0': h['x0'], 'x1': h['x1'], 'items': [h]})

    cards = []
    for ci, col in enumerate(cols):
        hs = sorted(col['items'], key=lambda h: h['top'])
        for i, h in enumerate(hs):
            is_last = (i + 1 >= len(hs))
            hard_limit = H if is_last else (hs[i + 1]['top'] - 1)
            x0, x1 = h['x0'], h['x1'] + 1
            strip = ink[h['bot'] + 1:hard_limit, x0:x1]
            if strip.size == 0:
                continue
            rows = strip.sum(axis=1) > 2     # 该行是否算有内容
            idx = np.flatnonzero(rows)
            if len(idx) == 0:
                continue
            if not is_last:
                last_ink = int(idx[-1])      # 边界由下一张卡给出, 直接取到最后一行
            else:
                last_ink = -1
                blank = 0
                for k, has in enumerate(rows):
                    if has:
                        last_ink = k
                        blank = 0
                    else:
                        blank += 1
                        if blank >= gap_last and last_ink >= 0:
                            break
                if last_ink < 0:
                    continue
            bottom = min(h['bot'] + 1 + last_ink + 1, H)
            if bottom - h['top'] >= min_card_h:
                cards.append({
                    'box': (x0, h['top'], x1, bottom),
                    'header': (x0, h['top'], x1, h['bot'] + 1),
                    'col': ci,
                })
    # 阅读顺序：先列（按列左边界）、再行
    col_x = {ci: cols[ci]['x0'] for ci in range(len(cols))}
    cards.sort(key=lambda c: (col_x.get(c['col'], c['box'][0]), c['box'][1]))
    return cards


# ---------------------------------------------------------------- 来源标签

# 来源写法很杂：1992数二 / 26版660数一二三第140题 / 880第一章综合填空2 /
# 900数二第一章B类1 / 姜晓千强化例题 / 全国大学生2021年竞赛题
LABEL_CLEAN = re.compile(r'\s+')


def norm_label(s):
    """标签归一化。

    实测部分 PDF（线代 1000 题最明显）的文字层用了**康熙部首异体字**：
    「2015数⼀」里的「⼀」是 U+2F00 KANGXI RADICAL ONE，不是常用的 U+4E00「一」；
    「⼆」是 U+2F06、「⾏」是 U+2F8F。这会让「数一/数二」的匹配全部失效——
    实测线代 885 张卡「明确卷种」识别数为 0，全被当成通用题灌进了两门考试。
    NFKC 规范化正好把这些兼容字符还原成常用汉字。
    """
    s = unicodedata.normalize('NFKC', str(s or ''))
    return re.sub(r'\s+', ' ', s).strip()


def card_labels(page, cards, zoom, page_h):
    """用文字层取每张卡标题栏内的文字作为来源标签"""
    tp = page.get_textpage()
    out = []
    for c in cards:
        hx0, hy0, hx1, hy1 = c['header']
        # 图像像素 -> PDF 点（PDF 原点在左下, y 向上）
        left = hx0 / zoom
        right = hx1 / zoom
        top = page_h - hy0 / zoom
        bottom = page_h - hy1 / zoom
        pad = 1.0
        try:
            t = tp.get_text_bounded(left=left - pad, bottom=bottom - pad,
                                    right=right + pad, top=top + pad) or ''
        except Exception:
            t = ''
        out.append(norm_label(LABEL_CLEAN.sub(' ', t)))
    return out


def card_texts(page, cards, zoom, page_h):
    """取每张卡**整体区域**的文字层文本。

    这是配对两版题卡最可靠的信号：同一道题的印刷体题干在题目版与答案版里逐字相同
    （答案版多出来的手写解答是图形，不进文字层）。
    比缩略图灰度相似度可靠得多——后者实测毫无区分能力：
    正确配对的差异中位 17.8、随机错配中位 19.4，分布几乎完全重叠。
    """
    tp = page.get_textpage()
    out = []
    for c in cards:
        x0, y0, x1, y1 = c['box']
        left, right = x0 / zoom, x1 / zoom
        top, bottom = page_h - y0 / zoom, page_h - y1 / zoom
        try:
            t = tp.get_text_bounded(left=left - 1, bottom=bottom - 1,
                                    right=right + 1, top=top + 1) or ''
        except Exception:
            t = ''
        out.append(norm_label(t))
    return out


def render_page(path, zoom=DEFAULT_ZOOM, page_index=0):
    """渲染指定页，返回 (PIL 图, 页宽pt, 页高pt, pdfium page 对象, doc)"""
    doc = pdfium.PdfDocument(path)
    page = doc[page_index]
    w, h = page.get_width(), page.get_height()
    img = page.render(scale=zoom).to_pil().convert('RGB')
    return img, w, h, page, doc


def cards_of(path, detect_zoom=DETECT_ZOOM, crop_zoom=CROP_ZOOM, page_index=0):
    """检测与出图分开：版式在低倍率上检测（快），题卡图在高倍率上裁（清晰）。

    返回 (crop_img, cards, labels)
      crop_img : 高倍率整页图
      cards    : box/header 已换算到 crop_img 的像素坐标
      labels   : 每张卡的来源标签（取自文字层）
    """
    doc = pdfium.PdfDocument(path)
    page = doc[page_index]
    page_h = page.get_height()

    big = page.render(scale=crop_zoom).to_pil().convert('RGB')
    ratio = detect_zoom / crop_zoom
    small = big.resize((max(1, int(big.width * ratio)),
                        max(1, int(big.height * ratio))), Image.LANCZOS)
    cards = segment_cards(small, detect_zoom)

    k = crop_zoom / detect_zoom
    for c in cards:
        for key in ('box', 'header'):
            x0, y0, x1, y1 = c[key]
            c[key] = (max(0, int(x0 * k)), max(0, int(y0 * k)),
                      min(big.width, int(round(x1 * k))),
                      min(big.height, int(round(y1 * k))))
    labels = card_labels(page, cards, crop_zoom, page_h)
    texts = card_texts(page, cards, crop_zoom, page_h)
    doc.close()
    for c, t in zip(cards, texts):
        c['text'] = t
    return big, cards, labels


# ---------------------------------------------------------------- 自检

def _main():
    import argparse
    ap = argparse.ArgumentParser(description='导图海报切卡自检')
    ap.add_argument('pdf')
    ap.add_argument('--out', default='.')
    ap.add_argument('--zoom', type=float, default=CROP_ZOOM, help='出图倍率')
    ap.add_argument('--detect', type=float, default=DETECT_ZOOM, help='检测倍率')
    ap.add_argument('--tiles', type=int, default=8, help='另存前 N 张卡做肉眼检查')
    a = ap.parse_args()

    img, cards, labels = cards_of(a.pdf, a.detect, a.zoom)
    print('页面渲染: %d x %d px (zoom=%.1f)' % (img.size[0], img.size[1], a.zoom))
    print('切出题卡: %d' % len(cards))
    hs = sorted(c['box'][3] - c['box'][1] for c in cards)
    ws = sorted(c['box'][2] - c['box'][0] for c in cards)
    if cards:
        print('卡宽 min %d 中位 %d max %d' % (ws[0], ws[len(ws) // 2], ws[-1]))
        print('卡高 min %d 中位 %d max %d' % (hs[0], hs[len(hs) // 2], hs[-1]))
        n_label = sum(1 for t in labels if t)
        print('取到来源标签: %d / %d' % (n_label, len(cards)))
        for t in labels[:12]:
            print('    ·', t[:60])

    os.makedirs(a.out, exist_ok=True)
    ann = img.copy()
    d = ImageDraw.Draw(ann)
    for c in cards:
        d.rectangle(c['box'], outline=(255, 0, 0), width=max(2, int(a.zoom)))
    ann.thumbnail((1600, 1600))
    p1 = os.path.join(a.out, 'seg_boxes.png')
    ann.save(p1)
    print('检测框图:', p1)

    if a.tiles and cards:
        tiles = [img.crop(c['box']) for c in cards[:a.tiles]]
        tw = max(t.width for t in tiles)
        th = sum(t.height + 10 for t in tiles)
        sheet = Image.new('RGB', (tw, th), 'white')
        y = 0
        for t in tiles:
            sheet.paste(t, (0, y))
            y += t.height + 10
        sheet.thumbnail((1000, 6000))
        p2 = os.path.join(a.out, 'seg_tiles.png')
        sheet.save(p2)
        print('样卡拼图:', p2)


if __name__ == '__main__':
    _main()
