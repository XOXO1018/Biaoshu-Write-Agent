from __future__ import annotations

from pathlib import Path

from app.generation.base_doc_builder import BaseDocBuilder


class QualificationCertificateBuilder(BaseDocBuilder):
    doc_type = "qualification_certificate"
    writer_type = "paragraph_compose"
    required_fields = []
    optional_fields = ["qualification_images"]

    def build(self, *, block: dict, mapped_fields: dict[str, str], field_packs: dict[str, dict[str, str]], context: dict):
        enterprise_profile = context.get("enterprise_profile", {})
        attachments = enterprise_profile.get("attachments", {})
        paragraph_actions = []
        image_insertions = []

        paragraphs = block.get("metadata", {}).get("paragraphs", [])

        # 目录区 block 只有标题，不插入图片
        if len(paragraphs) <= 1:
            return self.make_result(
                render_plan={"paragraph_actions": [], "image_insertions": [], "covered_fields": []},
                covered_fields=[],
                metadata={"block_id": block.get("block_id"), "title": block.get("title"), "image_count": 0, "skipped": "toc_only"},
            )
        qualification_images = self._collect_qualification_images(attachments)

        # Find insertion point: after the "注" paragraph or last content paragraph
        insertion_paragraph = None
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if raw_text.startswith("注") or raw_text == "资质证书":
                insertion_paragraph = paragraph

        if not insertion_paragraph and paragraphs:
            insertion_paragraph = paragraphs[-1]

        if insertion_paragraph and qualification_images:
            # 反转顺序：MinimalDocxEditor 用 addnext 倒序插入，反转后最终文档中为正序
            for img_index, (label, img_path) in enumerate(reversed(qualification_images)):
                image_insertions.append(
                    self._image_insertion(insertion_paragraph, f"qualification_image_{img_index}", img_path, insert_after=True, image_width_inches=5.0, sort_key=img_index)
                )

        covered_fields = ["qualification_images"] if image_insertions else []
        return self.make_result(
            render_plan={
                "paragraph_actions": paragraph_actions,
                "image_insertions": image_insertions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={"block_id": block.get("block_id"), "title": block.get("title"), "image_count": len(image_insertions)},
        )

    def _collect_qualification_images(self, attachments: dict) -> list[tuple[str, str]]:
        pages = attachments.get("qualification_certificate_pages", [])
        return [(f"资质证书_{i}", p) for i, p in enumerate(pages) if p and Path(p).exists()]
