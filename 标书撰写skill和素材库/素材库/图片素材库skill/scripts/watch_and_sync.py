#!/usr/bin/env python3
"""
素材库全目录变更监听 + 自动索引同步

监听整个素材库目录（不只是 _待入库缓冲），检测任何文件的增删改，
自动触发索引同步。

用法：
    # 启动监听（默认 30 秒检查一次）
    python watch_and_sync.py --manifest "../manifest.json"

    # 自定义间隔
    python watch_and_sync.py --manifest "../manifest.json" --interval 15

    # 单次检查（不进入循环，适合 cron/定时任务）
    python watch_and_sync.py --manifest "../manifest.json" --once
"""
import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, Set, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
SYNC_SCRIPT = SCRIPT_DIR / "sync_indexes.py"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".pdf", ".doc", ".docx"}
EXCLUDE_PARTS = {"图片素材库skill", "__pycache__", "图片素材库数据", ".git", ".claude", "_待入库缓冲"}


def scan_files(library_root: Path) -> Dict[str, float]:
    """扫描素材库下所有图片文件，返回 {路径: 修改时间} 映射"""
    files = {}
    for ext in IMAGE_EXTS:
        for p in library_root.rglob(f"*{ext}"):
            if any(ex in str(p) for ex in EXCLUDE_PARTS):
                continue
            try:
                files[str(p.resolve())] = p.stat().st_mtime
            except OSError:
                pass
    return files


def detect_changes(
    prev: Dict[str, float], curr: Dict[str, float]
) -> Tuple[Set[str], Set[str], Set[str]]:
    """对比前后快照，返回 (新增, 删除, 修改) 路径集"""
    prev_keys = set(prev.keys())
    curr_keys = set(curr.keys())
    added = curr_keys - prev_keys
    removed = prev_keys - curr_keys
    modified = set()
    for k in prev_keys & curr_keys:
        if prev[k] != curr[k]:
            modified.add(k)
    return added, removed, modified


def run_sync(manifest: str) -> bool:
    """执行 sync_indexes.py --apply --rebuild，返回是否成功"""
    cmd = [
        sys.executable,
        str(SYNC_SCRIPT),
        "--manifest", manifest,
        "--apply", "--rebuild",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=300)
        stdout = ""
        for enc in ["utf-8", "gbk", "utf-8-sig"]:
            try:
                stdout = result.stdout.decode(enc)
                break
            except (UnicodeDecodeError, AttributeError):
                continue
    except subprocess.TimeoutExpired:
        print(f"    同步超时（300秒）", file=sys.stderr)
        return False

    if result.returncode == 0 and stdout:
        lines = stdout.strip().split("\n")
        for i in range(len(lines) - 1, -1, -1):
            if lines[i].strip().startswith("{"):
                try:
                    summary = json.loads("\n".join(lines[i:]))
                    stale = summary.get("stale_removed", 0)
                    new = summary.get("new_added", 0)
                    broken = summary.get("broken_references", 0)
                    if stale or new or broken:
                        print(f"    同步完成: 移除 {stale} 条过期, 添加 {new} 条新增, {broken} 处失效引用")
                    else:
                        print(f"    索引已同步，无变更")
                    return True
                except json.JSONDecodeError:
                    pass
        print(f"    同步完成")
        return True
    elif result.returncode == 0:
        print(f"    同步完成")
        return True
    else:
        stderr = ""
        try:
            stderr = result.stderr.decode("utf-8", errors="replace")[:200]
        except Exception:
            pass
        print(f"    同步失败: {stderr}", file=sys.stderr)
        return False


def main():
    parser = argparse.ArgumentParser(description="素材库全目录变更监听 + 自动索引同步")
    parser.add_argument("--manifest", required=True, help="manifest.json 路径")
    parser.add_argument("--interval", type=int, default=30, help="检查间隔（秒），默认 30")
    parser.add_argument("--once", action="store_true", help="单次检查后退出，不进入循环")
    args = parser.parse_args()

    # 读取 manifest 获取 library_root
    manifest_path = Path(args.manifest).resolve()
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    asset_config = manifest.get("asset_library", manifest)
    library_root = Path(asset_config["library_root"])

    print("=" * 55)
    print("素材库全目录变更监听 + 自动索引同步")
    print("=" * 55)
    print(f"素材库: {library_root}")
    print(f"间隔:   {args.interval} 秒")
    if args.once:
        print(f"模式:   单次检查")
    else:
        print(f"模式:   持续监听（Ctrl+C 停止）")
    print()

    # 初始快照
    print("建立初始文件快照...")
    prev_snapshot = scan_files(library_root)
    print(f"  当前文件数: {len(prev_snapshot)}")

    if args.once:
        # 单次模式：直接跑一次 sync
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"\n[{ts}] 执行索引同步...")
        run_sync(str(manifest_path))
        return

    # 循环监听
    print(f"\n开始监听变更...\n")
    try:
        while True:
            time.sleep(args.interval)
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            curr_snapshot = scan_files(library_root)
            added, removed, modified = detect_changes(prev_snapshot, curr_snapshot)

            if added or removed or modified:
                print(f"[{ts}] 检测到变更:")
                if added:
                    print(f"  + 新增 {len(added)} 个文件")
                    for p in list(added)[:5]:
                        print(f"    {Path(p).name}")
                if removed:
                    print(f"  - 删除 {len(removed)} 个文件")
                    for p in list(removed)[:5]:
                        print(f"    {Path(p).name}")
                if modified:
                    print(f"  ~ 修改 {len(modified)} 个文件")

                print(f"  自动同步索引...")
                run_sync(str(manifest_path))
                print()
                # 更新快照
                prev_snapshot = curr_snapshot
            else:
                # 静默，不打印无变更信息，避免刷屏
                prev_snapshot = curr_snapshot

    except KeyboardInterrupt:
        print("\n监听已停止。")


if __name__ == "__main__":
    main()
