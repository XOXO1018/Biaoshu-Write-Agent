from __future__ import annotations

from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class CustomerSatisfactionBuilder(BaseDocBuilder):
    """客户满意度评价 Builder

    插入客户满意度评价证明材料图片。
    数据由 Claude 在步骤 5 通过素材库检索后写入
    context["customer_satisfaction"]["evidence_images"]。
    """

    doc_type = "customer_satisfaction"
    writer_type = "paragraph_compose"
    required_fields = []
    optional_fields = []

    def build(
        self,
        *,
        block: dict[str, Any],
        mapped_fields: dict[str, str],
        field_packs: dict[str, dict[str, Any]],
        context: dict[str, Any],
    ):
        sat_data = context.get("customer_satisfaction", {})
        images = sat_data.get("evidence_images", [])
        block_id = block.get("block_id", "")
        block_title = block.get("title", "")

        paragraph_actions: list[dict[str, Any]] = []

        # 找到第一个空段落作为插入锚点
        anchor_para = None
        for paragraph in block.get("metadata", {}).get("paragraphs", []):
            raw_text = (paragraph.get("raw_text") or "").strip()
            if not raw_text:
                anchor_para = paragraph
                break

        if not anchor_para:
            paragraphs = block.get("metadata", {}).get("paragraphs", [])
            if paragraphs:
                anchor_para = paragraphs[-1]

        if anchor_para and images:
            for i, img_path in enumerate(images):
                paragraph_actions.append(
                    self._image_insertion(
                        anchor_para,
                        field_name=f"satisfaction_evidence_{i}",
                        image_path=img_path,
                        insert_after=True,
                        sort_key=i,
                    )
                )

        covered_fields = list({a["field_name"] for a in paragraph_actions})
        return self.make_result(
            render_plan={
                "table_actions": [],
                "paragraph_actions": paragraph_actions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={"block_id": block_id, "title": block_title},
        )
