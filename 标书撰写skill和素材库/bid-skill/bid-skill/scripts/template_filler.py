"""模板填充器：从 instruction.json + tender_parsed.json 生成 fill_actions.json。

读取 instruction.json（包含 mapped_fields、section_overrides、field_packs）
和 tender_parsed.json（包含 template_paragraphs、template_blocks、template_tables），
将它们转换为渲染器可消费的 FillAction 列表。

用法：
    from template_filler import generate_fill_actions
    fill_result = generate_fill_actions(instruction_path, parsed_path, tender_path)
    # fill_result = {"fill_actions": [...]}

    # 或命令行：
    python template_filler.py --instruction <instruction.json> --tender-parsed <tender_parsed.json> --output <fill_actions.json>
"""
from __future__ import annotations

import _path_setup  # noqa: F401

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from app.generation.content_filler import ContentFiller


def _paragraph_text(para: dict) -> str:
    return (para.get("raw_text") or para.get("text") or "").strip()


def _build_paragraph_map(template_paragraphs: list[dict]) -> dict[int, dict]:
    """paragraph_index → paragraph dict"""
    return {p["paragraph_index"]: p for p in template_paragraphs if "paragraph_index" in p}


def _find_anchor_for_field(
    field_name: str,
    paragraph_map: dict[int, dict],
    template_blocks: list[dict],
) -> int | None:
    """为 mapped_field 中的字段找到合适的锚点段落索引。

    策略：
    1. 在 template_blocks 中查找匹配的 doc_type/block
    2. 找 block 内的空白段落（空段或含占位符的段落）
    3. 回退到 content_filler 的锚点匹配
    """
    # 尝试通过 block 的 doc_type 匹配
    field_to_block_type = {
        "project_name": ["letter_of_bid", "bid_cover"],
        "bid_no": ["letter_of_bid", "bid_cover"],
        "company_name": ["bid_cover", "letter_of_bid"],
        "legal_representative": ["letter_of_bid", "bidder_introduction"],
        "service_date": ["letter_of_bid", "commitment_letter"],
        "amount": ["bid_summary_table", "letter_of_bid"],
        "amount_upper": ["bid_summary_table"],
    }
    block_types = field_to_block_type.get(field_name, [])

    for block in template_blocks:
        doc_type = block.get("doc_section", "")
        if doc_type in block_types:
            para_indexes = block.get("paragraph_indexes", [])
            for pidx in para_indexes:
                para = paragraph_map.get(pidx)
                if para and not _paragraph_text(para):
                    return pidx

    # 回退：遍历所有段落找关键词匹配
    for pidx, para in paragraph_map.items():
        text = _paragraph_text(para)
        if not text:
            continue
        # 段落中包含字段名对应的占位符标记
        lower = text.lower()
        field_hints = {
            "project_name": ["项目名称", "项目名"],
            "bid_no": ["招标编号", "投标编号"],
            "company_name": ["投标人", "公司名称"],
            "legal_representative": ["法定代表人", "法人代表"],
            "service_date": ["日期", "签署日期"],
            "amount": ["投标总价", "报价金额"],
            "amount_upper": ["大写金额", "大写"],
        }
        hints = field_hints.get(field_name, [])
        for hint in hints:
            if hint in lower:
                return pidx

    return None


def _build_paragraph_actions(
    mapped_fields: dict[str, str],
    paragraph_map: dict[int, dict],
    template_blocks: list[dict],
) -> list[dict[str, Any]]:
    """为 mapped_fields 中的每个字段生成段落填充 action。"""
    actions = []
    for field_name, value in mapped_fields.items():
        if not field_name or not str(value):
            continue

        anchor_pidx = _find_anchor_for_field(field_name, paragraph_map, template_blocks)
        if anchor_pidx is not None:
            para = paragraph_map[anchor_pidx]
            actions.append({
                "anchor_id": f"p-{anchor_pidx}",
                "field_name": field_name,
                "value": str(value),
                "preserve_underline": True,
                "anchor_text": (para.get("raw_text") or para.get("text") or "").strip()[:80],
                "target_type": "paragraph",
                "status": "ready",
                "reason": None,
                "metadata": {
                    "paragraph_index": anchor_pidx,
                    "block_type": para.get("block_type", ""),
                    "render_mode": "replace_full",
                    "routes": [f"p-{anchor_pidx}"],
                    "field_route_count": 1,
                },
            })
        else:
            # 找不到锚点，标记为 unresolved
            actions.append({
                "anchor_id": f"anchor::{field_name}",
                "field_name": field_name,
                "value": str(value),
                "preserve_underline": True,
                "anchor_text": None,
                "target_type": "paragraph",
                "status": "unresolved",
                "reason": f"未找到字段 {field_name} 对应的锚点段落",
                "metadata": {"routes": [], "field_route_count": 0},
            })
    return actions


