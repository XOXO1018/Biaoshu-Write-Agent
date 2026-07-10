"""步骤 1：解析招标文件。

用法：
  python tender_parser.py <招标文件.docx> [--output <输出.json>]

输出 JSON 包含：
  - chapters: 章节列表（含段落文本，供 Claude 逐章阅读）
  - template_blocks / anchor_candidates / template_paragraphs / template_tables
  - ordered_template_nodes: 渲染器需要的节点序列
  - metadata: 段落/表格/章节统计
"""
from __future__ import annotations

import _path_setup  # noqa: F401  — 注入 bid 项目路径

import argparse
import hashlib
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from app.agents.base import AgentContext
from app.agents.composition_requirements_agent import CompositionRequirementsAgent
from app.agents.document_parse_agent import DocumentParseAgent
from app.agents.template_agent import TemplateAgent
from app.contracts.document_ir import DocumentIR


# tender_parsed.json 中由 TemplateAgent 生成的结构化字段
# 这些字段会被原样写入输出 JSON，供下游 template_filler / docx_renderer 使用
_TEMPLATE_STRUCTURE_KEYS = (
    "template_outline",        # 章节大纲（标题层级树）
    "template_blocks",         # 核心：section 级别的 block 列表，含 doc_section/doc_type/anchors
    "anchor_candidates",       # 锚点候选列表（段落级别的可填充位置）
    "template_paragraphs",     # 所有段落的序列化列表
    "template_tables",         # 所有表格的序列化列表
    "table_anchor_candidates", # 表格内的锚点候选
    "ordered_template_nodes",  # 渲染器需要的段落+表格交织节点序列（保留原始顺序）
)


def _serialize_table(table_node) -> dict:
    """将 TableNode 序列化为 dict。"""
    rows = []
    for row in table_node.rows:
        rows.append([cell.text for cell in row])
    return {"table_index": table_node.index, "rows": rows}


def _serialize_chapters(document_ir: DocumentIR) -> list[dict]:
    """将章节序列化为带段落文本的 dict 列表，供 Claude 逐章阅读。

    输出字段：
      - paragraphs_text / tables: 保留旧格式（下游渲染器依赖）
      - content_stream: 按文档原始顺序交织段落和表格，供 AI 阅读
    """
    # 预建 table 索引，按 table_index 快速查找
    table_by_index = {t.index: t for t in document_ir.tables}

    result = []
    for chapter in document_ir.chapters:
        paragraphs_text = []
        tables_in_chapter = []
        content_stream = []

        for p in document_ir.paragraphs:
            if chapter.start_paragraph <= p.index <= (chapter.end_paragraph or p.index):
                paragraphs_text.append(p.raw_text or p.text)
        for t in document_ir.tables:
            if t.chapter == chapter.title:
                tables_in_chapter.append(_serialize_table(t))

        # 按 body_nodes 的 order_index 顺序交织段落和表格
        for node in document_ir.body_nodes:
            if node.node_type == "paragraph" and node.paragraph_index is not None:
                p_idx = node.paragraph_index
                if chapter.start_paragraph <= p_idx <= (chapter.end_paragraph or p_idx):
                    p = document_ir.paragraphs[p_idx]
                    text = (p.raw_text or p.text).strip()
                    if text:
                        content_stream.append({
                            "type": "paragraph",
                            "paragraph_index": p_idx,
                            "text": text,
                        })
            elif node.node_type == "table" and node.table_index is not None:
                t = table_by_index.get(node.table_index)
                if t and t.chapter == chapter.title:
                    content_stream.append({
                        "type": "table",
                        "table_index": t.index,
                        "rows": [[cell.text for cell in row] for row in t.rows],
                    })

        result.append({
            "title": chapter.title,
            "start_paragraph": chapter.start_paragraph,
            "end_paragraph": chapter.end_paragraph,
            "level": chapter.level,
            "paragraphs_text": paragraphs_text,
            "tables": tables_in_chapter,
            "content_stream": content_stream,
        })
    return result


def _paragraph_text(para: dict) -> str:
    return (para.get("raw_text") or para.get("text") or "").strip()


