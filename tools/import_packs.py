# -*- coding: utf-8 -*-
"""把一个目录里的所有题库数据包批量导入正在运行的软件。

    py app.py                                   # 另一个窗口先起服务
    py tools/import_packs.py packs              # 预览
    py tools/import_packs.py packs --go         # 真正导入

包名里的 -math1/-math2/-408 决定导入到哪门考试。导入是增量幂等的，重复跑不会产生重复题。
（curl 处理中文路径会出问题，所以用这个脚本上传。）
"""
import argparse
import io
import json
import os
import sys
import urllib.error
import urllib.request
import uuid

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

EXAM_BY_SUFFIX = [('-math1.json', 'math1'), ('-math2.json', 'math2'), ('-408.json', '408')]


def post_file(base, path, action, exam, timeout=1800):
    boundary = '----p' + uuid.uuid4().hex
    with open(path, 'rb') as f:
        payload = f.read()
    body = (('--%s\r\nContent-Disposition: form-data; name="exam"\r\n\r\n%s\r\n'
             % (boundary, exam)).encode() +
            ('--%s\r\nContent-Disposition: form-data; name="file"; filename="pack.json"\r\n'
             'Content-Type: application/json\r\n\r\n' % boundary).encode() + payload +
            ('\r\n--%s--\r\n' % boundary).encode())
    req = urllib.request.Request(base + '/api/pack/' + action, data=body, method='POST')
    req.add_header('Content-Type', 'multipart/form-data; boundary=' + boundary)
    req.add_header('Content-Length', str(len(body)))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode('utf-8'))
        except Exception:
            return e.code, None


def main():
    ap = argparse.ArgumentParser(description='批量导入题库数据包')
    ap.add_argument('packs_dir')
    ap.add_argument('--base', default='http://127.0.0.1:8408')
    ap.add_argument('--go', action='store_true', help='真正写库（不加只预览）')
    args = ap.parse_args()

    files = sorted(f for f in os.listdir(args.packs_dir) if f.endswith('.json'))
    if not files:
        raise SystemExit('目录里没有 .json 数据包：' + args.packs_dir)
    action = 'import' if args.go else 'preview'
    print('%s %d 个数据包 -> %s' % ('导入' if args.go else '预览', len(files), args.base))
    print('=' * 78)

    tot = {'importable': 0, 'added': 0, 'dup': 0, 'skipped': 0, 'images': 0}
    for f in files:
        exam = next((e for suf, e in EXAM_BY_SUFFIX if f.endswith(suf)), None)
        if not exam:
            print('%-46s ? 无法判断考试（文件名需以 -math1/-math2/-408.json 结尾），跳过' % f[:46])
            continue
        path = os.path.join(args.packs_dir, f)
        mb = os.path.getsize(path) / 1048576
        code, r = post_file(args.base, path, action, exam)
        if not r or not r.get('ok'):
            print('%-46s ✗ %s %s' % (f[:46], code, (r or {}).get('error', '')[:40]))
            continue
        if action == 'preview':
            tot['importable'] += r['importable']
            tot['dup'] += r['duplicate']
            tot['skipped'] += r['skipped']
            print('%-46s %5.1fMB %-6s 可导入%5d 已有%5d 不考%4d' % (
                f[:46], mb, r['exam'], r['importable'], r['duplicate'], r['skipped']))
        else:
            tot['added'] += r['added']
            tot['dup'] += r['duplicate']
            tot['skipped'] += r['skipped']
            tot['images'] += r.get('images', 0)
            print('%-46s %5.1fMB %-6s 新增%5d 已有%5d 不考%4d 图%5d' % (
                f[:46], mb, r['exam'], r['added'], r['duplicate'], r['skipped'],
                r.get('images', 0)))

    print('=' * 78)
    if action == 'preview':
        print('合计可导入 %d 题（已在库 %d，本门不考 %d）' % (
            tot['importable'], tot['dup'], tot['skipped']))
        print('确认无误后加 --go 真正导入')
    else:
        print('合计新增 %d 题，落盘图片 %d 张（已在库 %d，本门不考 %d）' % (
            tot['added'], tot['images'], tot['dup'], tot['skipped']))


if __name__ == '__main__':
    main()
