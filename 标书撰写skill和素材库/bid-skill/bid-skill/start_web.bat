@echo off
chcp 65001 >nul
title 标书撰写系统

echo ============================================
echo   标书撰写系统 v2.0
echo ============================================
echo.

cd /d "%~dp0"

echo [1/3] 检查 Python 环境...
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未找到 Python，请先安装 Python 3.10+
    pause
    exit /b 1
)

echo [2/3] 检查依赖...
python -c "import fastapi; import uvicorn; import jinja2" >nul 2>&1
if %errorlevel% neq 0 (
    echo [安装] 正在安装依赖包...
    pip install fastapi uvicorn jinja2 python-multipart
)

echo [3/3] 检查能力清单...
if not exist "configs\capability_manifest.json" (
    echo [生成] capability_manifest.json ...
    python scripts\generate_capability_manifest.py
    if %errorlevel% neq 0 (
        echo [警告] 能力清单生成失败，部分功能可能不可用
    )
)

echo.
echo ============================================
echo.
echo   标书撰写系统已启动！
echo.
echo   前端界面: http://localhost:8000
echo   API 文档: http://localhost:8000/docs
echo.
echo   按 Ctrl+C 停止服务
echo ============================================
echo.

python web\backend.py

pause
