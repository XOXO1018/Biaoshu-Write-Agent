"""验证 instruction.json 的完整性，检查是否遗漏需要 builder 的章节。

用法：
  python validate_instruction_completeness.py \
    --tender-parsed output/tender_parsed.json \
    --instruction output/instruction.json \
    [--requirements-spec output/requirements_spec.json]

输出：
  - 返回码 0：所有需要 builder 的章节都已配置
  - 返回码 1：发现遗漏章节
"""
from __future__ import annotations

import os as _os, sys as _sys
_os.environ.setdefault("PYTHONUTF8", "1")
if hasattr(_sys.stdout, "reconfigure"):
    _sys.stdout.reconfigure(encoding="utf-8")
if hasattr(_sys.stderr, "reconfigure"):
    _sys.stderr.reconfigure(encoding="utf-8")


import argparse
import json
import sys
from pathlib import Path


# 需要 builder 的 doc_section 列表（从 DocTypeRegistry 同步）
BUILDER_REQUIRED_DOC_SECTIONS = {
    "service_team",
    "performance_cases",
    "financial_report",
    "years_of_experience",
    "enterprise_credit",
    "management_certification",
    "qualification_certificate",
}


def validate_completeness(
    tender_parsed: dict,
    instruction: dict,
    requirements_spec: dict | None = None,
) -> list[dict]:
    """检查 instruction 是否覆盖了所有需要 builder 的章节。

    返回：遗漏的章节列表，每项包含 section_id、title、doc_section
    """
    # 如果提供了 requirements_spec，收集 type=skip 的 section_id
    skip_section_ids: set[str] = set()
    if requirements_spec:
        for s in requirements_spec.get("section_requirements", []):
            if s.get("type") == "skip":
                skip_section_ids.add(s.get("section_id", ""))

    template_blocks = tender_parsed.get("template_blocks", [])

    # 找出所有需要 builder 的 section（排除 type=skip 的）
    required_sections = []
    for block in template_blocks:
        doc_section = block.get("doc_section")
        block_id = block.get("block_id")
        if doc_section in BUILDER_REQUIRED_DOC_SECTIONS and block_id not in skip_section_ids:
            required_sections.append({
                "section_id": block_id,
                "title": block.get("title", ""),
                "doc_section": doc_section,
            })

    if not required_sections:
        return []

    # 检查 instruction 中是否有配置
    missing = []

    for section in required_sections:
        doc_section = section["doc_section"]
        section_id = section["section_id"]

        # 检查顶层字段（service_team / performance_cases）
        if doc_section in ("service_team", "performance_cases"):
            if doc_section not in instruction or not instruction[doc_section]:
                missing.append(section)
                continue

        # 检查 section_overrides 中是否有配置
        section_overrides = instruction.get("section_overrides", [])
        found = any(
            override.get("section_id") == section_id
            for override in section_overrides
        )

        if not found:
            # 检查是否在 content_overrides 中（可能是 content_compose）
            # 这里简化处理，只要不在 section_overrides 就认为可能遗漏
            missing.append(section)

    return missing


def main() -> None:
    parser = argparse.ArgumentParser(description="验证 instruction.json 完整性")
    parser.add_argument("--tender-parsed", required=True, help="tender_parsed.json 路径")
    parser.add_argument("--instruction", required=True, help="instruction.json 路径")
    parser.add_argument("--requirements-spec", default=None, help="requirements_spec.json 路径（可选，用于排除 type=skip 的 section）")
    args = parser.parse_args()

    tender_parsed = json.loads(Path(args.tender_parsed).read_text(encoding="utf-8"))
    instruction = json.loads(Path(args.instruction).read_text(encoding="utf-8"))
    requirements_spec = None
    if args.requirements_spec:
        requirements_spec = json.loads(Path(args.requirements_spec).read_text(encoding="utf-8"))

    missing = validate_completeness(tender_parsed, instruction, requirements_spec)

    if not missing:
        print("✓ 所有需要 builder 的章节都已配置")
        sys.exit(0)

    print(f"✗ 发现 {len(missing)} 个遗漏章节：\n")
    for section in missing:
        print(f"  - {section['title']}")
        print(f"    section_id: {section['section_id']}")
        print(f"    doc_section: {section['doc_section']}")
        print(f"    需要在 instruction.json 中添加配置\n")

    sys.exit(1)


if __name__ == "__main__":
    main()
