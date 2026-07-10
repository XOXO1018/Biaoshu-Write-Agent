from __future__ import annotations

from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder
from app.generation.rules.commitment_letter_rules import (
    build_commitment_body,
    extract_commitment_items,
    normalize_commitment_label_value,
)


class CommitmentLetterBuilder(BaseDocBuilder):
    """承诺书生成器

    从招标文件《技术要求与服务内容》中提取所有标注"出具承诺书"的条目，
    拼接为完整承诺书正文，写入模板中的空白段落区，并处理落款。
    """

    doc_type = "commitment_letter"
    writer_type = "paragraph_compose"
    required_fields = ["company_name", "service_date"]
    optional_fields = ["project_name", "bid_no", "addressee"]

    def build(
        self,
        *,
        block: dict[str, Any],
        mapped_fields: dict[str, str],
        field_packs: dict[str, dict[str, Any]],
        context: dict[str, Any],
    ):
        basic_info = context.get("basic_info", {})
        company_name = self.get_value(mapped_fields, "company_name")
        project_name = self.get_value(mapped_fields, "project_name", default="")
        service_date = self.get_value(basic_info, "sign_date.display_default")

        # 从招标文件 IR 提取承诺条目
        document_ir = context.get("document_ir")
        commitment_items: list[dict[str, Any]] = []
        if document_ir and hasattr(document_ir, "paragraphs"):
            commitment_items = extract_commitment_items(document_ir.paragraphs)

        # 从招标文件中提取收件人（致：xxx）
        addressee = self._extract_addressee(context)

        # 生成承诺书正文段落
        body_paragraphs: list[str] = []
        if commitment_items:
            body_paragraphs = build_commitment_body(
                commitment_items,
                company_name=company_name,
                project_name=project_name,
                addressee=addressee,
            )

        # 构造段落写入动作
        paragraphs = block.get("metadata", {}).get("paragraphs", [])
        paragraph_actions = []

        # 检查这个 block 是否有落款区（投标人电子印章）— 只有正文区 block 才写正文
        has_signoff = any(
            (p.get("raw_text") or "").strip().startswith("投标人电子印章")
            for p in paragraphs
        )
        # 检查这个 block 是否有空段落区域（正文区）
        empty_start, empty_end = self._find_empty_region(paragraphs)
        has_body_region = empty_start is not None and has_signoff

        if body_paragraphs and has_body_region:
            # 找到第一个空段落区域，将正文写入
            empty_start, empty_end = self._find_empty_region(paragraphs)
            if empty_start is not None:
                # 标题段（"承诺书"）已在模板中存在，跳过 body 中的标题
                body_content = [p for p in body_paragraphs if p != "承诺书"]
                paragraph_actions.append({
                    "anchor_id": f"p-{paragraphs[empty_start]['paragraph_index']}",
                    "field_name": "commitment_body",
                    "value": "\n".join(body_content),
                    "anchor_text": "",
                    "target_type": "paragraph",
                    "status": "ready",
                    "reason": None,
                    "metadata": {
                        "paragraph_index": paragraphs[empty_start]["paragraph_index"],
                        "block_type": "commitment_body",
                        "render_mode": "fill_empty_region",
                        "region_start": paragraphs[empty_start]["paragraph_index"],
                        "region_end": paragraphs[empty_end]["paragraph_index"],
                        "routes": [f"p-{paragraphs[empty_start]['paragraph_index']}"],
                        "field_route_count": 1,
                    },
                })

        # 落款区处理
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if raw_text.startswith("投标人电子印章："):
                paragraph_actions.append(
                    self._paragraph_action(paragraph, field_name="company_name", value=company_name)
                )
            elif raw_text.startswith("日期：") or raw_text.startswith("日期:"):
                paragraph_actions.append(
                    self._paragraph_action(paragraph, field_name="service_date", value=service_date)
                )

        covered_fields = ["company_name", "service_date", "commitment_body"]
        return self.make_result(
            render_plan={
                "paragraph_actions": paragraph_actions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={
                "block_id": block.get("block_id"),
                "title": block.get("title"),
                "commitment_items_count": len(commitment_items),
            },
        )

    def _find_empty_region(self, paragraphs: list[dict]) -> tuple[int | None, int | None]:
        """找到连续空段落的起止索引（用于填入正文）"""
        start = None
        end = None
        for i, p in enumerate(paragraphs):
            raw = (p.get("raw_text") or "").strip()
            if not raw:
                if start is None:
                    start = i
                end = i
            elif start is not None:
                # 遇到非空段落，检查是否是落款区
                if raw.startswith("投标人电子印章：") or raw.startswith("日期："):
                    break
                # 不是落款 → 重置搜索
                start = None
                end = None
        return start, end

    def _extract_addressee(self, context: dict) -> str:
        """从招标文件中提取收件人"""
        basic_info = context.get("basic_info", {})
        # 从基本信息中获取招标人名称
        purchaser = basic_info.get("purchaser") or basic_info.get("buyer") or ""
        if purchaser:
            return purchaser
        return ""

    def _paragraph_action(self, paragraph: dict, *, field_name: str, value: str) -> dict:
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": "ready" if value not in {"", None} else "missing",
            "reason": None if value not in {"", None} else "字段缺失",
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

