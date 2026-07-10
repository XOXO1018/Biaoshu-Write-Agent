"""fill_actions 预演检查 — 渲染前模拟执行，检测会被静默跳过的 action。

用法：
  python run_rehearsal.py --actions <fill_actions.json> --parsed <tender_parsed.json> [--strict]
"""
from __future__ import annotations

import _path_setup  # noqa: F401

import argparse
import json
import sys
from pathlib import Path

from app.quality.rehearsal import FillActionRehearsal


def main():
    parser = argparse.ArgumentParser(description="fill_actions 预演检查")
    parser.add_argument("--actions", required=True, help="fill_actions.json 路径")
    parser.add_argument("--parsed", required=True, help="tender_parsed.json 路径")
    parser.add_argument("--section-ranges", help="section_ranges.json 路径（可选）")
    parser.add_argument("--strict", action="store_true", help="warning 也导致 exit(1)")
    parser.add_argument("--output", help="输出报告 JSON 路径")
    args = parser.parse_args()

    actions_path = Path(args.actions)
    parsed_path = Path(args.parsed)

    if not actions_path.exists():
        print(f"[ERROR] fill_actions 文件不存在: {actions_path}")
        sys.exit(1)
    if not parsed_path.exists():
        print(f"[ERROR] tender_parsed 文件不存在: {parsed_path}")
        sys.exit(1)

    actions_data = json.loads(actions_path.read_text(encoding="utf-8"))
    if isinstance(actions_data, dict):
        actions = actions_data.get("fill_actions", actions_data.get("actions", []))
    else:
        actions = actions_data

    parsed = json.loads(parsed_path.read_text(encoding="utf-8"))

    section_ranges = None
    if args.section_ranges:
        sr_path = Path(args.section_ranges)
        if sr_path.exists():
            section_ranges = json.loads(sr_path.read_text(encoding="utf-8"))
    else:
        sr_path = parsed_path.parent / "section_ranges.json"
        if sr_path.exists():
            section_ranges = json.loads(sr_path.read_text(encoding="utf-8"))

    engine = FillActionRehearsal(parsed, section_ranges)
    report = engine.rehearse(actions)

    print(report.summary())

    if args.output:
        output_path = Path(args.output)
        output_path.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n报告已保存: {output_path}")

    if report.has_errors:
        sys.exit(1)
    if args.strict and report.warning_count > 0:
        sys.exit(1)

    print("\n预演通过。")


if __name__ == "__main__":
    main()
