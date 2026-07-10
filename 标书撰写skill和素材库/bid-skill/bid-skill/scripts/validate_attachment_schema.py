"""验证 materials.json 或 enterprise_profile.attachments 是否符合标准 schema

用法：
  python validate_attachment_schema.py <materials.json>
  python validate_attachment_schema.py <instruction.json> --from-instruction

输出：
  - 验证结果（是否符合 schema）
  - 缺失的必需字段
  - 未定义的键名（可能是拼写错误）
  - 类型错误
"""
from __future__ import annotations

import _path_setup  # noqa: F401

import argparse
import json
import sys
from pathlib import Path

from app.contracts.attachment_schema import (
    STANDARD_ATTACHMENT_SCHEMA,
    get_schema_by_key,
    normalize_attachments,
    validate_attachments,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="验证 attachments 是否符合标准 schema")
    parser.add_argument("input", help="materials.json 或 instruction.json 路径")
    parser.add_argument("--from-instruction", action="store_true", help="从 instruction.json 中提取 enterprise_profile.attachments")
    parser.add_argument("--normalize", action="store_true", help="输出规范化后的 attachments")
    parser.add_argument("--output", "-o", default=None, help="规范化后的输出路径")
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        print(f"错误：文件不存在 {input_path}")
        sys.exit(1)

    data = json.loads(input_path.read_text(encoding="utf-8"))

    # 提取 attachments
    if args.from_instruction:
        attachments = data.get("enterprise_profile", {}).get("attachments", {})
    else:
        attachments = data.get("attachments", {})

    if not attachments:
        print("警告：未找到 attachments 字段")
        sys.exit(1)

    # 验证
    print("=" * 60)
    print("Attachment Schema 验证报告")
    print("=" * 60)
    print(f"输入文件: {input_path}")
    print(f"字段数量: {len(attachments)}")
    print()

    validation_result = validate_attachments(attachments)

    if validation_result["valid"]:
        print("✓ 验证通过：所有字段符合 schema 规范")
    else:
        print("✗ 验证失败：发现以下问题")

    print()

    # 缺失的必需字段
    if validation_result["missing_required"]:
        print("缺失的必需字段:")
        for key in validation_result["missing_required"]:
            schema = get_schema_by_key(key)
            print(f"  - {key} ({schema.display_name if schema else ''})")
        print()

    # 未定义的键名
    if validation_result["unknown_keys"]:
        print("未定义的键名（可能是拼写错误）:")
        for key in validation_result["unknown_keys"]:
            print(f"  - {key}")
        print()

    # 类型错误
    if validation_result["type_errors"]:
        print("类型错误:")
        for error in validation_result["type_errors"]:
            print(f"  - {error['key']}: 期望 {error['expected']}, 实际 {error['actual']}")
        print()

    # 规范化
    if args.normalize:
        normalized = normalize_attachments(attachments)
        output_text = json.dumps({"attachments": normalized}, ensure_ascii=False, indent=2)

        if args.output:
            out_path = Path(args.output)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(output_text, encoding="utf-8")
            print(f"规范化后的 attachments 已保存: {out_path}")
        else:
            print("规范化后的 attachments:")
            print(output_text)

    # 显示 schema 统计
    print()
    print("=" * 60)
    print("Schema 统计")
    print("=" * 60)
    print(f"标准字段总数: {len(STANDARD_ATTACHMENT_SCHEMA)}")
    print(f"必需字段数: {len([f for f in STANDARD_ATTACHMENT_SCHEMA if f.required])}")
    print(f"可选字段数: {len([f for f in STANDARD_ATTACHMENT_SCHEMA if not f.required])}")
    print()

    categories = {}
    for field in STANDARD_ATTACHMENT_SCHEMA:
        categories.setdefault(field.category, []).append(field)

    print("按分类统计:")
    for cat, fields in categories.items():
        print(f"  {cat}: {len(fields)} 个字段")

    sys.exit(0 if validation_result["valid"] else 1)


if __name__ == "__main__":
    main()
