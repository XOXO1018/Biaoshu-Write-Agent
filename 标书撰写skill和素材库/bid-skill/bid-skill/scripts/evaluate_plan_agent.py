"""Plan Agent 评估脚本。

读取 execution_plan.json 和人工标注的 ground_truth，计算匹配准确率、
召回率、F1、confidence 分布等指标，用于 Prompt 调优。

用法：
  python scripts/evaluate_plan_agent.py \
    --execution-plan output/execution_plan.json \
    --ground-truth configs/plan_agent_prompt_tuning/ground_truth/xxx.json \
    [--output-dir configs/plan_agent_evaluation/]

地面真值格式 (ground_truth.json):
```json
{
  "bid_items": [
    {
      "item_id": "标项一",
      "sections": [
        {
          "section_id": "section-xxx",
          "matched_doc_type": "service_team",
          "action": "use_existing_builder"
        }
      ]
    }
  ]
}
```
"""

import _path_setup  # noqa: F401 — 必须第一行

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any


def _load_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _extract_sections(plan: dict) -> dict[str, dict]:
    """从 execution_plan 提取 section_id → 匹配结果 的映射。"""
    sections = {}
    for item in plan.get("execution_plan", {}).get("bid_items", []):
        for section in item.get("sections", []):
            section_id = section.get("section_id", "")
            if section_id:
                sections[section_id] = {
                    "matched_doc_type": section.get("matched_doc_type"),
                    "confidence": section.get("confidence", 0),
                    "action": section.get("action", ""),
                    "reasoning": section.get("reasoning", ""),
                }
    return sections


def _extract_ground_truth(gt: dict) -> dict[str, dict]:
    """从 ground_truth 提取 section_id → 正确答案 的映射。"""
    sections = {}
    for item in gt.get("bid_items", []):
        for section in item.get("sections", []):
            section_id = section.get("section_id", "")
            if section_id:
                sections[section_id] = {
                    "matched_doc_type": section.get("matched_doc_type"),
                    "action": section.get("action", ""),
                }
    return sections


def evaluate(
    plan_sections: dict[str, dict],
    gt_sections: dict[str, dict],
) -> dict[str, Any]:
    """评估 Plan Agent 的匹配结果。

    Returns:
        评估结果字典，包含准确率、召回率、F1 等指标
    """
    # 找出共同的 section
    common_ids = set(plan_sections.keys()) & set(gt_sections.keys())
    only_in_plan = set(plan_sections.keys()) - set(gt_sections.keys())
    only_in_gt = set(gt_sections.keys()) - set(plan_sections.keys())

    # 计算匹配指标
    true_positive = 0
    false_positive = 0
    false_negative = 0
    details = []

    for section_id in sorted(common_ids):
        plan_result = plan_sections[section_id]
        gt_result = gt_sections[section_id]

        plan_doc_type = plan_result.get("matched_doc_type")
        gt_doc_type = gt_result.get("matched_doc_type")
        plan_action = plan_result.get("action")
        gt_action = gt_result.get("action")

        # 判断是否匹配正确
        is_correct = False
        if plan_doc_type == gt_doc_type and plan_action == gt_action:
            is_correct = True
        elif plan_doc_type == gt_doc_type and plan_action == "use_existing_builder":
            is_correct = True
        elif gt_doc_type is None and plan_action == "capability_gap":
            is_correct = True

        if is_correct:
            true_positive += 1
        else:
            if plan_doc_type is not None and gt_doc_type is not None:
                false_positive += 1
            elif plan_doc_type is None and gt_doc_type is not None:
                false_negative += 1

        details.append({
            "section_id": section_id,
            "plan_doc_type": plan_doc_type,
            "gt_doc_type": gt_doc_type,
            "plan_action": plan_action,
            "gt_action": gt_action,
            "confidence": plan_result.get("confidence", 0),
            "is_correct": is_correct,
        })

    # 计算指标
    precision = true_positive / (true_positive + false_positive) if (true_positive + false_positive) > 0 else 0
    recall = true_positive / (true_positive + false_negative) if (true_positive + false_negative) > 0 else 0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0

    # Confidence 分布
    confidences = [d["confidence"] for d in details]
    low_confidence_count = sum(1 for c in confidences if c < 0.7)

    return {
        "total_sections": len(common_ids),
        "only_in_plan": len(only_in_plan),
        "only_in_gt": len(only_in_gt),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "accuracy": true_positive / len(common_ids) if common_ids else 0,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "low_confidence_count": low_confidence_count,
        "low_confidence_rate": low_confidence_count / len(confidences) if confidences else 0,
        "avg_confidence": sum(confidences) / len(confidences) if confidences else 0,
        "details": details,
    }