def _build_section_override_actions(
    section_overrides: list[dict],
    paragraph_map: dict[int, dict],
) -> list[dict[str, Any]]:
    """为 section_overrides 生成渲染 action。"""
    actions = []
    for override in section_overrides:
        section_id = override.get("section_id", "")
        mode = override.get("mode", "evidence_attach")
        anchor_pidx = override.get("anchor_paragraph_index")
        range_start = override.get("paragraph_range_start")
        range_end = override.get("paragraph_range_end")

        if mode == "evidence_attach":
            images = override.get("images", [])
            if not images:
                continue
            para = paragraph_map.get(anchor_pidx, {}) if anchor_pidx is not None else {}
            actions.append({
                "anchor_id": f"p-{anchor_pidx}" if anchor_pidx is not None else f"section::{section_id}",
                "field_name": f"evidence_{section_id}",
                "value": images[0] if len(images) == 1 else json.dumps(images, ensure_ascii=False),
                "preserve_underline": False,
                "anchor_text": (para.get("raw_text") or para.get("text") or "").strip()[:80] if para else None,
                "target_type": "image_insertion",
                "status": "ready",
                "reason": None,
                "metadata": {
                    "paragraph_index": anchor_pidx,
                    "block_type": "evidence",
                    "render_mode": "evidence_attach",
                    "images": images,
                    "routes": [f"p-{anchor_pidx}"] if anchor_pidx is not None else [],
                    "field_route_count": len(images),
                    "paragraph_range_start": range_start,
                    "paragraph_range_end": range_end,
                },
            })

        elif mode == "content_compose":
            content = override.get("content", "")
            if not content:
                continue
            para = paragraph_map.get(anchor_pidx, {}) if anchor_pidx is not None else {}
            actions.append({
                "anchor_id": f"p-{anchor_pidx}" if anchor_pidx is not None else f"section::{section_id}",
                "field_name": f"content_{section_id}",
                "value": content,
                "preserve_underline": False,
                "anchor_text": (para.get("raw_text") or para.get("text") or "").strip()[:80] if para else None,
                "target_type": "paragraph",
                "status": "ready",
                "reason": None,
                "metadata": {
                    "paragraph_index": anchor_pidx,
                    "block_type": "content_body",
                    "render_mode": "fill_empty_region",
                    "routes": [f"p-{anchor_pidx}"] if anchor_pidx is not None else [],
                    "field_route_count": 1,
                    "paragraph_range_start": range_start,
                    "paragraph_range_end": range_end,
                },
            })

        elif mode == "docx_merge":
            source_docx = override.get("source_docx", "")
            if not source_docx:
                continue
            para = paragraph_map.get(anchor_pidx, {}) if anchor_pidx is not None else {}
            actions.append({
                "anchor_id": f"p-{anchor_pidx}::docx_merge" if anchor_pidx is not None else f"section::{section_id}",
                "field_name": f"content_{section_id}",
                "value": source_docx,
                "preserve_underline": False,
                "anchor_text": (para.get("raw_text") or para.get("text") or "").strip()[:80] if para else None,
                "target_type": "paragraph",
                "status": "ready",
                "reason": None,
                "metadata": {
                    "paragraph_index": anchor_pidx,
                    "block_type": "content_body",
                    "render_mode": "docx_merge",
                    "routes": [f"p-{anchor_pidx}"] if anchor_pidx is not None else [],
                    "field_route_count": 1,
                    "paragraph_range_start": range_start,
                    "paragraph_range_end": range_end,
                },
            })

    return actions


def generate_fill_actions(
    instruction_path: str | Path,
    parsed_path: str | Path,
    tender_path: str | Path,
) -> dict[str, Any]:
    """从 instruction.json + tender_parsed.json 生成 fill_actions.json。

    Args:
        instruction_path: instruction.json 路径
        parsed_path: tender_parsed.json 路径
        tender_path: 招标文件 .docx 路径（保留参数兼容性，当前不直接使用）

    Returns:
        {"fill_actions": [...]}
    """
    instruction = json.loads(Path(instruction_path).read_text(encoding="utf-8"))
    parsed = json.loads(Path(parsed_path).read_text(encoding="utf-8"))

    mapped_fields = instruction.get("mapped_fields", {})
    section_overrides = instruction.get("section_overrides", [])
    template_paragraphs = parsed.get("template_paragraphs", [])
    template_blocks = parsed.get("template_blocks", [])

    paragraph_map = _build_paragraph_map(template_paragraphs)

    actions = []

    # 1. 段落级字段填充（mapped_fields → fill_action）
    para_actions = _build_paragraph_actions(mapped_fields, paragraph_map, template_blocks)
    actions.extend(para_actions)

    # 2. section 级覆盖（section_overrides → fill_action）
    section_actions = _build_section_override_actions(section_overrides, paragraph_map)
    actions.extend(section_actions)

    print(f"  生成 {len(actions)} 个 fill_actions"
          f" (段落填充={len(para_actions)}, section覆盖={len(section_actions)})")

    return {"fill_actions": actions}


def main() -> int:
    parser = argparse.ArgumentParser(description="模板填充器：生成 fill_actions.json")
    parser.add_argument("--instruction", required=True, help="instruction.json 路径")
    parser.add_argument("--tender-parsed", required=True, help="tender_parsed.json 路径")
    parser.add_argument("--tender-path", default="", help="招标文件 .docx 路径")
    parser.add_argument("--output", "-o", default=None, help="输出 fill_actions.json 路径")
    args = parser.parse_args()

    result = generate_fill_actions(
        args.instruction,
        args.tender_parsed,
        args.tender_path or "",
    )

    output = json.dumps(result, ensure_ascii=False, indent=2, default=str)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output, encoding="utf-8")
        print(f"fill_actions.json 已保存: {out_path}")
    else:
        print(output)

    return 0


if __name__ == "__main__":
    sys.exit(main())
