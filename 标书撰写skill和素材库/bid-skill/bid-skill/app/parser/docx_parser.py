from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from app.contracts.body_node import BodyNode
from app.contracts.document_ir import ChapterNode, DocumentIR, ParagraphNode, StyleSignature, TableCellNode, TableNode


CHAPTER_PATTERN = re.compile(r"^第[一二三四五六七八九十百\d]+[章部篇]")
_CHAPTER_NUMBER_ONLY = re.compile(r"^第[一二三四五六七八九十百\d]+[章部篇]\s*$")


class DocxParser:
    def parse(self, file_path: str | Path) -> DocumentIR:
        path = Path(file_path)
        document = Document(path)
        ir = DocumentIR(source_path=str(path), file_type="docx")

        current_chapter: str | None = None
        paragraph_counter = 0
        table_counter = 0

        body = document.element.body
        for order_index, child in enumerate(body.iterchildren()):
            if child.tag == qn("w:p"):
                para = document.paragraphs[paragraph_counter]
                text = para.text.strip()
                raw_text = para.text
                style_name = para.style.name if para.style else None
                if text and CHAPTER_PATTERN.match(text):
                    current_chapter = text
                    ir.chapters.append(
                        ChapterNode(
                            title=text,
                            start_paragraph=paragraph_counter,
                            level=1,
                        )
                    )

                ir.paragraphs.append(
                    ParagraphNode(
                        index=paragraph_counter,
                        text=text,
                        style=style_name,
                        chapter=current_chapter,
                        raw_text=raw_text,
                    )
                )
                ir.body_nodes.append(
                    BodyNode(
                        node_type="paragraph",
                        order_index=order_index,
                        paragraph_index=paragraph_counter,
                        chapter=current_chapter,
                        text=text,
                    )
                )

                font_name = None
                font_size = None
                bold = None
                underline = None
                if para.runs:
                    run = para.runs[0]
                    font_name = run.font.name
                    font_size = run.font.size.pt if run.font.size else None
                    bold = run.bold
                    underline = run.underline
                ir.styles.append(
                    StyleSignature(
                        paragraph_index=paragraph_counter,
                        style_name=style_name,
                        font_name=font_name,
                        font_size=font_size,
                        bold=bold,
                        underline=underline,
                        alignment=str(para.alignment) if para.alignment is not None else None,
                    )
                )
                paragraph_counter += 1

            elif child.tag == qn("w:tbl"):
                table = document.tables[table_counter]
                rows: list[list[TableCellNode]] = []
                for row_index, row in enumerate(table.rows):
                    cells: list[TableCellNode] = []
                    for col_index, cell in enumerate(row.cells):
                        cells.append(TableCellNode(row_index=row_index, col_index=col_index, text=cell.text.strip()))
                    rows.append(cells)
                ir.tables.append(TableNode(index=table_counter, rows=rows, chapter=current_chapter, raw_order=order_index))
                ir.body_nodes.append(
                    BodyNode(
                        node_type="table",
                        order_index=order_index,
                        table_index=table_counter,
                        chapter=current_chapter,
                        text=None,
                    )
                )
                table_counter += 1

        self._merge_chapter_subtitles(ir)
        self._close_chapters(ir)
        self._reassign_paragraph_chapters(ir)
        ir.metadata = {
            "paragraph_count": len(ir.paragraphs),
            "table_count": len(ir.tables),
            "chapter_count": len(ir.chapters),
            "body_node_count": len(ir.body_nodes),
        }
        return ir

    def _merge_chapter_subtitles(self, ir: DocumentIR) -> None:
        """将仅含章号的标题与紧随其后的副标题段落合并。

        通用规则：如果章节标题只有"第X章"没有具体名称，
        检查后续段落（跳过空段落，最多看3段）是否为副标题。
        副标题特征：短文本（<20字）、不以"第"开头、不含句号。
        """
        for chapter in ir.chapters:
            if not _CHAPTER_NUMBER_ONLY.match(chapter.title):
                continue
            start = chapter.start_paragraph + 1
            end = min(start + 3, len(ir.paragraphs))
            for i in range(start, end):
                candidate = ir.paragraphs[i].text.strip()
                if not candidate:
                    continue
                if (len(candidate) < 20
                        and not CHAPTER_PATTERN.match(candidate)
                        and "。" not in candidate):
                    chapter.title = f"{chapter.title} {candidate}"
                break

    def _close_chapters(self, ir: DocumentIR) -> None:
        for idx, chapter in enumerate(ir.chapters):
            if idx + 1 < len(ir.chapters):
                chapter.end_paragraph = ir.chapters[idx + 1].start_paragraph - 1
            else:
                chapter.end_paragraph = len(ir.paragraphs) - 1

    def _reassign_paragraph_chapters(self, ir: DocumentIR) -> None:
        """根据最终的章节边界重新分配段落和表格的 chapter 归属。"""
        for para in ir.paragraphs:
            for chapter in reversed(ir.chapters):
                if para.index >= chapter.start_paragraph:
                    para.chapter = chapter.title
                    break
        chapter_order_ranges = []
        for chapter in ir.chapters:
            start_node = next(
                (n for n in ir.body_nodes
                 if n.node_type == "paragraph" and n.paragraph_index == chapter.start_paragraph),
                None,
            )
            if start_node:
                chapter_order_ranges.append((start_node.order_index, chapter.title))
        chapter_order_ranges.sort(key=lambda x: x[0])
        for node in ir.body_nodes:
            assigned = None
            for oi, title in reversed(chapter_order_ranges):
                if node.order_index >= oi:
                    assigned = title
                    break
            if assigned:
                node.chapter = assigned
        for table in ir.tables:
            assigned = None
            for oi, title in reversed(chapter_order_ranges):
                if table.raw_order >= oi:
                    assigned = title
                    break
            if assigned:
                table.chapter = assigned
