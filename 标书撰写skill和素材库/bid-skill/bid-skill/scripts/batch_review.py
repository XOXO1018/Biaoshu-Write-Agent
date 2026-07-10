"""批量审核工具：支持批量 approve/reject 待审核条目。

是 review_queue_manager.py 的补充工具，提供批量操作能力。
用法：

  # 批量审���
  python scripts/batch_review.py \
    --type prompt_improvements \
    --action approve \
    --ids "imp_001,imp_002,imp_003"

  # 批量审核并统一备注
  python scripts/batch_review.py \
    --type builder_scaffolds \
    --action reject \
    --ids "scaffold_001,scaffold_002" \
    --reason "与现有功能重复"

  # 按优先级审核
  python scripts/batch_review.py \
    --type prompt_improvements \
    --action approve \
    --priority high

  # 查看审核历史
  python scripts/batch_review.py history --limit 20

  # 查看审核统计
  python scripts/batch_review.py stats
"""

import _path_setup  # noqa: F401 — 必须第一行

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

# 目录结构（与 review_queue_manager.py 一致）
REVIEW_QUEUE_DIR = Path("configs/review_queue")
PENDING_DIR = REVIEW_QUEUE_DIR / "pending"
APPROVED_DIR = REVIEW_QUEUE_DIR / "approved"
REJECTED_DIR = REVIEW_QUEUE_DIR / "rejected"
HISTORY_PATH = REVIEW_QUEUE_DIR / "review_history.jsonl"

VALID_TYPES = ["prompt_improvements", "builder_scaffolds", "match_rules"]


def _ensure_dirs() -> None:
    """确保目录结构存在。"""
    for review_type in VALID_TYPES:
        (PENDING_DIR / review_type).mkdir(parents=True, exist_ok=True)
        (APPROVED_DIR / review_type).mkdir(parents=True, exist_ok=True)
        (REJECTED_DIR / review_type).mkdir(parents=True, exist_ok=True)


def _find_pending_items(
    review_type: str | None = None,
    priority: str | None = None,
) -> list[tuple[Path, dict]]:
    """查找待审核条目。

    Args:
        review_type: 条目类型过滤。None 时返回所有类型
        priority: 优先级过滤（high/medium/low）

    Returns:
        [(file_path, item_data), ...]
    """
    items = []
    types_to_search = [review_type] if review_type else VALID_TYPES

    for rt in types_to_search:
        type_dir = PENDING_DIR / rt
        if not type_dir.exists():
            continue
        for file_path in sorted(type_dir.glob("*.json")):
            with open(file_path, "r", encoding="utf-8") as f:
                item = json.load(f)

            if priority and item.get("priority") != priority:
                continue

            items.append((file_path, item))

    # 按优先级排序：high > medium > low
    priority_order = {"high": 0, "medium": 1, "low": 2}
    items.sort(key=lambda x: priority_order.get(x[1].get("priority", "medium"), 1))

    return items


def _approve_item(source_path: Path, item: dict) -> bool:
    """审核通过一个条目。"""
    review_type = item.get("type", "")
    item_id = item.get("id", "")

    item["status"] = "approved"
    item["reviewed_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")

    target_dir = APPROVED_DIR / review_type
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / source_path.name

    with open(target_path, "w", encoding="utf-8") as f:
        json.dump(item, f, ensure_ascii=False, indent=2)

    source_path.unlink()
    return True


