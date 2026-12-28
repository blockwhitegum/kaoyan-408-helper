@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   考研备考助手（408 + 数学一/二）· 首次运行会自动安装依赖
echo ============================================
set PYCMD=python
python --version >nul 2>&1
if errorlevel 1 (
  py --version >nul 2>&1
  if errorlevel 1 (
    echo [错误] 未检测到 Python，请先到 https://www.python.org/downloads/ 安装
    echo        安装时务必勾选 "Add Python to PATH"
    pause
    exit /b 1
  )
  set PYCMD=py
)
%PYCMD% -m pip install -r requirements.txt
%PYCMD% app.py
pause