def _build_section_ranges(template_paragraphs: list[dict]) -> list[dict]:
    paragraphs = sorted(
        (p for p in template_paragraphs if p.get("paragraph_index") is not None),
        key=lambda item: item.get("paragraph_index", 0),
    )
    section_starts: list[dict] = []
    seen: set[str] = set()
    for para in paragraphs:
        block_id = para.get("block_id")
        if not block_id or not str(block_id).startswith("section-") or block_id in seen:
            continue
        seen.add(block_id)
        section_starts.append({
            "section_id": block_id,
            "title": _paragraph_text(para),
            "start_paragraph_index": para.get("paragraph_index"),
        })

    ranges: list[dict] = []
    for i, item in enumerate(section_starts):
        start = item.get("start_paragraph_index")
        if start is None:
            continue
        next_start = section_starts[i + 1]["start_paragraph_index"] if i + 1 < len(section_starts) else None
        end = (next_start - 1) if next_start is not None else (paragraphs[-1].get("paragraph_index") if paragraphs else start)
        section_paragraphs = [p for p in paragraphs if start <= p.get("paragraph_index") <= end]
        preferred_anchor_index = _choose_preferred_anchor(section_paragraphs, start)
        ranges.append({
            "section_id": item["section_id"],
            "title": item.get("title", ""),
            "start_paragraph_index": start,
            "end_paragraph_index": end,
            "next_section_start_index": next_start,
            "preferred_anchor_index": preferred_anchor_index,
        })
    return ranges


def _choose_preferred_anchor(section_paragraphs: list[dict], start: int) -> int:
    first_empty = None
    last_non_empty_idx = None
    note_anchor = None

    for idx, para in enumerate(section_paragraphs):
        pidx = para.get("paragraph_index")
        text = _paragraph_text(para)
        is_empty = not text
        if is_empty and first_empty is None:
            first_empty = pidx
        if not is_empty:
            last_non_empty_idx = pidx
            if text.startswith("注") or "如无" in text or "附于此" in text:
                next_para = section_paragraphs[idx + 1] if idx + 1 < len(section_paragraphs) else None
                if next_para and not _paragraph_text(next_para):
                    note_anchor = next_para.get("paragraph_index")
                else:
                    note_anchor = pidx

    if note_anchor is not None:
        return note_anchor
    if last_non_empty_idx is not None:
        for para in section_paragraphs:
            pidx = para.get("paragraph_index")
            if pidx > last_non_empty_idx and not _paragraph_text(para):
                return pidx
    if first_empty is not None:
        return first_empty
    if last_non_empty_idx is not None:
        return last_non_empty_idx
    return start


def _build_template_structure(template: dict, parse_run_id: str, source_path: str) -> dict:
    data = {
        "parse_run_id": parse_run_id,
        "source_path": source_path,
    }
    for key in _TEMPLATE_STRUCTURE_KEYS:
        data[key] = template.get(key, [])
    return data


def _build_chapters_content(chapters: list[dict], parse_run_id: str, source_path: str) -> dict:
    return {
        "parse_run_id": parse_run_id,
        "source_path": source_path,
        "chapters": chapters,
    }


def _build_section_ranges_payload(template_paragraphs: list[dict], parse_run_id: str, source_path: str) -> dict:
    return {
        "parse_run_id": parse_run_id,
        "source_path": source_path,
        "sections": _build_section_ranges(template_paragraphs),
    }