def _reject_item(source_path: Path, item: dict, reason: str = "") -> bool:
    """拒绝一个条目。"""
    review_type = item.get("type", "")
    item_id = item.get("id", "")

    item["status"] = "rejected"
    item["reviewed_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    if reason:
        item["reject_reason"] = reason

    target_dir = REJECTED_DIR / review_type
    target_dir.mkdir(parents=True, exist_ok=True)
    target_path = target_dir / source_path.name

    with open(target_path, "w", encoding="utf-8") as f:
        json.dump(item, f, ensure_ascii=False, indent=2)

    source_path.unlink()
    return True


def _log_history(item: dict, action: str, reason: str = "") -> None:
    """记录审核历史。"""
    _ensure_dirs()
    entry = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "item_id": item.get("id", ""),
        "item_type": item.get("type", ""),
        "action": action,
        "reason": reason,
    }
    with open(HISTORY_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def batch_review(
    review_type: str,
    action: str,
    ids: list[str] | None = None,
    priority: str | None = None,
    reason: str = "",
) -> dict[str, Any]:
    """批量审核。

    Args:
        review_type: 条目类型
        action: approve 或 reject
        ids: 指定条目 ID 列表。None 时按 priority 过滤
        priority: 按优先级批量操作
        reason: 拒绝原因（仅 reject 时有效）

    Returns:
        审核结果统计
    """
    _ensure_dirs()

    # 查找待审核条目
    all_items = _find_pending_items(review_type, priority)

    if ids:
        # 按 ID 过滤
        id_set = set(ids)
        items = [(path, item) for path, item in all_items if item.get("id") in id_set]
        # 检查未找到的 ID
        found_ids = {item.get("id") for _, item in items}
        missing_ids = id_set - found_ids
        if missing_ids:
            print(f"[警告] 以下 ID 未找到或不在 pending 状态: {', '.join(missing_ids)}")
    else:
        items = all_items

    if not items:
        print(f"[信息] 没有符合条件的待审核条目")
        return {"total": 0, "approved": 0, "rejected": 0}

    print(f"[信息] 找到 {len(items)} 个待审核条目（类型: {review_type or '全部'}）")
    if priority:
        print(f"[信息] 过滤优先级: {priority}")

    # 执行批量操作
    approved = 0
    rejected = 0
    errored = 0

    for source_path, item in items:
        item_id = item.get("id", "")
        item_priority = item.get("priority", "medium")

        try:
            if action == "approve":
                if _approve_item(source_path, item):
                    _log_history(item, "approved")
                    approved += 1
                    print(f"  [APPROVED] {item_id} [{item_priority}]")
            elif action == "reject":
                if _reject_item(source_path, item, reason):
                    _log_history(item, "rejected", reason)
                    rejected += 1
                    print(f"  [REJECTED] {item_id} [{item_priority}]")
            else:
                print(f"[错误] 未知操作: {action}", file=sys.stderr)
                return {"total": 0, "approved": 0, "rejected": 0}
        except Exception as e:
            print(f"  [ERROR] {item_id}: {e}")
            errored += 1

    return {
        "total": len(items),
        "approved": approved,
        "rejected": rejected,
        "errored": errored,
    }


def show_history(limit: int = 20, review_type: str | None = None) -> None:
    """显示审核历史。"""
    if not HISTORY_PATH.exists():
        print("[信息] 没有审核历史")
        return

    entries = []
    with open(HISTORY_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                entry = json.loads(line)
                if review_type and entry.get("item_type") != review_type:
                    continue
                entries.append(entry)

    if not entries:
        print("[信息] 没有审核历史")
        return

    print(f"最近 {min(limit, len(entries))} 条审核记录:")
    for entry in entries[-limit:]:
        ts = entry.get("timestamp", "N/A")
        item_id = entry.get("item_id", "")
        action = entry.get("action", "")
        reason = entry.get("reason", "")
        reason_str = f" — {reason}" if reason else ""
        action_icon = "[APPROVED]" if action == "approved" else "[REJECTED]"
        print(f"  {ts} {action_icon} {item_id}{reason_str}")


def show_stats() -> None:
    """显示审核统计。"""
    _ensure_dirs()

    stats = {"pending": defaultdict(int), "approved": defaultdict(int), "rejected": defaultdict(int)}

    for status_dir, status_name in [
        (PENDING_DIR, "pending"),
        (APPROVED_DIR, "approved"),
        (REJECTED_DIR, "rejected"),
    ]:
        if not status_dir.exists():
            continue
        for type_dir in status_dir.iterdir():
            if type_dir.is_dir():
                count = len(list(type_dir.glob("*.json")))
                if count > 0:
                    stats[status_name][type_dir.name] += count

    print("Review 队列统计:")
    print()
    print(f"| 类型 | 待审核 | 已通过 | 已拒绝 | 总计 |")
    print(f"|------|--------|--------|--------|------|")

    all_types = set()
    for status_counts in stats.values():
        all_types.update(status_counts.keys())

    for rt in sorted(all_types):
        pending = stats["pending"].get(rt, 0)
        approved = stats["approved"].get(rt, 0)
        rejected = stats["rejected"].get(rt, 0)
        total = pending + approved + rejected
        print(f"| {rt} | {pending} | {approved} | {rejected} | {total} |")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="批量审核工具：批量 approve/reject 待审核条目"
    )

    subparsers = parser.add_subparsers(dest="command", help="子命令")

    # review 命令（默认）
    review_parser = subparsers.add_parser("review", help="批量审核条目")
    review_parser.add_argument("--type", required=True, choices=VALID_TYPES, help="条目类型")
    review_parser.add_argument("--action", required=True, choices=["approve", "reject"], help="审核操作")
    review_parser.add_argument("--ids", help="条目 ID 列表，逗号分隔（如 imp_001,imp_002）")
    review_parser.add_argument("--priority", choices=["high", "medium", "low"], help="按优先级批量操作")
    review_parser.add_argument("--reason", default="", help="拒绝原因（仅 reject 时生效）")

    # history 命令
    history_parser = subparsers.add_parser("history", help="查看审核历史")
    history_parser.add_argument("--limit", type=int, default=20, help="显示条数（默认：20）")
    history_parser.add_argument("--type", choices=VALID_TYPES, help="按类型过滤")

    # stats 命令
    subparsers.add_parser("stats", help="查看审核统计")

    args = parser.parse_args()

    if args.command == "review":
        ids = None
        if args.ids:
            ids = [id_str.strip() for id_str in args.ids.split(",")]
        if not ids and not args.priority:
            print("[错误] 请指定 --ids 或 --priority", file=sys.stderr)
            return 1

        result = batch_review(
            review_type=args.type,
            action=args.action,
            ids=ids,
            priority=args.priority,
            reason=args.reason,
        )

        print(f"\n[完成] 共处理 {result['total']} 条: "
              f"通过 {result['approved']}, 拒绝 {result['rejected']}, 错误 {result['errored']}")

    elif args.command == "history":
        show_history(args.limit, args.type)

    elif args.command == "stats":
        show_stats()

    else:
        # 兼容无子命令模式：直接使用主参数
        if hasattr(args, "type") and args.type:
            ids = None
            if hasattr(args, "ids") and args.ids:
                ids = [id_str.strip() for id_str in args.ids.split(",")]
            result = batch_review(
                review_type=args.type,
                action=args.action if hasattr(args, "action") else "approve",
                ids=ids,
                priority=args.priority if hasattr(args, "priority") else None,
                reason=args.reason if hasattr(args, "reason") else "",
            )
            print(f"\n[完成] 共处理 {result['total']} 条: "
                  f"通过 {result['approved']}, 拒绝 {result['rejected']}, 错误 {result['errored']}")
        else:
            parser.print_help()

    return 0


if __name__ == "__main__":
    sys.exit(main())
