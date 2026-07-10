"""素材匹配经验收集器：收集匹配决策并关联审核结果。

结合 match_decisions + quality_report.json 的审核结果，
生成正向/负向经验，写入 configs/match_experience.jsonl。

用法：
  python scripts/match_experience_collector.py \
    --match-decisions output/match_decisions.json \
    --quality-report output/quality_report.json \
    [--output-dir configs/]

match_decisions.json 格式：
```json
{
  "match_decisions": [
    {
      "section_id": "section-xxx",
      "material_type": "资质证书",
      "selected_path": "D:/素材库/07_资质证书/房地产估价/证书1.png",
      "decision_reason": "招标要求一级房地产估价资质",
      "alternatives_considered": ["证书2.png（二级，不符合）"]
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


def _load_match_decisions(path: Path) -> list[dict]:
    """加载匹配决策。"""
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("match_decisions", [])


def _load_quality_report(path: Path) -> dict:
    """加载质量报告。"""
    if not path.exists():
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _determine_experience_type(
    section_id: str,
    quality_report: dict,
) -> str:
    """根据审核结果判断经验类型。"""
    # 检查 review_checklist
    review_checklist = quality_report.get("review_checklist", {})
    issues = review_checklist.get("issues", [])

    # 查找与该 section 相关的问题
    section_issues = [
        issue for issue in issues
        if section_id in str(issue.get("context", {}))
        or section_id in str(issue.get("message", ""))
    ]

    # 检查是否有严重问题
    has_critical = any(
        issue.get("severity") == "error"
        for issue in section_issues
    )

    if has_critical:
        return "negative"
    elif section_issues:
        return "neutral"
    else:
        return "positive"


def collect_experience(
    match_decisions_path: Path,
    quality_report_path: Path,
    output_dir: Path,
) -> dict[str, Any]:
    """收集素材匹配经验。

    Returns:
        收集结果统计
    """
    # 加载数据
    decisions = _load_match_decisions(match_decisions_path)
    quality_report = _load_quality_report(quality_report_path)

    print(f"[信息] 加载了 {len(decisions)} 个匹配决策")

    # 分析每个决策
    experiences = []
    for decision in decisions:
        section_id = decision.get("section_id", "")
        experience_type = _determine_experience_type(section_id, quality_report)

        experience = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "section_id": section_id,
            "material_type": decision.get("material_type", ""),
            "selected_path": decision.get("selected_path", ""),
            "decision_reason": decision.get("decision_reason", ""),
            "alternatives": decision.get("alternatives_considered", []),
            "experience_type": experience_type,
        }
        experiences.append(experience)

    # 统计
    positive = sum(1 for e in experiences if e["experience_type"] == "positive")
    negative = sum(1 for e in experiences if e["experience_type"] == "negative")
    neutral = sum(1 for e in experiences if e["experience_type"] == "neutral")

    # 保存经验记录
    output_dir.mkdir(parents=True, exist_ok=True)
    experience_path = output_dir / "match_experience.jsonl"
    with open(experience_path, "a", encoding="utf-8") as f:
        for exp in experiences:
            f.write(json.dumps(exp, ensure_ascii=False) + "\n")

    print(f"[输出] match_experience.jsonl: {experience_path}")

    return {
        "total_decisions": len(decisions),
        "positive": positive,
        "negative": negative,
        "neutral": neutral,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="素材匹配经验收集器：收集匹配决策并关联审核结果"
    )
    parser.add_argument(
        "--match-decisions",
        required=True,
        help="match_decisions.json 文件路径",
    )
    parser.add_argument(
        "--quality-report",
        required=True,
        help="quality_report.json 文件路径",
    )
    parser.add_argument(
        "--output-dir",
        default="configs",
        help="输出目录（默认：configs/）",
    )
    args = parser.parse_args()

    match_decisions_path = Path(args.match_decisions)
    quality_report_path = Path(args.quality_report)
    output_dir = Path(args.output_dir)

    if not match_decisions_path.exists():
        print(f"[错误] match_decisions.json 不存在: {match_decisions_path}", file=sys.stderr)
        return 1

    print(f"[输入] match_decisions: {match_decisions_path}")
    print(f"[输入] quality_report: {quality_report_path}")
    print(f"[输出] output_dir: {output_dir}")

    result = collect_experience(match_decisions_path, quality_report_path, output_dir)

    print(f"\n{'=' * 60}")
    print("经验收集完成")
    print(f"{'=' * 60}")
    print(f"  总决策数: {result['total_decisions']}")
    print(f"  正向经验: {result['positive']}")
    print(f"  负向经验: {result['negative']}")
    print(f"  中性经验: {result['neutral']}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
