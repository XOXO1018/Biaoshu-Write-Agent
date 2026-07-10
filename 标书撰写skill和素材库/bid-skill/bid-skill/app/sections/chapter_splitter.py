from __future__ import annotations

from dataclasses import dataclass

from app.contracts.document_ir import ChapterNode, DocumentIR


@dataclass(slots=True)
class ChapterSplitResult:
    chapters: list[ChapterNode]


class ChapterSplitter:
    def split(self, document_ir: DocumentIR) -> ChapterSplitResult:
        return ChapterSplitResult(chapters=document_ir.chapters)

    def find_by_keyword(self, document_ir: DocumentIR, keyword: str) -> list[ChapterNode]:
        return [chapter for chapter in document_ir.chapters if keyword in chapter.title]
