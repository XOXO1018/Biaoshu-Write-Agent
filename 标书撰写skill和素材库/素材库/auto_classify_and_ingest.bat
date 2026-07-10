@echo off
chcp 65001 >nul
title 素材库自动分类入库

echo ============================================
echo   素材库自动分类入库
echo ============================================
echo.

cd /d "%~dp0"

set MANIFEST=../manifest.json

if not exist "%MANIFEST%" (
    echo [警告] manifest.json 未找到，尝试使用默认路径
    set MANIFEST=manifest.json
)

echo [检查] Python...
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未找到 Python
    pause
    exit /b 1
)

if "%1"=="--preview" (
    echo [预览] 扫描新素材（不移动文件）...
    python scripts\auto_classify_by_content.py --manifest "%MANIFEST%" --dry-run
    goto :end
)

if "%1"=="--watch" (
    echo [监听] 每 60 秒检查一次新素材...
    echo   按 Ctrl+C 停止
    powershell -ExecutionPolicy Bypass -File "scripts\start_auto_classify_ingest.ps1"
    goto :end
)

echo [步骤 1/3] 扫描并分类新素材...
python scripts\auto_classify_by_content.py --manifest "%MANIFEST%" --auto-move

echo.
echo [步骤 2/3] 入库新素材...
python scripts\auto_ingest.py --manifest "%MANIFEST%"

echo.
echo [步骤 3/3] 同步索引...
python scripts\sync_indexes.py --manifest "%MANIFEST%" --apply --rebuild

echo.
echo ============================================
echo   入库完成！
echo ============================================
echo.
echo 提示：
echo   - 用素材库 skill 验证: python scripts\search_image_registry.py --manifest "%MANIFEST%" --query "关键词"
echo   - 后台监听模式: auto_classify_and_ingest.bat --watch
echo   - 预览模式: auto_classify_and_ingest.bat --preview
echo.

:end
pause
