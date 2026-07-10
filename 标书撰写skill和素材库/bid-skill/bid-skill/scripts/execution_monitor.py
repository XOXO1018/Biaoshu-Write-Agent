"""执行监控服务：监控并行执行状态。

记录每个标项文件的执行状态、耗时、错误信息，
支持查看执行历史和当前状态。

用法：
  # 查看当前执行状态
  python scripts/execution_monitor.py status

  # 查看执行历史
  python scripts/execution_monitor.py history [--limit 10]

  # 记录执行开始
  python scripts/execution_monitor.py start --execution-id <id> --plan <execution_plan.json>

  # 记录标项执行状态
  python scripts/execution_monitor.py update --execution-id <id> --item-id <item_id> --status running

  # 记录执行完成
  python scripts/execution_monitor.py complete --execution-id <id>

输出目录结构：
  configs/execution_logs/
  ├── {execution_id}/
  │   ├── execution_plan.json      # 执行计划快照
  │   ├── status.json              # 实时状态
  │   ├── metrics.json             # 执行指标
  │   └── item_logs/               # 每个标项文件的日志
  │       ├── {item_id}.json
  │       └── ...
  └── execution_history.jsonl      # 历史执行记录
"""

import _path_setup  # noqa: F401 — 必须第一行

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any


# 目录结构
EXECUTION_LOGS_DIR = Path("configs/execution_logs")
HISTORY_PATH = EXECUTION_LOGS_DIR / "execution_history.jsonl"


def _ensure_dirs() -> None:
    """确保目录存在。"""
    EXECUTION_LOGS_DIR.mkdir(parents=True, exist_ok=True)


def _get_execution_dir(execution_id: str) -> Path:
    """获取执行目录。"""
    return EXECUTION_LOGS_DIR / execution_id


