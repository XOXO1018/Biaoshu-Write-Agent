from __future__ import annotations

from pathlib import Path

from app.generation.base_doc_builder import BaseDocBuilder
from app.generation.rules.attachment_placeholder_rules import (
    existing_attachment_image,
    get_attachment_labels,
    get_image_width,
    resolve_attachment_keys,
)


class AttachmentPlaceholderBuilder(BaseDocBuilder):
    doc_type = "attachment_placeholder"
    writer_type = "attachment_compose"
    required_fields = []
    optional_fields = ["attachment_status"]
    _OPTIONAL_ATTACHMENT_HINTS = (
        "如无",
        "可不提供",
        "公司名称变更",
        "工商变更登记",
    )

    def build(self, *, block: dict, mapped_fields: dict[str, str], field_packs: dict[str, dict[str, str]], context: dict):
        paragraph_actions = []
        image_insertions = []
        title = block.get("title", "附件")
        attachments = (context.get("enterprise_profile") or {}).get("attachments", {})

        attachment_keys = resolve_attachment_keys(title)
        attachment_labels = get_attachment_labels()
        missing_keys: list[str] = []
        if attachment_keys:
            insertion_paragraphs = [paragraph for paragraph in block.get("metadata", {}).get("paragraphs", []) if (paragraph.get("raw_text") or "").strip() == ""]
            slot_index = 0
            for attachment_key in attachment_keys:
                raw_value = attachments.get(attachment_key)
                # Support list-type attachments (multiple images for one key)
                if isinstance(raw_value, list):
                    found_any = False
                    img_seq = 0
                    for page_path in raw_value:
                        if not existing_attachment_image(page_path):
                            continue
                        found_any = True
                        if slot_index < len(insertion_paragraphs):
                            paragraph = insertion_paragraphs[slot_index]
                            slot_index += 1
                            insert_after = False
                        elif insertion_paragraphs:
                            paragraph = insertion_paragraphs[-1]
                            insert_after = True
                        else:
                            continue
                        meta = {
                            "paragraph_index": paragraph.get("paragraph_index"),
                            "block_type": paragraph.get("block_type"),
                            "image_width_inches": get_image_width(attachment_key),
                        }
                        if insert_after:
                            meta["insert_after_paragraph"] = True
                            meta["insertion_group"] = f"{attachment_key}_{img_seq}"
                            meta["_sort_key"] = img_seq
                        image_insertions.append(
                            {
                                "anchor_id": f"p-{paragraph['paragraph_index']}::image::{attachment_key}_{len(image_insertions)}",
                                "field_name": attachment_key,
                                "value": page_path,
                                "anchor_text": paragraph.get("raw_text"),
                                "status": "ready",
                                "reason": None,
                                "metadata": meta,
                            }
                        )
                        img_seq += 1
                    if not found_any:
                        missing_keys.append(attachment_key)
                else:
                    image_path = raw_value
                    if not existing_attachment_image(image_path):
                        missing_keys.append(attachment_key)
                        continue
                    if slot_index >= len(insertion_paragraphs):
                        continue
                    paragraph = insertion_paragraphs[slot_index]
                    slot_index += 1
                    image_insertions.append(
                        {
                            "anchor_id": f"p-{paragraph['paragraph_index']}::image::{attachment_key}",
                            "field_name": attachment_key,
                            "value": image_path,
                            "anchor_text": paragraph.get("raw_text"),
                            "status": "ready",
                            "reason": None,
                            "metadata": {
                                "paragraph_index": paragraph.get("paragraph_index"),
                                "block_type": paragraph.get("block_type"),
                                "image_width_inches": get_image_width(attachment_key),
                            },
                        }
                    )

        has_missing = bool(missing_keys)
        for paragraph in block.get("metadata", {}).get("paragraphs", []):
            raw_text = (paragraph.get("raw_text") or "").strip()
            if raw_text.startswith("注") and (not image_insertions or has_missing):
                if self._is_optional_placeholder(raw_text):
                    continue
                missing_label = "、".join(attachment_labels.get(k, k) for k in missing_keys) if missing_keys else "附件素材"
                paragraph_actions.append(
                    {
                        "anchor_id": f"p-{paragraph['paragraph_index']}",
                        "field_name": "attachment_status",
                        "value": f"{raw_text}（{missing_label}：请人工补充）",
                        "anchor_text": paragraph.get("raw_text"),
                        "target_type": "paragraph",
                        "status": "missing",
                        "reason": f"缺少：{missing_label}",
                        "metadata": {
                            "paragraph_index": paragraph.get("paragraph_index"),
                            "block_type": paragraph.get("block_type"),
                            "render_mode": "replace_full",
                            "routes": [f"p-{paragraph['paragraph_index']}"],
                            "field_route_count": 1,
                        },
                    }
                )

        covered_fields = ["attachment_status"] if paragraph_actions else []
        return self.make_result(
            render_plan={
                "paragraph_actions": paragraph_actions,
                "image_insertions": image_insertions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={"block_id": block.get("block_id"), "title": title, "placeholder_only": not bool(image_insertions)},
            required_fields=[],
            optional_fields=["attachment_status"],
        )

    def _is_optional_placeholder(self, raw_text: str) -> bool:
        return any(hint in raw_text for hint in self._OPTIONAL_ATTACHMENT_HINTS)
