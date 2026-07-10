from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.agents.base import AgentContext, BaseAgent
from app.contracts.document_ir import DocumentIR
from app.generation.keyword_registry import KEYWORD_REGISTRY


@dataclass
class _PseudoChapter:
    """当组成要求不是独立章节而是某章节内的子节时，用此对象模拟 chapter 接口。"""
    title: str
    start_paragraph: int
    end_paragraph: int


_COMPOSITION_KEYWORDS = ("投标文件的组成", "投标文件组成", "响应文件的组成", "响应文件组成", "磋商响应文件的组成")

_ITEM_PATTERN = re.compile(
    r"^(?:"
    r"[一二三四五六七八九十百零]+、|"
    r"\d+[、.\)）]|"
    r"（[一二三四五六七八九十\d]+）|"
    r"\([一二三四五六七八九十\d]+\)|"
    r"[①②③④⑤⑥⑦⑧⑨⑩]"
    r")\s*(.+)"
)

_SPARSITY_THRESHOLD = 1.5

_PROCEDURAL_KEYWORDS = (
    "修改和撤回", "不承诺", "有权", "须知", "注意事项",
    "开标", "评标", "定标", "中标", "签订合同",
    "保证金", "投标截止", "递交", "密封",
)


class CompositionRequirementsAgent(BaseAgent):
    name = "composition-requirements-agent"

    def run(self, context: AgentContext) -> dict[str, Any]:
        document_ir: DocumentIR = context.payload["document_ir"]
        template_blocks: list[dict] = context.payload.get("template_blocks", [])

        composition_chapter = self._find_composition_chapter(document_ir)
        if not composition_chapter:
            return {"virtual_blocks": [], "activated": False, "reason": "no_composition_chapter"}

        requirements = self._extract_requirements(document_ir, composition_chapter)
        if not requirements:
            return {"virtual_blocks": [], "activated": False, "reason": "no_requirements_found"}

        real_block_count = len(template_blocks)
        if real_block_count > 0 and len(requirements) <= real_block_count * _SPARSITY_THRESHOLD:
            return {
                "virtual_blocks": [],
                "activated": False,
                "reason": "not_sparse",
                "requirements_count": len(requirements),
                "template_blocks_count": real_block_count,
            }

        matched, unmatched = self._classify_requirements(requirements, template_blocks)

        virtual_blocks = []
        for idx, req in enumerate(unmatched):
            block = self._build_virtual_block(req, idx)
            if block:
                virtual_blocks.append(block)

        return {
            "virtual_blocks": virtual_blocks,
            "activated": True,
            "requirements_count": len(requirements),
            "matched_count": len(matched),
            "unmatched_count": len(unmatched),
            "requirements": requirements,
        }

    def _find_composition_chapter(self, document_ir: DocumentIR):
        for chapter in document_ir.chapters:
            for keyword in _COMPOSITION_KEYWORDS:
                if keyword in chapter.title:
                    return chapter

        for chapter in document_ir.chapters:
            start = chapter.start_paragraph
            end = chapter.end_paragraph if chapter.end_paragraph is not None else len(document_ir.paragraphs) - 1
            for para in document_ir.paragraphs:
                if para.index < start or para.index > end:
                    continue
                text = (para.raw_text or para.text or "").strip()
                for keyword in _COMPOSITION_KEYWORDS:
                    if keyword in text:
                        return _PseudoChapter(
                            title=text,
                            start_paragraph=para.index,
                            end_paragraph=end,
                        )
        return None

    def _extract_requirements(self, document_ir: DocumentIR, chapter) -> list[dict[str, Any]]:
        requirements = []
        start = chapter.start_paragraph
        end = chapter.end_paragraph if chapter.end_paragraph is not None else len(document_ir.paragraphs) - 1

        for para in document_ir.paragraphs:
            if para.index < start or para.index > end:
                continue
            text = (para.raw_text or para.text or "").strip()
            if not text:
                continue
            match = _ITEM_PATTERN.match(text)
            if match:
                item_text = match.group(1).strip()
                doc_type = self._match_doc_type(item_text)
                if not doc_type and any(kw in item_text for kw in _PROCEDURAL_KEYWORDS):
                    continue
                requirements.append({
                    "paragraph_index": para.index,
                    "raw_text": text,
                    "item_text": item_text,
                    "doc_type": doc_type,
                })
            elif len(text) < 50 and not text.startswith("第") and any(
                kw in text for kw in ("投标", "响应", "报价", "资质", "业绩", "承诺", "授权", "封面", "函")
            ):
                doc_type = self._match_doc_type(text)
                requirements.append({
                    "paragraph_index": para.index,
                    "raw_text": text,
                    "item_text": text,
                    "doc_type": doc_type,
                })
        return requirements

    def _match_doc_type(self, text: str) -> str | None:
        best, best_len = None, 0
        for doc_type, keywords, _ in KEYWORD_REGISTRY:
            for kw in keywords:
                if kw in text and len(kw) > best_len:
                    best, best_len = doc_type, len(kw)
        return best

    def _classify_requirements(
        self,
        requirements: list[dict[str, Any]],
        template_blocks: list[dict],
    ) -> tuple[list[dict], list[dict]]:
        existing_doc_sections = set()
        for block in template_blocks:
            ds = block.get("doc_section")
            if ds and ds != "generic_section":
                existing_doc_sections.add(ds)
            title = block.get("title", "")
            dt = self._match_doc_type(title)
            if dt:
                existing_doc_sections.add(dt)

        matched = []
        unmatched = []
        for req in requirements:
            doc_type = req.get("doc_type")
            if doc_type and doc_type in existing_doc_sections:
                matched.append(req)
            elif not doc_type:
                unmatched.append(req)
            else:
                unmatched.append(req)
        return matched, unmatched

    def _build_virtual_block(self, req: dict[str, Any], index: int) -> dict[str, Any] | None:
        doc_type = req.get("doc_type") or "generic_section"
        item_text = req.get("item_text", "")
        if not item_text:
            return None
        return {
            "block_id": f"virtual-{index}",
            "title": item_text,
            "block_type": "chapter",
            "doc_section": doc_type,
            "paragraph_indexes": [],
            "start_order_index": None,
            "is_virtual": True,
            "source_requirement": req,
        }
