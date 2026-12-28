#!/bin/bash
cd "$(dirname "$0")"
echo "============================================"
echo "  考研备考助手（408 + 数学一/二）· 首次运行会自动安装依赖"
echo "============================================"
PY=python3
command -v $PY >/dev/null 2>&1 || PY=python
$PY -m pip install -r requirements.txt
$PY app.py
