# =====================================================
# 素材库自动分类入库监听 - PowerShell 版本
# =====================================================
# 用途：后台持续监听 _待入库缓冲/ 目录，自动分类入库新素材
# =====================================================

$SKILL_ROOT = Split-Path -Parent $PSScriptRoot
$MANIFEST = Join-Path $SKILL_ROOT "manifest.json"
$CLASSIFY_SCRIPT = Join-Path $SKILL_ROOT "scripts\auto_classify_by_content.py"
$INGEST_SCRIPT = Join-Path $SKILL_ROOT "scripts\auto_ingest.py"
$SYNC_SCRIPT = Join-Path $SKILL_ROOT "scripts\sync_indexes.py"
$INTERVAL = 60  # 检查间隔（秒）

Write-Host "====================================================="
Write-Host "素材库自动分类入库+索引同步 - 监听模式"
Write-Host "====================================================="
Write-Host ""
Write-Host "素材库 Skill 根目录：$SKILL_ROOT"
Write-Host "同步范围：整个素材库目录（增删改自动同步索引）"
Write-Host "检查间隔：$INTERVAL 秒"
Write-Host "按 Ctrl+C 停止监听"
Write-Host ""

while ($true) {
    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"

    # 步骤 1: 分类
    Write-Host "[$timestamp] [步骤 1/3] 扫描并分类新素材..." -ForegroundColor Cyan
    & python $CLASSIFY_SCRIPT --manifest $MANIFEST --auto-move

    # 步骤 2: 入库
    Write-Host "[$timestamp] [步骤 2/3] 将已分类素材入库..." -ForegroundColor Cyan
    & python $INGEST_SCRIPT --manifest $MANIFEST

    # 步骤 3: 索引同步（清理已删除文件 + 补录新文件 + 重建分类索引）
    Write-Host "[$timestamp] [步骤 3/3] 同步索引（增删改）..." -ForegroundColor Cyan
    & python $SYNC_SCRIPT --manifest $MANIFEST --apply --rebuild

    Write-Host ""
    Write-Host "[$timestamp] 等待 $INTERVAL 秒后继续检查..." -ForegroundColor Gray
    Write-Host ""

    Start-Sleep -Seconds $INTERVAL
}