def write_sidecar_outputs(parsed: dict, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    stem_dir = output_path.parent
    sidecars = {
        "section_ranges.json": parsed.get("section_ranges", {}),
        "template_structure.json": parsed.get("template_structure", {}),
        "chapters_content.json": parsed.get("chapters_content", {}),
    }
    for name, data in sidecars.items():
        (stem_dir / name).write_text(
            json.dumps(data, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )


def parse_tender(tender_path: str | Path) -> dict:
    """解析招标文件，返回完整的结构化 JSON。"""
    tender_path = Path(tender_path)
    if not tender_path.exists():
        raise FileNotFoundError(f"招标文件不存在: {tender_path}")

    # 步骤 1a: 解析 docx → DocumentIR
    parse_agent = DocumentParseAgent()
    base = parse_agent.run(AgentContext({"tender_path": str(tender_path)}))

    # 步骤 1b: 提取模板段落/锚点/有序节点
    template = TemplateAgent().run(AgentContext(base))

    # 步骤 1c: 补全稀疏模板的虚拟 block
    composition_result = CompositionRequirementsAgent().run(AgentContext({
        "document_ir": base["document_ir"],
        "template_blocks": template.get("template_blocks", []),
    }))
    if composition_result.get("activated"):
        template["template_blocks"] = (
            template.get("template_blocks", []) + composition_result["virtual_blocks"]
        )

    # 组装输出
    document_ir: DocumentIR = base["document_ir"]
    chapters = _serialize_chapters(document_ir)

    # 生成 parse_run_id：文件内容 hash + 时间戳，用于下游文件血缘校验
    file_hash = hashlib.md5(tender_path.read_bytes()).hexdigest()[:12]
    parse_run_id = f"{file_hash}_{datetime.now().strftime('%Y%m%d%H%M%S')}"

    template_structure = _build_template_structure(template, parse_run_id, str(tender_path))
    section_ranges = _build_section_ranges_payload(
        template_structure.get("template_paragraphs", []),
        parse_run_id,
        str(tender_path),
    )
    chapters_content = _build_chapters_content(chapters, parse_run_id, str(tender_path))

    return {
        "parse_run_id": parse_run_id,
        "source_path": str(tender_path),
        "metadata": base["metadata"],
        "chapters": chapters,
        # TemplateAgent 输出（已经是 plain dict）
        "template_outline": template_structure.get("template_outline", []),
        "template_blocks": template_structure.get("template_blocks", []),
        "anchor_candidates": template_structure.get("anchor_candidates", []),
        "template_paragraphs": template_structure.get("template_paragraphs", []),
        "template_tables": template_structure.get("template_tables", []),
        "table_anchor_candidates": template_structure.get("table_anchor_candidates", []),
        "ordered_template_nodes": template_structure.get("ordered_template_nodes", []),
        "splitting_method": template.get("splitting_method", "regex"),
        # 旁路拆分产物（兼容期保留在主 parsed 中，便于统一落盘）
        "section_ranges": section_ranges,
        "template_structure": template_structure,
        "chapters_content": chapters_content,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="解析招标文件")
    parser.add_argument("tender_path", help="招标文件 .docx 路径")
    parser.add_argument("--output", "-o", default=None, help="输出 JSON 路径（默认自动创建 output/<招标文件名>/tender_parsed.json）")
    parser.add_argument("--output-dir", default="output", help="输出根目录（默认 output/）")
    args = parser.parse_args()

    tender_path = Path(args.tender_path)
    if not tender_path.exists():
        print(f"[错误] 招标文件不存在: {tender_path}")
        raise SystemExit(1)

    # 自动推导输出路径：output/<招标文件名（不含扩展名）>/tender_parsed.json
    if args.output:
        out_path = Path(args.output)
        # 校验：不允许直接写入 output 根目录
        output_root = Path(args.output_dir).resolve()
        if out_path.resolve().parent == output_root:
            print(f"[错误] 禁止将文件直接写入 output 根目录。")
            print(f"  当前路径: {out_path}")
            print(f"  正确做法: output/<项目子目录>/tender_parsed.json")
            print(f"  提示: 不传 --output 参数即可自动创建正确路径")
            raise SystemExit(1)
    else:
        project_name = tender_path.stem
        out_path = Path(args.output_dir) / project_name / "tender_parsed.json"

    result = parse_tender(args.tender_path)

    output_text = json.dumps(result, ensure_ascii=False, indent=2, default=str)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(output_text, encoding="utf-8")
    write_sidecar_outputs(result, out_path)
    print(f"输出已保存: {out_path}")
    print(f"  项目目录: {out_path.parent}")
    print(f"  章节数: {len(result['chapters'])}")
    print(f"  模板段落数: {len(result['template_paragraphs'])}")
    print(f"  锚点候选项数: {len(result['anchor_candidates'])}")
    print(f"  有序节点数: {len(result['ordered_template_nodes'])}")
    print(f"  Sidecar: {out_path.parent / 'section_ranges.json'}")
    print(f"  Sidecar: {out_path.parent / 'template_structure.json'}")
    print(f"  Sidecar: {out_path.parent / 'chapters_content.json'}")


if __name__ == "__main__":
    main()
