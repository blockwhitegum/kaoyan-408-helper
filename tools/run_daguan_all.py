# -*- coding: utf-8 -*-
"""把大观资料里所有可切卡的专题一次跑完，生成题库数据包。

    py tools/run_daguan_all.py "F:/澄潇宇数学大观" -o packs

每个专题单独出包（daguan-<专题>-math1.json / -math2.json），
这样单包不会太大、也能分批导入。已存在的包默认跳过（断点续跑），加 --force 重跑。
"""
import argparse
import io
import os
import subprocess
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# 可切卡的专题（相对资料根目录）。A4知识点/模拟卷/预测卷是讲义与图片, 不在此列。
TOPICS = [
    r'高数\函数极限连续',
    r'高数\一元微分',
    r'高数\一元积分（旧版）',
    r'高数\反常积分【最新】！！！',
    r'高数\多元微分',
    r'高数\二重积分',
    r'高数\微分方程',
    r'线代\线代1000题（题库）',
    r'概率论（已完整更新）',          # 概统只进数一, 数二不考
]


def main():
    ap = argparse.ArgumentParser(description='批量生成大观题库数据包')
    ap.add_argument('root', help='资料根目录，如 F:/澄潇宇数学大观')
    ap.add_argument('-o', '--out', default='packs')
    ap.add_argument('--force', action='store_true', help='已有数据包也重新生成')
    ap.add_argument('--only', default='', help='只跑名字含该关键词的专题')
    ap.add_argument('--include-math3', action='store_true')
    ap.add_argument('--zoom', type=float, default=5.0)
    args = ap.parse_args()

    here = os.path.dirname(os.path.abspath(__file__))
    maker = os.path.join(here, 'make_daguan_pack.py')
    os.makedirs(args.out, exist_ok=True)

    todo = [t for t in TOPICS if not args.only or args.only in t]
    print('准备处理 %d 个专题，输出到 %s' % (len(todo), os.path.abspath(args.out)))
    print('=' * 72)

    results = []
    for i, rel in enumerate(todo, 1):
        d = os.path.join(args.root, rel)
        name = os.path.basename(d.rstrip('\\/'))
        if not os.path.isdir(d):
            print('[%d/%d] %-22s 目录不存在，跳过' % (i, len(todo), name[:22]))
            results.append((name, 'missing', 0, 0))
            continue
        made = [f for f in os.listdir(args.out)
                if f.startswith('daguan-%s-' % name) and f.endswith('.json')]
        if made and not args.force:
            mb = sum(os.path.getsize(os.path.join(args.out, f)) for f in made) / 1048576
            print('[%d/%d] %-22s 已有 %d 个包 (%.0f MB)，跳过（--force 可重跑）'
                  % (i, len(todo), name[:22], len(made), mb))
            results.append((name, 'cached', len(made), mb))
            continue

        print('[%d/%d] %-22s 开始…' % (i, len(todo), name[:22]), flush=True)
        cmd = [sys.executable, maker, d, '-o', args.out, '--zoom', str(args.zoom)]
        if args.include_math3:
            cmd.append('--include-math3')
        t0 = time.time()
        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        p = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8',
                           errors='replace', env=env)
        dt = time.time() - t0
        log = os.path.join(args.out, 'log-%s.txt' % name)
        with open(log, 'w', encoding='utf-8') as f:
            f.write((p.stdout or '') + '\n--- stderr ---\n' + (p.stderr or ''))
        if p.returncode != 0:
            print('        ✗ 失败（%.0fs），日志：%s' % (dt, log))
            tail = [l for l in (p.stdout or '').splitlines() if l.strip()][-3:]
            for l in tail:
                print('          ' + l)
            err = [l for l in (p.stderr or '').splitlines() if l.strip()][-3:]
            for l in err:
                print('          ! ' + l)
            results.append((name, 'fail', 0, 0))
            continue
        made = [f for f in os.listdir(args.out)
                if f.startswith('daguan-%s-' % name) and f.endswith('.json')]
        mb = sum(os.path.getsize(os.path.join(args.out, f)) for f in made) / 1048576
        # 摘要行
        for l in (p.stdout or '').splitlines():
            if l.startswith('切出题卡') or l.startswith('生成数据包') or '校正' in l or '未配上' in l:
                print('        ' + l.strip())
        print('        ✓ %.0fs，%d 个包 %.1f MB' % (dt, len(made), mb))
        results.append((name, 'ok', len(made), mb))

    print('=' * 72)
    ok = [r for r in results if r[1] in ('ok', 'cached')]
    print('完成 %d/%d，总包体积 %.1f MB' % (len(ok), len(results), sum(r[3] for r in ok)))
    for name, st, n, mb in results:
        print('  %-24s %-8s %d 包 %.1f MB' % (name[:24], st, n, mb))


if __name__ == '__main__':
    main()
