@echo off
chcp 65001 >nul
title EzCad2 激光雕刻专用 JPG/PNG 转 .AI 智能转换工作站
cd /d "%~dp0"

echo ================================================================
echo   LaserTrace AI Studio (EzCad2 激光雕刻专版)
echo ================================================================

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [错误] 未检测到 Python 环境！请先安装 Python 3.9 ~ 3.12 并勾选 "Add Python to PATH"。
    pause
    exit /b 1
)

python -c "import flask, cv2, PIL, numpy, scipy, skimage" >nul 2>nul
if %errorlevel% neq 0 (
    echo [首次在新电脑运行] 正在自动安装所需 Python 依赖包，请稍候...
    python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    if %errorlevel% neq 0 (
        echo [重试官方源安装依赖]...
        python -m pip install -r requirements.txt
    )
)

echo [启动成功] 正在打开浏览器: http://127.0.0.1:5050
start "" "http://127.0.0.1:5050"
python app.py
pause