def _load_status(execution_id: str) -> dict:
    """加载执行状态。"""
    status_path = _get_execution_dir(execution_id) / "status.json"
    if status_path.exists():
        with open(status_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_status(execution_id: str, status: dict) -> None:
    """保存执行状态。"""
    _ensure_dirs()
    exec_dir = _get_execution_dir(execution_id)
    exec_dir.mkdir(parents=True, exist_ok=True)

    status_path = exec_dir / "status.json"
    with open(status_path, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=2)


def _log_history(entry: dict) -> None:
    """记录执行历史。"""
    _ensure_dirs()
    with open(HISTORY_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def start_execution(execution_id: str, plan_path: str) -> None:
    """记录执行开始。"""
    _ensure_dirs()
    exec_dir = _get_execution_dir(execution_id)
    exec_dir.mkdir(parents=True, exist_ok=True)

    # 保存执行计划快照
    plan_source = Path(plan_path)
    if plan_source.exists():
        plan_snapshot = exec_dir / "execution_plan.json"
        with open(plan_source, "r", encoding="utf-8") as f:
            plan_data = json.load(f)
        with open(plan_snapshot, "w", encoding="utf-8") as f:
            json.dump(plan_data, f, ensure_ascii=False, indent=2)

    # 初始化状态
    status = {
        "execution_id": execution_id,
        "start_time": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "start_timestamp": time.time(),
        "status": "running",
        "items": {},
    }

    # 从计划中初始化标项状态
    if plan_source.exists():
        with open(plan_source, "r", encoding="utf-8") as f:
            plan_data = json.load(f)
        bid_items = plan_data.get("execution_plan", {}).get("bid_items", [])
        for item in bid_items:
            item_id = item.get("item_id", "")
            status["items"][item_id] = {
                "title": item.get("title", ""),
                "status": "pending",
                "start_time": None,
                "end_time": None,
                "duration": None,
                "error": None,
            }

    _save_status(execution_id, status)
    print(f"[开始] 执行 {execution_id}")


def update_item_status(
    execution_id: str,
    item_id: str,
    item_status: str,
    error: str | None = None,
) -> None:
    """更新标项执行状态。"""
    status = _load_status(execution_id)
    if not status:
        print(f"[错误] 执行 {execution_id} 不存在", file=sys.stderr)
        return

    if item_id not in status.get("items", {}):
        status.setdefault("items", {})[item_id] = {}

    item = status["items"][item_id]
    item["status"] = item_status

    if item_status == "running":
        item["start_time"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        item["start_timestamp"] = time.time()
    elif item_status in ("completed", "failed"):
        item["end_time"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        if item.get("start_timestamp"):
            item["duration"] = time.time() - item["start_timestamp"]
        if error:
            item["error"] = error

    _save_status(execution_id, status)
    print(f"[更新] {item_id} -> {item_status}")


def complete_execution(execution_id: str) -> None:
    """记录执行完成。"""
    status = _load_status(execution_id)
    if not status:
        print(f"[错误] 执行 {execution_id} 不存在", file=sys.stderr)
        return

    status["status"] = "completed"
    status["end_time"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    if status.get("start_timestamp"):
        status["total_duration"] = time.time() - status["start_timestamp"]

    # 计算统计
    items = status.get("items", {})
    status["summary"] = {
        "total": len(items),
        "completed": sum(1 for i in items.values() if i.get("status") == "completed"),
        "failed": sum(1 for i in items.values() if i.get("status") == "failed"),
        "skipped": sum(1 for i in items.values() if i.get("status") == "skipped"),
    }

    _save_status(execution_id, status)

    # 记录历史
    _log_history({
        "execution_id": execution_id,
        "start_time": status.get("start_time"),
        "end_time": status.get("end_time"),
        "total_duration": status.get("total_duration"),
        "summary": status.get("summary"),
    })

    print(f"[完成] 执行 {execution_id}")


def show_status(execution_id: str | None = None) -> None:
    """显示执行状态。"""
    if execution_id:
        # 显示指定执行的状态
        status = _load_status(execution_id)
        if not status:
            print(f"[错误] 执行 {execution_id} 不存在", file=sys.stderr)
            return

        print(f"执行 ID: {execution_id}")
        print(f"状态: {status.get('status', 'unknown')}")
        print(f"开始时间: {status.get('start_time', 'N/A')}")
        print(f"结束时间: {status.get('end_time', 'N/A')}")
        print(f"总耗时: {status.get('total_duration', 0):.1f}s")

        items = status.get("items", {})
        if items:
            print(f"\n标项文件状态:")
            for item_id, item in items.items():
                status_icon = {
                    "completed": "✓",
                    "failed": "✗",
                    "running": "●",
                    "pending": "○",
                    "skipped": "○",
                }.get(item.get("status", ""), "?")
                duration = f" ({item.get('duration', 0):.1f}s)" if item.get("duration") else ""
                error = f" - {item.get('error')}" if item.get("error") else ""
                print(f"  {status_icon} {item.get('title', item_id)}: {item.get('status', 'unknown')}{duration}{error}")
    else:
        # 显示所有执行的状态
        if not EXECUTION_LOGS_DIR.exists():
            print("[信息] 没有执行记录")
            return

        print("执行记录:")
        for exec_dir in sorted(EXECUTION_LOGS_DIR.iterdir()):
            if exec_dir.is_dir():
                status_path = exec_dir / "status.json"
                if status_path.exists():
                    with open(status_path, "r", encoding="utf-8") as f:
                        status = json.load(f)
                    exec_id = exec_dir.name
                    exec_status = status.get("status", "unknown")
                    summary = status.get("summary", {})
                    print(f"  {exec_id}: {exec_status} (完成: {summary.get('completed', 0)}, 失败: {summary.get('failed', 0)})")


def show_history(limit: int = 10) -> None:
    """显示执行历史。"""
    if not HISTORY_PATH.exists():
        print("[信息] 没有执行历史")
        return

    print(f"最近 {limit} 条执行历史:")
    with open(HISTORY_PATH, "r", encoding="utf-8") as f:
        lines = f.readlines()
        for line in lines[-limit:]:
            entry = json.loads(line.strip())
            exec_id = entry.get("execution_id", "")
            summary = entry.get("summary", {})
            duration = entry.get("total_duration", 0)
            print(f"  {exec_id}: 完成 {summary.get('completed', 0)}/{summary.get('total', 0)}, 耗时 {duration:.1f}s")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="执行监控服务"
    )
    subparsers = parser.add_subparsers(dest="command", help="子命令")

    # status 命令
    status_parser = subparsers.add_parser("status", help="查看执行状态")
    status_parser.add_argument("--execution-id", help="执行 ID（可选）")

    # history 命令
    history_parser = subparsers.add_parser("history", help="查看执行历史")
    history_parser.add_argument("--limit", type=int, default=10, help="显示条数（默认：10）")

    # start 命令
    start_parser = subparsers.add_parser("start", help="记录执行开始")
    start_parser.add_argument("--execution-id", required=True, help="执行 ID")
    start_parser.add_argument("--plan", required=True, help="execution_plan.json 路径")

    # update 命令
    update_parser = subparsers.add_parser("update", help="更新标项状态")
    update_parser.add_argument("--execution-id", required=True, help="执行 ID")
    update_parser.add_argument("--item-id", required=True, help="标项 ID")
    update_parser.add_argument("--status", required=True, choices=["running", "completed", "failed", "skipped"], help="状态")
    update_parser.add_argument("--error", help="错误信息")

    # complete 命令
    complete_parser = subparsers.add_parser("complete", help="记录执行完成")
    complete_parser.add_argument("--execution-id", required=True, help="执行 ID")

    args = parser.parse_args()

    if args.command == "status":
        show_status(args.execution_id)
    elif args.command == "history":
        show_history(args.limit)
    elif args.command == "start":
        start_execution(args.execution_id, args.plan)
    elif args.command == "update":
        update_item_status(args.execution_id, args.item_id, args.status, args.error)
    elif args.command == "complete":
        complete_execution(args.execution_id)
    else:
        parser.print_help()

    return 0


if __name__ == "__main__":
    sys.exit(main())
