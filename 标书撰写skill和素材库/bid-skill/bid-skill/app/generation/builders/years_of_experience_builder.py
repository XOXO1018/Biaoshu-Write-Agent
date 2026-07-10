from __future__ import annotations

from app.generation.base_doc_builder import BaseDocBuilder
from app.generation.rules.attachment_placeholder_rules import (
    existing_attachment_image,
    get_image_width,
)


class YearsOfExperienceBuilder(BaseDocBuilder):
    doc_type = "years_of_experience"
    writer_type = "paragraph_compose"
    required_fields = []
    optional_fields = ["years_of_experience_pages", "attachment_status"]

    def build(self, *, block: dict, mapped_fields: dict[str, str], field_packs: dict[str, dict[str, str]], context: dict):
        attachment_key = "years_of_experience_pages"
        attachments = (context.get("enterprise_profile") or {}).get("attachments", {})
        paragraphs = block.get("metadata", {}).get("paragraphs", [])
        if self._is_toc_like_block(paragraphs):
            return self.make_result(
                render_plan={
                    "paragraph_actions": [],
                    "image_insertions": [],
                    "covered_fields": [],
                },
                covered_fields=[],
                metadata={
                    "block_id": block.get("block_id"),
                    "title": block.get("title"),
                    "skipped": "toc_like",
                },
            )

        insertion_paragraphs = [p for p in paragraphs if (p.get("raw_text") or "").strip() == ""]
        image_insertions: list[dict] = []
        paragraph_actions: list[dict] = []

        raw_value = attachments.get(attachment_key)
        image_paths = raw_value if isinstance(raw_value, list) else ([raw_value] if raw_value else [])
        valid_paths = [path for path in image_paths if existing_attachment_image(path)]

        if valid_paths:
            # 优先插入到模板预留空段；若模板没有空段，则兜底锚到本章节最后一段并向后插图。
            fallback_paragraph = paragraphs[-1] if paragraphs else None
            slot_index = 0
            for idx, image_path in enumerate(valid_paths):
                if slot_index < len(insertion_paragraphs):
                    paragraph = insertion_paragraphs[slot_index]
                    slot_index += 1
                    insert_after = False
                elif insertion_paragraphs:
                    paragraph = insertion_paragraphs[-1]
                    insert_after = True
                elif fallback_paragraph:
                    paragraph = fallback_paragraph
                    insert_after = True
                else:
                    continue

                metadata = {
                    "paragraph_index": paragraph.get("paragraph_index"),
                    "block_type": paragraph.get("block_type"),
                    "image_width_inches": get_image_width(attachment_key),
                }
                if insert_after:
                    metadata["insert_after_paragraph"] = True
                    metadata["insertion_group"] = f"{attachment_key}_{idx}"
                    metadata["_sort_key"] = idx
                image_insertions.append(
                    {
                        "anchor_id": f"p-{paragraph['paragraph_index']}::image::{attachment_key}_{idx}",
                        "field_name": attachment_key,
                        "value": image_path,
                        "anchor_text": paragraph.get("raw_text"),
                        "status": "ready",
                        "reason": None,
                        "metadata": metadata,
                    }
                )
        else:
            note_paragraph = next((p for p in paragraphs if (p.get("raw_text") or "").strip().startswith("注")), None)
            if note_paragraph:
                paragraph_actions.append(
                    {
                        "anchor_id": f"p-{note_paragraph['paragraph_index']}",
                        "field_name": "attachment_status",
                        "value": f"{note_paragraph.get('raw_text')}（从业年限证明：请人工补充）",
                        "anchor_text": note_paragraph.get("raw_text"),
                        "target_type": "paragraph",
                        "status": "missing",
                        "reason": "缺少：从业年限证明",
                        "metadata": {
                            "paragraph_index": note_paragraph.get("paragraph_index"),
                            "block_type": note_paragraph.get("block_type"),
                            "render_mode": "replace_full",
                            "routes": [f"p-{note_paragraph['paragraph_index']}"],
                            "field_route_count": 1,
                        },
                    }
                )

        covered_fields = []
        if image_insertions:
            covered_fields.append(attachment_key)
        if paragraph_actions:
            covered_fields.append("attachment_status")

        return self.make_result(
            render_plan={
                "paragraph_actions": paragraph_actions,
                "image_insertions": image_insertions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={
                "block_id": block.get("block_id"),
                "title": block.get("title"),
                "placeholder_only": not bool(image_insertions),
            },
        )

    def _is_toc_like_block(self, paragraphs: list[dict]) -> bool:
        """目录型 block 过滤：无注释且无空段落时，判定为目录项块。"""
        if not paragraphs:
            return True
        has_note = any((p.get("raw_text") or "").strip().startswith("注") for p in paragraphs)
        has_empty = any((p.get("raw_text") or "").strip() == "" for p in paragraphs)
        return not has_note and not has_empty
