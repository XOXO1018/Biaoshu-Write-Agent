"""缺陷收集器：从 quality_report.json 提取缺陷并归类。

读取管道运行后的 quality_report.json，提取缺陷列表，按类型归类，
写入 configs/prompt_improvements/ 目录。

用法：
  python scripts/feedback_collector.py \
    --quality-report output/quality_report.json \
    [--output-dir configs/prompt_improvements/]

缺陷分类：
  - formatting_error: 排版错误 → 更新 Builder 的 format 提示
  - missing_field: 漏填 → 更新 requirements_spec 提取规则
  - wrong_value: 错填 → 更新 content_overrides 撰写提示
  - format_mismatch: 格式不符 → 更新 format_spec.json 规则
  - other: 其他问题
"""

import _path_setup  # noqa: F401 — 必须第一行

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any


# 缺陷类型映射
DEFECT_TYPE_MAP = {
    "format": "formatting_error",
    "排版": "formatting_error",
    "missing": "missing_field",
    "漏填": "missing_field",
    "wrong": "wrong_value",
    "错填": "wrong_value",
    "format_mismatch": "format_mismatch",
    "格式": "format_mismatch",
}


def _classify_defect(defect: dict) -> str:
    """根据缺陷描述归类缺陷类型。"""
    description = str(defect.get("description", "")).lower()
    rule_name = str(defect.get("rule_name", "")).lower()
    message = str(defect.get("message", "")).lower()

    combined = f"{description} {rule_name} {message}"

    for keyword, defect_type in DEFECT_TYPE_MAP.items():
        if keyword in combined:
            return defect_type

    return "other"


def _extract_defects(quality_report: dict) -> list[dict]:
    """从 quality_report.json 提取缺陷列表。"""
    defects = []

    # 从 review_checklist 提取
    review_checklist = quality_report.get("review_checklist", {})
    issues = review_checklist.get("issues", [])
    for issue in issues:
        defects.append({
            "source": "review_checklist",
            "severity": issue.get("severity", "warning"),
            "rule_name": issue.get("rule_name", ""),
            "description": issue.get("description", ""),
            "message": issue.get("message", ""),
        })

    # 从 semantic_review 提取
    semantic_review = quality_report.get("semantic_review", {})
    risk_items = semantic_review.get("risk_items", [])
    for item in risk_items:
        defects.append({
            "source": "semantic_review",
            "severity": item.get("severity", "warning"),
            "rule_name": item.get("category", ""),
            "description": item.get("description", ""),
            "message": item.get("message", ""),
        })

    return defects


def _aggregate_defects(defects: list[dict]) -> dict[str, list[dict]]:
    """按缺陷类型聚合缺陷。"""
    aggregated: dict[str, list[dict]] = {}
    for defect in defects:
        defect_type = _classify_defect(defect)
        if defect_type not in aggregated:
            aggregated[defect_type] = []
        aggregated[defect_type].append(defect)
    return aggregated


def _generate_improvement_suggestion(defect_type: str, defects: list[dict]) -> str:
    """根据缺陷类型生成改进建议。"""
    suggestions = {
        "formatting_error": "建议在 Builder 的 format 提示中增加更明确的格式要求说明",
        "missing_field": "建议在 requirements_spec 提取规则中增加必填字段检查",
        "wrong_value": "建议在 content_overrides 撰写提示中增加示例和约束条件",
        "format_mismatch": "建议更新 format_spec.json 中的格式规范定义",
        "other": "建议人工分析缺陷原因并制定改进措施",
    }
    return suggestions.get(defect_type, suggestions["other"])


def _save_improvement(
    defect_type: str,
    defects: list[dict],
    output_dir: Path,
) -> Path:
    """保存改进记录到 prompt_improvements 目录。"""
    output_dir.mkdir(parents=True, exist_ok=True)

    # 生成改进记录
    improvement = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "defect_type": defect_type,
        "defect_count": len(defects),
        "suggestion": _generate_improvement_suggestion(defect_type, defects),
        "sample_defects": defects[:5],  # 保留最多 5 个样本
    }

    # 追加到 improvement_history.jsonl
    history_path = output_dir / "improvement_history.jsonl"
    with open(history_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(improvement, ensure_ascii=False) + "\n")

    return history_path


def collect_feedback(quality_report_path: Path, output_dir: Path) -> dict[str, Any]:
    """收集反馈并生成改进建议。

    Returns:
        收集结果统计
    """
    # 读取 quality_report.json
    with open(quality_report_path, "r", encoding="utf-8") as f:
        quality_report = json.load(f)

    # 提取缺陷
    defects = _extract_defects(quality_report)
    print(f"[信息] 提取到 {len(defects)} 个缺陷")

    # 按类型聚合
    aggregated = _aggregate_defects(defects)
    print(f"[信息] 缺陷分类:")
    for defect_type, items in aggregated.items():
        print(f"  - {defect_type}: {len(items)} 个")

    # 保存改进记录
    results = {}
    for defect_type, items in aggregated.items():
        history_path = _save_improvement_suggestion(defect_type, items, output_dir)
        results[defect_type] = {
            "count": len(items),
            "history_path": str(history_path),
        }

    return {
        "total_defects": len(defects),
        "defect_types": len(aggregated),
        "results": results,
    }


def _save_improvement_suggestion(
    defect_type: str,
    defects: list[dict],
    output_dir: Path,
) -> Path:
    """保存改进记录到 prompt_improvements 目录。"""
    output_dir.mkdir(parents=True, exist_ok=True)

    # 生成改进记录
    improvement = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "defect_type": defect_type,
        "defect_count": len(defects),
        "suggestion": _generate_improvement_suggestion(defect_type, defects),
        "sample_defects": defects[:5],  # 保留最多 5 个样本
    }

    # 追加到 improvement_history.jsonl
    history_path = output_dir / "improvement_history.jsonl"
    with open(history_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(improvement, ensure_ascii=False) + "\n")

    return history_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="缺陷收集器：从 quality_report.json 提取缺陷并归类"
    )
    parser.add_argument(
        "--quality-report",
        required=True,
        help="quality_report.json 文件路径",
    )
    parser.add_argument(
        "--output-dir",
        default="configs/prompt_improvements",
        help="改进记录输出目录（默认：configs/prompt_improvements/）",
    )
    args = parser.parse_args()

    quality_report_path = Path(args.quality_report)
    output_dir = Path(args.output_dir)

    if not quality_report_path.exists():
        print(f"[错误] quality_report.json 不存在: {quality_report_path}", file=sys.stderr)
        return 1

    print(f"[输入] quality_report: {quality_report_path}")
    print(f"[输出] output_dir: {output_dir}")

    result = collect_feedback(quality_report_path, output_dir)

    print(f"\n{'=' * 60}")
    print("缺陷收集完成")
    print(f"{'=' * 60}")
    print(f"  总缺陷数: {result['total_defects']}")
    print(f"  缺陷类型数: {result['defect_types']}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
