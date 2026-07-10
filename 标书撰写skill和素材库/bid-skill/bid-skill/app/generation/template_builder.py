from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from app.generation.doc_type_classifier import DocTypeClassifier
from app.generation.slot_schema_extractor import SlotSchemaExtractor
from app.generation.table_semantics_extractor import TableSemanticsExtractor


import re


@dataclass(slots=True)
class TemplateBlock:
    block_id: str                      # 唯一标识，格式 "block_{序号}"
    title: str                         # 章节标题文本
    block_type: str                    # 粗粒度分类（chapter/cover/bid_letter/authorization 等）
    fillable_fields: list[str] = field(default_factory=list)  # 可填充的锚点 ID 列表
    metadata: dict[str, Any] = field(default_factory=dict)    # 段落/表格/锚点等详细信息


class TemplateBuilder:
    # 授权书附件标题集合：这些段落会被合并到 authorization_letter block 中
    # 而不是作为独立的 attachment_placeholder 处理
    _AUTHORIZATION_ATTACHMENT_TITLES = {
        "法定代表人身份证复印件（正反面）",
        "授权代理人身份证复印件（正反面）",
        "授权代理人社保缴纳证明：",
    }

    def __init__(self) -> None:
        self.doc_type_classifier = DocTypeClassifier()
        self.slot_schema_extractor = SlotSchemaExtractor()
        self.table_semantics_extractor = TableSemanticsExtractor()

    _SECTION_TITLE_PATTERN = re.compile(r"^(十[二三四五六七八九]|[二三四五六七八九十百]+十[一二三四五六七八九]?|[一二三四五六七八九十百零]+|\d+)[、.]|^（[一二三四五六七八九十\d]+）|^\([一二三四五六七八九十\d]+\)")
    _NUMERIC_DOT_PREFIX = re.compile(r"^\d+\.")
    _BODY_PUNCTUATION = re.compile(r"[，。；：！？]")

    def build(
        self,
        template_outline: list[str],
        anchor_candidates: list[dict[str, Any]] | None = None,
        template_paragraphs: list[dict[str, Any]] | None = None,
        template_tables: list[dict[str, Any]] | None = None,
        template_blocks: list[dict[str, Any]] | None = None,
    ) -> list[TemplateBlock]:
        anchor_candidates = anchor_candidates or []
        template_paragraphs = template_paragraphs or []
        template_tables = template_tables or []
        paragraph_anchors = [anchor for anchor in anchor_candidates if anchor.get("anchor_type") != "table_cell"]
        underline_anchors = [anchor for anchor in anchor_candidates if anchor.get("anchor_type") == "underline" or "_" in anchor.get("text", "")]

        grouped_blocks = self._build_grouped_blocks(template_outline, anchor_candidates, template_paragraphs, template_tables)
        grouped_blocks = self._merge_authorization_attachments(grouped_blocks)

        if template_blocks:
            existing_ids = {b.block_id for b in grouped_blocks}
            for vb in template_blocks:
                if vb.get("is_virtual") and vb.get("block_id") not in existing_ids:
                    grouped_blocks.append(self._build_virtual_template_block(vb))

        if not grouped_blocks:
            fallback = TemplateBlock(
                block_id="block_1",
                title=template_outline[0] if template_outline else "投标文件格式",
                block_type="chapter",
                fillable_fields=[anchor["anchor_id"] for anchor in anchor_candidates],
                metadata={
                    "anchor_candidates": anchor_candidates,
                    "paragraph_anchors": paragraph_anchors,
                    "underline_anchors": underline_anchors,
                    "template_paragraphs": template_paragraphs,
                    "template_tables": template_tables,
                    "doc_type": "fallback_anchor_fill",
                    "doc_type_meta": self.doc_type_classifier.classify({"title": template_outline[0] if template_outline else ""}),
                },
            )
            return [fallback]

        root_metadata = {
            "anchor_candidates": anchor_candidates,
            "paragraph_anchors": paragraph_anchors,
            "underline_anchors": underline_anchors,
            "template_paragraphs": template_paragraphs,
            "template_tables": template_tables,
            "block_count": len(grouped_blocks),
            "doc_types": [block.metadata.get("doc_type") for block in grouped_blocks],
        }
        grouped_blocks[0].metadata.setdefault("template_model", root_metadata)
        return grouped_blocks

    def build_serializable_model(
        self,
        template_outline: list[str],
        anchor_candidates: list[dict[str, Any]] | None = None,
        template_paragraphs: list[dict[str, Any]] | None = None,
        template_tables: list[dict[str, Any]] | None = None,
        template_blocks: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        blocks = self.build(template_outline, anchor_candidates, template_paragraphs, template_tables, template_blocks)
        return {
            "blocks": [asdict(block) for block in blocks],
            "block_count": len(blocks),
        }

    def _build_grouped_blocks(
        self,
        template_outline: list[str],
        anchor_candidates: list[dict[str, Any]],
        template_paragraphs: list[dict[str, Any]],
        template_tables: list[dict[str, Any]],
    ) -> list[TemplateBlock]:
        grouped: dict[str, dict[str, Any]] = {}
        ordered_ids: list[str] = []

        current_override_block_id: str | None = None
        current_override_parent: str | None = None

        for paragraph in template_paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            original_block_id = paragraph.get("block_id") or (f"outline::{template_outline[0]}" if template_outline else "block::fallback")

            # Detect section title patterns like "十三、资质证书" and split into new block
            if raw_text and self._SECTION_TITLE_PATTERN.match(raw_text) and len(raw_text) < 40:
                # "1.xxx" with body punctuation is a list item, not a section title
                if self._NUMERIC_DOT_PREFIX.match(raw_text) and self._BODY_PUNCTUATION.search(raw_text):
                    pass
                else:
                    p_index = paragraph.get("paragraph_index", 0)
                    current_override_block_id = f"section-{p_index}"
                    current_override_parent = original_block_id
            elif original_block_id != current_override_parent:
                # Different parent block, reset override
                current_override_block_id = None
                current_override_parent = None

            effective_block_id = current_override_block_id or original_block_id

            block = grouped.setdefault(
                effective_block_id,
                {
                    "block_id": effective_block_id,
                    "title": paragraph.get("raw_text") or paragraph.get("text") or effective_block_id,
                    "block_type": "chapter",
                    "doc_section": paragraph.get("doc_section"),
                    "paragraphs": [],
                    "tables": [],
                    "anchors": [],
                },
            )
            if effective_block_id not in ordered_ids:
                ordered_ids.append(effective_block_id)
            block["paragraphs"].append(paragraph)
            block["doc_section"] = block.get("doc_section") or paragraph.get("doc_section")
            if paragraph.get("raw_text") and block["title"] == effective_block_id:
                block["title"] = paragraph["raw_text"]

        for anchor in anchor_candidates:
            block_id = anchor.get("block_id")
            if not block_id:
                continue
            block = grouped.setdefault(
                block_id,
                {
                    "block_id": block_id,
                    "title": block_id,
                    "block_type": anchor.get("block_type") or "chapter",
                    "doc_section": anchor.get("doc_section"),
                    "paragraphs": [],
                    "tables": [],
                    "anchors": [],
                },
            )
            if block_id not in ordered_ids:
                ordered_ids.append(block_id)
            block["anchors"].append(anchor)
            block["block_type"] = anchor.get("block_type") or block["block_type"]
            block["doc_section"] = block.get("doc_section") or anchor.get("doc_section")

        for table in template_tables:
            block_id = table.get("block_id") or self._match_table_block_id(table, ordered_ids)
            if not block_id:
                block_id = f"table::{table.get('table_index')}"
                ordered_ids.append(block_id)
            block = grouped.setdefault(
                block_id,
                {
                    "block_id": block_id,
                    "title": block_id,
                    "block_type": table.get("block_type") or "chapter",
                    "doc_section": table.get("doc_section"),
                    "paragraphs": [],
                    "tables": [],
                    "anchors": [],
                },
            )
            block["tables"].append(table)
            block["block_type"] = table.get("block_type") or block["block_type"]
            block["doc_section"] = block.get("doc_section") or table.get("doc_section")

        result: list[TemplateBlock] = []
        for index, block_id in enumerate(ordered_ids, start=1):
            raw_block = grouped[block_id]
            doc_type_meta = self.doc_type_classifier.classify(
                {
                    "title": raw_block.get("title"),
                    "block_type": raw_block.get("block_type"),
                    "metadata": {
                        "paragraphs": raw_block.get("paragraphs", []),
                        "tables": raw_block.get("tables", []),
                        "anchors": raw_block.get("anchors", []),
                    },
                }
            )
            if raw_block.get("doc_section") and doc_type_meta.get("matched_by") in {"fallback", "block_type"}:
                doc_type_meta = {
                    **doc_type_meta,
                    "doc_type": raw_block.get("doc_section"),
                    "matched_by": "doc_section",
                    "confidence": 0.99,
                }
            doc_type = doc_type_meta["doc_type"]
            slot_schema = self.slot_schema_extractor.extract(
                doc_type=doc_type,
                paragraphs=raw_block.get("paragraphs", []),
                tables=raw_block.get("tables", []),
            )
            table_semantics = self.table_semantics_extractor.extract(
                doc_type=doc_type,
                tables=raw_block.get("tables", []),
                paragraphs=raw_block.get("paragraphs", []),
            )
            result.append(
                TemplateBlock(
                    block_id=raw_block.get("block_id") or f"block_{index}",
                    title=raw_block.get("title") or f"block_{index}",
                    block_type=raw_block.get("block_type") or "chapter",
                    fillable_fields=[anchor.get("anchor_id") for anchor in raw_block.get("anchors", []) if anchor.get("anchor_id")],
                    metadata={
                        "paragraphs": raw_block.get("paragraphs", []),
                        "tables": raw_block.get("tables", []),
                        "anchors": raw_block.get("anchors", []),
                        "doc_section": raw_block.get("doc_section"),
                        "doc_type": doc_type,
                        "doc_type_meta": doc_type_meta,
                        "slot_schema": slot_schema,
                        "table_semantics": table_semantics,
                    },
                )
            )
        return result

    def _build_virtual_template_block(self, vb: dict[str, Any]) -> TemplateBlock:
        doc_type = vb.get("doc_section") or "generic_section"
        slot_schema = self.slot_schema_extractor.extract(
            doc_type=doc_type, paragraphs=[], tables=[],
        )
        return TemplateBlock(
            block_id=vb["block_id"],
            title=vb.get("title", vb["block_id"]),
            block_type=vb.get("block_type", "chapter"),
            fillable_fields=[],
            metadata={
                "paragraphs": [],
                "tables": [],
                "anchors": [],
                "doc_section": vb.get("doc_section"),
                "doc_type": doc_type,
                "doc_type_meta": {"doc_type": doc_type, "matched_by": "virtual", "confidence": 1.0},
                "slot_schema": slot_schema,
                "table_semantics": None,
                "is_virtual": True,
                "source_requirement": vb.get("source_requirement"),
            },
        )

    def _merge_authorization_attachments(self, blocks: list[TemplateBlock]) -> list[TemplateBlock]:
        merged: list[TemplateBlock] = []
        current_authorization_index: int | None = None
        for block in blocks:
            if block.metadata.get("doc_type") == "authorization_letter" and block.title == "法定代表人授权书":
                merged.append(block)
                current_authorization_index = len(merged) - 1
                continue
            if (
                current_authorization_index is not None
                and block.metadata.get("doc_type") == "authorization_letter"
                and block.title in self._AUTHORIZATION_ATTACHMENT_TITLES
            ):
                self._merge_block_into(merged[current_authorization_index], block)
                continue
            merged.append(block)
        return merged

    def _merge_block_into(self, target: TemplateBlock, source: TemplateBlock) -> None:
        target.metadata.setdefault("paragraphs", []).extend(source.metadata.get("paragraphs", []))
        target.metadata.setdefault("tables", []).extend(source.metadata.get("tables", []))
        target.metadata.setdefault("anchors", []).extend(source.metadata.get("anchors", []))
        target.fillable_fields.extend(source.fillable_fields)

    def _match_table_block_id(self, table: dict[str, Any], ordered_ids: list[str]) -> str | None:
        table_block_type = table.get("block_type")
        if not table_block_type:
            return None
        for block_id in reversed(ordered_ids):
            if table_block_type in block_id:
                return block_id
        return None
