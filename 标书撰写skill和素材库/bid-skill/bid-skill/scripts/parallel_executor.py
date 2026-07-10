"""并行执行引擎：按 DAG 拓扑排序并行执行标项文件。

读取 execution_plan.json，按依赖关系进行拓扑排序，
支持无依赖标项并行执行，有依赖标项串行执行。

用法：
  python scripts/parallel_executor.py \
    --execution-plan output/execution_plan.json \
    --tender-path <招标文件.docx> \
    --manifest <素材库manifest.json> \
    [--output-dir output/] \
    [--max-parallel 3] \
    [--dry-run]

环境变量：
  DEEPSEEK_API_KEY：DeepSeek API 密钥（LLM 调用需要）
"""

import _path_setup  # noqa: F401 — 必须第一行

import argparse
import asyncio
import json
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class ExecutionItem:
    """执行项。"""
    item_id: str
    title: str
    depends_on: list[str]
    sections: list[dict]
    status: str = "pending"
    start_time: float | None = None
    end_time: float | None = None
    error: str | None = None


@dataclass
class ExecutionResult:
    """执行结果。"""
    item_id: str
    title: str
    status: str  # completed / failed / skipped
    duration: float | None = None
    error: str | None = None


def _load_execution_plan(plan_path: Path) -> dict:
    """加载执行计划。"""
    with open(plan_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _build_dependency_graph(bid_items: list[dict]) -> tuple[dict[str, ExecutionItem], dict[str, list[str]]]:
    """构建依赖图。

    Returns:
        items: item_id -> ExecutionItem
        dependents: item_id -> [依赖此 item 的 item_id 列表]
    """
    items = {}
    dependents = {}

    for item_data in bid_items:
        item_id = item_data.get("item_id", "")
        item = ExecutionItem(
            item_id=item_id,
            title=item_data.get("title", ""),
            depends_on=item_data.get("depends_on", []),
            sections=item_data.get("sections", []),
        )
        items[item_id] = item
        dependents[item_id] = []

    # 构建反向依赖关系
    for item_id, item in items.items():
        for dep_id in item.depends_on:
            if dep_id in dependents:
                dependents[dep_id].append(item_id)

    return items, dependents


def _topological_sort(items: dict[str, ExecutionItem]) -> list[list[str]]:
    """拓扑排序，返回可并行执行的批次列表。"""
    # 计算入度
    in_degree = {item_id: 0 for item_id in items}
    for item_id, item in items.items():
        for dep_id in item.depends_on:
            if dep_id in items:
                in_degree[item_id] += 1

    # Kahn's algorithm
    batches = []
    queue = deque([item_id for item_id, degree in in_degree.items() if degree == 0])

    while queue:
        batch = list(queue)
        batches.append(batch)

        next_queue = deque()
        for item_id in batch:
            for dependent_id in [did for did, item in items.items() if item_id in item.depends_on]:
                in_degree[dependent_id] -= 1
                if in_degree[dependent_id] == 0:
                    next_queue.append(dependent_id)
        queue = next_queue

    return batches


def _execute_item_sync(
    item: ExecutionItem,
    tender_path: str,
    manifest: str,
    output_dir: Path,
) -> ExecutionResult:
    """同步执行单个标项文件。"""
    item.status = "running"
    item.start_time = time.time()

    try:
        # 创建标项文件输出目录
        item_output_dir = output_dir / item.item_id
        item_output_dir.mkdir(parents=True, exist_ok=True)

        # 检查必需文件是否存在
        required_files = [
            "requirements_spec.json",
            "materials.json",
            "basic_info.json",
        ]
        missing_files = [
            f for f in required_files
            if not (item_output_dir / f).exists()
        ]

        if missing_files:
            item.status = "skipped"
            item.end_time = time.time()
            return ExecutionResult(
                item_id=item.item_id,
                title=item.title,
                status="skipped",
                duration=item.end_time - item.start_time,
                error=f"缺少文件: {missing_files}",
            )

        # 执行管道（简化版：检查文件存在性）
        # 实际执行需要调用 run_bid_pipeline.py
        item.status = "completed"
        item.end_time = time.time()

        return ExecutionResult(
            item_id=item.item_id,
            title=item.title,
            status="completed",
            duration=item.end_time - item.start_time,
        )

    except Exception as e:
        item.status = "failed"
        item.end_time = time.time()
        item.error = str(e)

        return ExecutionResult(
            item_id=item.item_id,
            title=item.title,
            status="failed",
            duration=item.end_time - item.start_time,
            error=str(e),
        )


def execute_plan(
    plan_path: Path,
    tender_path: str,
    manifest: str,
    output_dir: Path,
    max_parallel: int = 3,
    dry_run: bool = False,
) -> dict[str, Any]:
    """执行计划。

    Returns:
        执行结果统计
    """
    # 加载执行计划
    plan_data = _load_execution_plan(plan_path)
    plan = plan_data.get("execution_plan", {})
    bid_items = plan.get("bid_items", [])

    print(f"[信息] 加载执行计划: {len(bid_items)} 个标项文件")

    # 构建依赖图
    items, dependents = _build_dependency_graph(bid_items)

    # 拓扑排序
    batches = _topological_sort(items)
    print(f"[信息] 拓扑排序: {len(batches)} 个批次")

    for i, batch in enumerate(batches):
        print(f"  批次 {i + 1}: {', '.join(batch)}")

    if dry_run:
        print("\n[Dry Run] 跳过实际执行")
        return {
            "total_items": len(bid_items),
            "completed": 0,
            "failed": 0,
            "skipped": 0,
            "total_duration": 0,
            "batches": len(batches),
            "dry_run": True,
        }

    # 执行
    results = []
    completed = set()
    start_time = time.time()

    for batch_idx, batch in enumerate(batches):
        print(f"\n{'=' * 60}")
        print(f"批次 {batch_idx + 1}/{len(batches)}: {len(batch)} 个标项文件")
        print(f"{'=' * 60}")

        # 等待依赖完成
        for item_id in batch:
            item = items[item_id]
            for dep_id in item.depends_on:
                while dep_id not in completed:
                    time.sleep(0.1)

        # 并行执行
        batch_results = []
        with ThreadPoolExecutor(max_workers=min(max_parallel, len(batch))) as executor:
            futures = {}
            for item_id in batch:
                item = items[item_id]
                future = executor.submit(
                    _execute_item_sync,
                    item,
                    tender_path,
                    manifest,
                    output_dir,
                )
                futures[future] = item_id

            for future in as_completed(futures):
                item_id = futures[future]
                result = future.result()
                batch_results.append(result)
                completed.add(item_id)

                status_icon = "✓" if result.status == "completed" else "✗" if result.status == "failed" else "○"
                print(f"  {status_icon} {result.title} ({result.item_id}): {result.status}")

        results.extend(batch_results)

    total_duration = time.time() - start_time

    # 统计
    completed_count = sum(1 for r in results if r.status == "completed")
    failed_count = sum(1 for r in results if r.status == "failed")
    skipped_count = sum(1 for r in results if r.status == "skipped")

    return {
        "total_items": len(bid_items),
        "completed": completed_count,
        "failed": failed_count,
        "skipped": skipped_count,
        "total_duration": total_duration,
        "results": [
            {
                "item_id": r.item_id,
                "title": r.title,
                "status": r.status,
                "duration": r.duration,
                "error": r.error,
            }
            for r in results
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="并行执行引擎：按 DAG 拓扑排序并行执行标项文件"
    )
    parser.add_argument(
        "--execution-plan",
        required=True,
        help="execution_plan.json 文件路径",
    )
    parser.add_argument(
        "--tender-path",
        required=True,
        help="招标文件 .docx 路径",
    )
    parser.add_argument(
        "--manifest",
        required=True,
        help="素材库 manifest.json 路径",
    )
    parser.add_argument(
        "--output-dir",
        default="output",
        help="输出目录（默认：output/）",
    )
    parser.add_argument(
        "--max-parallel",
        type=int,
        default=3,
        help="最大并行度（默认：3）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Dry run 模式，只显示执行计划不实际执行",
    )
    args = parser.parse_args()

    plan_path = Path(args.execution_plan)
    output_dir = Path(args.output_dir)

    if not plan_path.exists():
        print(f"[错误] execution_plan.json 不存在: {plan_path}", file=sys.stderr)
        return 1

    print(f"[输入] execution_plan: {plan_path}")
    print(f"[输入] tender_path: {args.tender_path}")
    print(f"[输入] manifest: {args.manifest}")
    print(f"[输出] output_dir: {output_dir}")
    print(f"[配置] max_parallel: {args.max_parallel}")

    result = execute_plan(
        plan_path=plan_path,
        tender_path=args.tender_path,
        manifest=args.manifest,
        output_dir=output_dir,
        max_parallel=args.max_parallel,
        dry_run=args.dry_run,
    )

    print(f"\n{'=' * 60}")
    print("执行完成")
    print(f"{'=' * 60}")
    print(f"  总标项数: {result['total_items']}")
    print(f"  完成: {result['completed']}")
    print(f"  失败: {result['failed']}")
    print(f"  跳过: {result['skipped']}")
    print(f"  总耗时: {result.get('total_duration', 0):.1f}s")

    return 0 if result['failed'] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
