"""能力缺口追踪器：追踪 execution_plan.json 中的 capability_gaps。

每次运行后读取 execution_plan.json 的 capability_gaps，写入
configs/capability_gaps.jsonl（按 inferred_name 聚合）。
同一 gap 出现 ≥ 3 次 → 标记为 "ready_for_development"。

用法：
  python scripts/gap_tracker.py \
    --execution-plan output/execution_plan.json \
    [--output-dir configs/]

输出：
  - configs/capability_gaps.jsonl: 缺口追踪记录
  - configs/gap_resolution_log.jsonl: 缺口处理日志
"""

import _path_setup  # noqa: F401 — 必须第一行

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any


def _load_existing_gaps(gaps_path: Path) -> dict[str, dict]:
    """加载已有的缺口记录。"""
    gaps = {}
    if gaps_path.exists():
        with open(gaps_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    record = json.loads(line)
                    name = record.get("inferred_name", "")
                    if name:
                        gaps[name] = record
    return gaps


def _update_gap(gaps: dict[str, dict], new_gap: dict) -> dict[str, dict]:
    """更新缺口记录。"""
    name = new_gap.get("inferred_name", "")
    if not name:
        return gaps

    if name in gaps:
        # 更新已有记录
        existing = gaps[name]
        existing["count"] = existing.get("count", 0) + 1
        existing["last_seen"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        existing["section_sources"] = list(set(
            existing.get("section_sources", []) + [new_gap.get("section_source", "")]
        ))
        # 检查是否达到 ready_for_development 阈值
        if existing["count"] >= 3 and existing.get("status") == "pending":
            existing["status"] = "ready_for_development"
            existing["ready_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    else:
        # 新增记录
        gaps[name] = {
            "inferred_name": name,
            "description": new_gap.get("description", ""),
            "suggested_action": new_gap.get("suggested_action", ""),
            "section_sources": [new_gap.get("section_source", "")],
            "count": 1,
            "first_seen": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "last_seen": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "status": "pending",
        }

    return gaps


def _save_gaps(gaps: dict[str, dict], gaps_path: Path) -> None:
    """保存缺口记录到 JSONL 文件。"""
    gaps_path.parent.mkdir(parents=True, exist_ok=True)
    with open(gaps_path, "w", encoding="utf-8") as f:
        for name, record in gaps.items():
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _log_gap_resolution(
    gap: dict,
    action: str,
    resolution_log_path: Path,
) -> None:
    """记录缺口处理日志。"""
    resolution_log_path.parent.mkdir(parents=True, exist_ok=True)

    log_entry = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "inferred_name": gap.get("inferred_name", ""),
        "action": action,
        "count": gap.get("count", 0),
        "status": gap.get("status", ""),
    }

    with open(resolution_log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(log_entry, ensure_ascii=False) + "\n")


def track_gaps(
    execution_plan_path: Path,
    output_dir: Path,
) -> dict[str, Any]:
    """追踪能力缺口。

    Returns:
        追踪结果统计
    """
    # 读取 execution_plan.json
    with open(execution_plan_path, "r", encoding="utf-8") as f:
        execution_plan = json.load(f)

    # 提取 capability_gaps
    plan = execution_plan.get("execution_plan", {})
    capability_gaps = plan.get("capability_gaps", [])
    print(f"[信息] 本次运行发现 {len(capability_gaps)} 个能力缺口")

    # 加载已有记录
    gaps_path = output_dir / "capability_gaps.jsonl"
    existing_gaps = _load_existing_gaps(gaps_path)
    print(f"[信息] 已有 {len(existing_gaps)} 个缺口记录")

    # 更新缺口记录
    for gap in capability_gaps:
        _update_gap(existing_gaps, gap)

    # 保存更新后的记录
    _save_gaps(existing_gaps, gaps_path)
    print(f"[输出] capability_gaps.jsonl: {gaps_path}")

    # 统计状态
    status_counts = {}
    for gap in existing_gaps.values():
        status = gap.get("status", "pending")
        status_counts[status] = status_counts.get(status, 0) + 1

    # 记录处理日志
    resolution_log_path = output_dir / "gap_resolution_log.jsonl"
    for gap in capability_gaps:
        _log_gap_resolution(gap, "observed", resolution_log_path)

    return {
        "new_gaps": len(capability_gaps),
        "total_gaps": len(existing_gaps),
        "status_counts": status_counts,
        "ready_for_development": [
            name for name, gap in existing_gaps.items()
            if gap.get("status") == "ready_for_development"
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="能力缺口追踪器：追踪 execution_plan.json 中的 capability_gaps"
    )
    parser.add_argument(
        "--execution-plan",
        required=True,
        help="execution_plan.json 文件路径",
    )
    parser.add_argument(
        "--output-dir",
        default="configs",
        help="输出目录（默认：configs/）",
    )
    args = parser.parse_args()

    execution_plan_path = Path(args.execution_plan)
    output_dir = Path(args.output_dir)

    if not execution_plan_path.exists():
        print(f"[错误] execution_plan.json 不存在: {execution_plan_path}", file=sys.stderr)
        return 1

    print(f"[输入] execution_plan: {execution_plan_path}")
    print(f"[输出] output_dir: {output_dir}")

    result = track_gaps(execution_plan_path, output_dir)

    print(f"\n{'=' * 60}")
    print("缺口追踪完成")
    print(f"{'=' * 60}")
    print(f"  本次新缺口: {result['new_gaps']}")
    print(f"  总缺口数: {result['total_gaps']}")
    print(f"  状态分布: {result['status_counts']}")

    if result["ready_for_development"]:
        print(f"\n[就绪] {len(result['ready_for_development'])} 个缺口可以开发:")
        for name in result["ready_for_development"]:
            print(f"  - {name}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
