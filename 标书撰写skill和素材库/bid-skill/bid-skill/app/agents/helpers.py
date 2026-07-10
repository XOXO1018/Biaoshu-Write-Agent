from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Iterable

from app.contracts.document_ir import ChapterNode, DocumentIR, ParagraphNode
from app.contracts.evidence import EvidenceRef


@dataclass(frozen=True, slots=True)
class SectionWindow:
    chapter: ChapterNode | None
    paragraphs: list[ParagraphNode]


class ExtractionHelpers:
    @staticmethod
    def chapter_window(document_ir: DocumentIR, keyword: str) -> SectionWindow:
        chapter = next((item for item in document_ir.chapters if keyword in item.title), None)
        if not chapter:
            return SectionWindow(chapter=None, paragraphs=document_ir.paragraphs)
        paragraphs = [
            paragraph
            for paragraph in document_ir.paragraphs
            if chapter.start_paragraph <= paragraph.index <= (chapter.end_paragraph or paragraph.index)
        ]
        return SectionWindow(chapter=chapter, paragraphs=paragraphs)

    @staticmethod
    def chapter_window_by_chapter(document_ir: DocumentIR, chapter: ChapterNode) -> SectionWindow:
        paragraphs = [
            paragraph
            for paragraph in document_ir.paragraphs
            if chapter.start_paragraph <= paragraph.index <= (chapter.end_paragraph or paragraph.index)
        ]
        return SectionWindow(chapter=chapter, paragraphs=paragraphs)

    @staticmethod
    def find_first(paragraphs: Iterable[ParagraphNode], *keywords: str) -> ParagraphNode | None:
        for paragraph in paragraphs:
            if all(keyword in paragraph.text for keyword in keywords):
                return paragraph
        return None

    @staticmethod
    def find_many(paragraphs: Iterable[ParagraphNode], keywords: tuple[str, ...]) -> list[ParagraphNode]:
        return [paragraph for paragraph in paragraphs if any(keyword in paragraph.text for keyword in keywords)]

    @staticmethod
    def to_evidence(source_path: str, chapter: str | None, paragraph: ParagraphNode, confidence: float = 0.8) -> dict:
        return asdict(
            EvidenceRef(
                source_path=source_path,
                chapter=chapter,
                paragraph_index=paragraph.index,
                excerpt=paragraph.text,
                confidence=confidence,
            )
        )
