"""步骤 6：渲染标书。

用法：
  python docx_renderer.py <fill_actions.json> <招标文件.docx> <tender_parsed.json> [--output <output.docx>]

读取 fill_actions.json 和解析结果中的 ordered_template_nodes，
基于原招标文件模板渲染最终标书。
"""
from __future__ import annotations

import _path_setup  # noqa: F401

import argparse
import json
from pathlib import Path
from typing import Any

from app.generation.content_filler import FillAction
from app.generation.minimal_docx_editor import MinimalDocxEditor


def _deserialize_fill_actions(data: list[dict]) -> list[FillAction]:
    """将 JSON dict 列表反序列化为 FillAction 对象列表。"""
    actions = []
    for item in data:
        actions.append(FillAction(
            anchor_id=item["anchor_id"],
            field_name=item["field_name"],
            value=item.get("value", ""),
            preserve_underline=item.get("preserve_underline", True),
            anchor_text=item.get("anchor_text"),
            target_type=item.get("target_type", "paragraph"),
            status=item.get("status", "pending"),
            reason=item.get("reason"),
            metadata=item.get("metadata", {}),
        ))
    return actions


def _load_ordered_template_nodes(parsed_data: dict, parsed_path: Path) -> list[dict]:
    sidecar_path = parsed_path.parent / "template_structure.json"
    if sidecar_path.exists():
        sidecar_data = json.loads(sidecar_path.read_text(encoding="utf-8"))
        nodes = sidecar_data.get("ordered_template_nodes", [])
        if nodes:
            return nodes
    template_structure = parsed_data.get("template_structure", {})
    nodes = template_structure.get("ordered_template_nodes", [])
    if nodes:
        return nodes
    return parsed_data["ordered_template_nodes"]


def render_docx(
    fill_actions_path: str | Path,
    tender_path: str | Path,
    parsed_path: str | Path,
    output_path: str | Path,
    format_override: dict[str, Any] | None = None,
    skip_blocks: set[str] | None = None,
) -> str:
    """渲染标书 docx。

    Args:
        format_override: 格式覆盖配置，当招标文件有实质性格式要求时传入。
                         为 None 时使用 format_spec.json 默认值。
        skip_blocks: 需要跳过的 block_id 集合（如封面、目录页）。
    """
    fill_actions_data = json.loads(Path(fill_actions_path).read_text(encoding="utf-8"))
    parsed_path = Path(parsed_path)
    parsed_data = json.loads(parsed_path.read_text(encoding="utf-8"))

    actions = _deserialize_fill_actions(
        fill_actions_data if isinstance(fill_actions_data, list)
        else fill_actions_data.get("fill_actions", [])
    )
    ordered_template_nodes = _load_ordered_template_nodes(parsed_data, parsed_path)

    if skip_blocks:
        ordered_template_nodes = [
            n for n in ordered_template_nodes if n.get("block_id") not in skip_blocks
        ]

    editor = MinimalDocxEditor()
    result_path = editor.render_from_source(
        source_doc_path=str(tender_path),
        output_path=str(output_path),
        ordered_template_nodes=ordered_template_nodes,
        actions=actions,
    )

    from app.generation.format_enforcer import FormatEnforcer
    enforcer = FormatEnforcer()
    enforcer.apply_to_file(result_path, override_config=format_override)

    return result_path


def main() -> None:
    parser = argparse.ArgumentParser(description="渲染标书")
    parser.add_argument("fill_actions", help="fill_actions.json 路径")
    parser.add_argument("tender_path", help="原招标文件 .docx 路径")
    parser.add_argument("parsed_path", help="tender_parsed.json 路径")
    parser.add_argument("--output", "-o", default=None, help="输出 docx 路径（默认与 parsed_path 同目录）")
    args = parser.parse_args()
    if args.output is None:
        args.output = str(Path(args.parsed_path).parent / "generated_bid.docx")

    result_path = render_docx(args.fill_actions, args.tender_path, args.parsed_path, args.output)
    size_kb = Path(result_path).stat().st_size / 1024
    print(f"标书已生成: {result_path} ({size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