def _generate_report(result: dict, output_path: Path) -> None:
    """生成评估报告。"""
    lines = ["# Plan Agent 评估报告\n"]
    lines.append(f"生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}\n")

    lines.append("## 核心指标\n")
    lines.append(f"| 指标 | 值 |")
    lines.append(f"|------|-----|")
    lines.append(f"| 总章节数 | {result['total_sections']} |")
    lines.append(f"| 匹配正确 | {result['true_positive']} |")
    lines.append(f"| 误匹配 | {result['false_positive']} |")
    lines.append(f"| 漏匹配 | {result['false_negative']} |")
    lines.append(f"| **准确率** | **{result['accuracy']:.1%}** |")
    lines.append(f"| 精确率 | {result['precision']:.1%} |")
    lines.append(f"| 召回率 | {result['recall']:.1%} |")
    lines.append(f"| F1 | {result['f1']:.1%} |")
    lines.append("")

    lines.append("## Confidence 分布\n")
    lines.append(f"| 指标 | 值 |")
    lines.append(f"|------|-----|")
    lines.append(f"| 平均 Confidence | {result['avg_confidence']:.2f} |")
    lines.append(f"| 低 Confidence (< 0.7) | {result['low_confidence_count']} ({result['low_confidence_rate']:.1%}) |")
    lines.append("")

    # 错误详情
    errors = [d for d in result["details"] if not d["is_correct"]]
    if errors:
        lines.append("## 错误详情\n")
        lines.append("| Section ID | Plan DocType | GT DocType | Plan Action | GT Action | Confidence |")
        lines.append("|-----------|-------------|-----------|-------------|-----------|------------|")
        for d in errors:
            lines.append(
                f"| {d['section_id']} | {d['plan_doc_type'] or '—'} | {d['gt_doc_type'] or '—'} | "
                f"{d['plan_action']} | {d['gt_action']} | {d['confidence']:.2f} |"
            )
        lines.append("")

    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Plan Agent 评估脚本"
    )
    parser.add_argument(
        "--execution-plan",
        required=True,
        help="execution_plan.json 文件路径",
    )
    parser.add_argument(
        "--ground-truth",
        required=True,
        help="ground_truth.json 文件路径",
    )
    parser.add_argument(
        "--output-dir",
        default="configs/plan_agent_evaluation",
        help="评估结果输出目录（默认：configs/plan_agent_evaluation/）",
    )
    args = parser.parse_args()

    # 加载文件
    plan_path = Path(args.execution_plan)
    gt_path = Path(args.ground_truth)

    if not plan_path.exists():
        print(f"[错误] execution_plan.json 不存在: {plan_path}", file=sys.stderr)
        return 1

    if not gt_path.exists():
        print(f"[错误] ground_truth.json 不存在: {gt_path}", file=sys.stderr)
        return 1

    print(f"[输入] execution_plan: {plan_path}")
    print(f"[输入] ground_truth: {gt_path}")

    plan = _load_json(plan_path)
    gt = _load_json(gt_path)

    # 提取 sections
    plan_sections = _extract_sections(plan)
    gt_sections = _extract_ground_truth(gt)

    print(f"[信息] execution_plan 包含 {len(plan_sections)} 个 sections")
    print(f"[信息] ground_truth 包含 {len(gt_sections)} 个 sections")

    # 评估
    print("\n[评估] 计算匹配指标...")
    result = evaluate(plan_sections, gt_sections)

    # 输出核心指标
    print(f"\n{'=' * 60}")
    print("评估结果")
    print(f"{'=' * 60}")
    print(f"  总章节数: {result['total_sections']}")
    print(f"  匹配正确: {result['true_positive']}")
    print(f"  误匹配: {result['false_positive']}")
    print(f"  漏匹配: {result['false_negative']}")
    print(f"  准确率: {result['accuracy']:.1%}")
    print(f"  精确率: {result['precision']:.1%}")
    print(f"  召回率: {result['recall']:.1%}")
    print(f"  F1: {result['f1']:.1%}")
    print(f"  平均 Confidence: {result['avg_confidence']:.2f}")
    print(f"  低 Confidence (< 0.7): {result['low_confidence_count']} ({result['low_confidence_rate']:.1%})")

    # 检查是否达标
    if result["accuracy"] >= 0.9:
        print(f"\n✅ 准确率 {result['accuracy']:.1%} >= 90%，达标！")
    else:
        print(f"\n⚠️  准确率 {result['accuracy']:.1%} < 90%，未达标")

    # 保存结果
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # 保存 JSON 结果
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    json_output = output_dir / f"run_{timestamp}.json"
    with open(json_output, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"\n[输出] JSON 结果: {json_output}")

    # 保存 Markdown 报告
    md_output = output_dir / f"run_{timestamp}.md"
    _generate_report(result, md_output)
    print(f"[输出] Markdown 报告: {md_output}")

    return 0 if result["accuracy"] >= 0.9 else 1


if __name__ == "__main__":
    sys.exit(main())
