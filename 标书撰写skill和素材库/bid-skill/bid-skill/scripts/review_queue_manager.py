"""Review 队列管理器：管理人工审核队列。

从各闭环收集待 review 的条目，按优先级排序，输出待审核清单，
接收审核结果并更新状态。

用法：
  # 列出待审核条目
  python scripts/review_queue_manager.py list

  # 添加待审核条目
  python scripts/review_queue_manager.py add \
    --type prompt_improvements \
    --data '{"suggestion": "xxx", "source": "feedback_collector"}'

  # 审核条目
  python scripts/review_queue_manager.py review \
    --type prompt_improvements \
    --id "imp_001" \
    --action approve \
    --comment "已验证有效"

支持的条目类型：
  - prompt_improvements: Prompt 改进建议（闭环一）
  - builder_scaffolds: Builder 脚手架（闭环二）
  - match_rules: 素材匹配规则草案（闭环三）
"""

import _path_setup  # noqa: F401 — 必须第一行

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any


# 目录结构
REVIEW_QUEUE_DIR = Path("configs/review_queue")
PENDING_DIR = REVIEW_QUEUE_DIR / "pending"
APPROVED_DIR = REVIEW_QUEUE_DIR / "approved"
REJECTED_DIR = REVIEW_QUEUE_DIR / "rejected"
HISTORY_PATH = REVIEW_QUEUE_DIR / "review_history.jsonl"


def _ensure_dirs() -> None:
    """确保目录存在。"""
    for dir_path in [PENDING_DIR, APPROVED_DIR, REJECTED_DIR]:
        dir_path.mkdir(parents=True, exist_ok=True)


def _list_pending(review_type: str) -> list[dict]:
    """列出待审核条目。"""
    type_dir = PENDING_DIR / review_type
    if not type_dir.exists():
        return []

    items = []
    for file_path in type_dir.glob("*.json"):
        with open(file_path, "r", encoding="utf-8") as f:
            item = json.load(f)
            item["_file"] = file_path.name
            items.append(item)

    # 按优先级排序
    priority_order = {"high": 0, "medium": 1, "low": 2}
    items.sort(key=lambda x: priority_order.get(x.get("priority", "medium"), 1))

    return items


def _add_item(review_type: str, data: dict) -> str:
    """添加待审核条目。"""
    _ensure_dirs()
    type_dir = PENDING_DIR / review_type
    type_dir.mkdir(parents=True, exist_ok=True)

    # 生成 ID
    existing = list(type_dir.glob("*.json"))
    item_id = f"{review_type[:3]}_{len(existing) + 1:03d}"

    # 构建条目
    item = {
        "id": item_id,
        "type": review_type,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "status": "pending",
        "priority": data.get("priority", "medium"),
        "data": data,
    }

    # 保存
    file_path = type_dir / f"{item_id}.json"
    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(item, f, ensure_ascii=False, indent=2)

    print(f"[添加] {item_id} -> {file_path}")
    return item_id


def _review_item(review_type: str, item_id: str, action: str, comment: str = "") -> bool:
    """审核条目。"""
    _ensure_dirs()

    # 查找条目
    source_file = PENDING_DIR / review_type / f"{item_id}.json"
    if not source_file.exists():
        print(f"[错误] 条目不存在: {item_id}", file=sys.stderr)
        return False

    # 读取条目
    with open(source_file, "r", encoding="utf-8") as f:
        item = json.load(f)

    # 更新状态
    item["status"] = action
    item["reviewed_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    item["review_comment"] = comment

    # 移动到对应目录
    if action == "approve":
        target_dir = APPROVED_DIR / review_type
    elif action == "reject":
        target_dir = REJECTED_DIR / review_type
    else:
        print(f"[错误] 未知操作: {action}", file=sys.stderr)
        return False

    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = target_dir / f"{item_id}.json"

    with open(target_file, "w", encoding="utf-8") as f:
        json.dump(item, f, ensure_ascii=False, indent=2)

    # 删除原文件
    source_file.unlink()

    # 记录历史
    _log_review(item, action, comment)

    print(f"[审核] {item_id} -> {action}")
    return True


def _log_review(item: dict, action: str, comment: str) -> None:
    """记录审核历史。"""
    _ensure_dirs()

    history_entry = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "item_id": item.get("id", ""),
        "item_type": item.get("type", ""),
        "action": action,
        "comment": comment,
    }

    with open(HISTORY_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(history_entry, ensure_ascii=False) + "\n")


def _list_all() -> dict[str, dict]:
    """列出所有状态的条目统计。"""
    stats = {}
    for status_dir, status_name in [
        (PENDING_DIR, "pending"),
        (APPROVED_DIR, "approved"),
        (REJECTED_DIR, "rejected"),
    ]:
        if status_dir.exists():
            for type_dir in status_dir.iterdir():
                if type_dir.is_dir():
                    type_name = type_dir.name
                    count = len(list(type_dir.glob("*.json")))
                    if type_name not in stats:
                        stats[type_name] = {}
                    stats[type_name][status_name] = count

    return stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Review 队列管理器"
    )
    subparsers = parser.add_subparsers(dest="command", help="子命令")

    # list 命令
    list_parser = subparsers.add_parser("list", help="列出待审核条目")
    list_parser.add_argument("--type", help="条目类型筛选")

    # add 命令
    add_parser = subparsers.add_parser("add", help="添加待审核条目")
    add_parser.add_argument("--type", required=True, help="条目类型")
    add_parser.add_argument("--data", required=True, help="条目数据（JSON）")

    # review 命令
    review_parser = subparsers.add_parser("review", help="审核条目")
    review_parser.add_argument("--type", required=True, help="条目类型")
    review_parser.add_argument("--id", required=True, help="条目 ID")
    review_parser.add_argument("--action", required=True, choices=["approve", "reject"], help="审核操作")
    review_parser.add_argument("--comment", default="", help="审核备注")

    # stats 命令
    subparsers.add_parser("stats", help="显示统计信息")

    args = parser.parse_args()

    if args.command == "list":
        items = _list_pending(args.type) if args.type else []
        if not items:
            print("[信息] 没有待审核条目")
        else:
            print(f"[信息] {len(items)} 个待审核条目:")
            for item in items:
                print(f"  - {item.get('id')}: {item.get('type')} (priority={item.get('priority')})")

    elif args.command == "add":
        try:
            data = json.loads(args.data)
        except json.JSONDecodeError:
            print("[错误] --data 必须是有效的 JSON", file=sys.stderr)
            return 1
        _add_item(args.type, data)

    elif args.command == "review":
        _review_item(args.type, args.id, args.action, args.comment)

    elif args.command == "stats":
        stats = _list_all()
        if not stats:
            print("[信息] 没有任何条目")
        else:
            print("[统计] Review 队列状态:")
            for type_name, counts in stats.items():
                print(f"  {type_name}:")
                for status, count in counts.items():
                    print(f"    {status}: {count}")

    else:
        parser.print_help()

    return 0


if __name__ == "__main__":
    sys.exit(main())
