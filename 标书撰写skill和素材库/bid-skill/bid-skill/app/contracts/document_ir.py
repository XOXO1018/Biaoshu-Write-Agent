from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.contracts.body_node import BodyNode


@dataclass(slots=True)
class ParagraphNode:
    """文档段落节点。"""
    index: int                         # 段落在文档中的全局索引（从0开始）
    text: str                          # 清理后的文本（去除多余空白）
    style: str | None = None           # Word 样式名（如 "Heading 1"）
    level: int | None = None           # 标题层级（1-9），非标题为 None
    chapter: str | None = None         # 所属章节标题
    metadata: dict[str, Any] = field(default_factory=dict)
    raw_text: str | None = None        # 原始文本（保留空格和特殊字符）


@dataclass(slots=True)
class TableCellNode:
    """表格单元格。"""
    row_index: int
    col_index: int
    text: str


@dataclass(slots=True)
class TableNode:
    """表格节点。"""
    index: int                         # 表格在文档中的全局索引
    rows: list[list[TableCellNode]] = field(default_factory=list)
    chapter: str | None = None         # 所属章节标题
    metadata: dict[str, Any] = field(default_factory=dict)
    raw_order: int | None = None       # 在 body_nodes 中的原始顺序


@dataclass(slots=True)
class ChapterNode:
    """章节节点。"""
    title: str                         # 章节标题文本
    start_paragraph: int               # 起始段落索引
    end_paragraph: int | None = None   # 结束段落索引（None 表示到文档末尾）
    level: int = 1                     # 章节层级
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class StyleSignature:
    """段落样式签名，用于识别标题/正文/表格等。"""
    paragraph_index: int
    style_name: str | None = None
    font_name: str | None = None
    font_size: float | None = None
    bold: bool | None = None
    italic: bool | None = None
    underline: bool | None = None
    alignment: str | None = None


@dataclass(slots=True)
class DocumentIR:
    """文档中间表示（Intermediate Representation），由 DocxParser 生成。"""
    source_path: str                   # 源 docx 文件路径
    file_type: str                     # 文件类型（"docx"）
    paragraphs: list[ParagraphNode] = field(default_factory=list)  # 所有段落
    tables: list[TableNode] = field(default_factory=list)          # 所有表格
    body_nodes: list[BodyNode] = field(default_factory=list)       # 段落+表格交织的原始顺序
    chapters: list[ChapterNode] = field(default_factory=list)      # 章节列表
    styles: list[StyleSignature] = field(default_factory=list)     # 样式签名列表
    metadata: dict[str, Any] = field(default_factory=dict)

    def paragraph_texts(self) -> list[str]:
        return [item.text for item in self.paragraphs if item.text]
