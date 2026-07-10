from __future__ import annotations

from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder
from app.generation.rules.integrity_commitment_rules import (
    build_integrity_project_bid_text,
    normalize_integrity_label_value,
    normalize_integrity_text,
    should_normalize_integrity_body,
)


class IntegrityCommitmentBuilder(BaseDocBuilder):
    """廉洁承诺书生成器

    处理廉洁承诺书字段：
    - 投标人名称
    - 法定代表人
    - 日期
    - 承诺事项（保留模板原文）
    """
    doc_type = "integrity_commitment"
    writer_type = "paragraph_compose"
    required_fields = [
        "company_name",
        "legal_representative_name",
    ]
    optional_fields = ["service_date", "project_name", "bid_no"]

    def build(self, *, block: dict[str, Any], mapped_fields: dict[str, str], field_packs: dict[str, dict[str, Any]], context: dict[str, Any]):
        enterprise_profile = context.get("enterprise_profile", {})
        basic_info = context.get("basic_info", {})

        company_name = self.get_value(mapped_fields, "company_name")
        legal_representative_name = self.get_value(mapped_fields, "legal_representative")
        project_name = self.get_value(mapped_fields, "project_name")
        bid_no = self.get_value(mapped_fields, "bid_no")
        service_date = self.get_value(basic_info, "sign_date.display_default")
        package_text = self.get_value(basic_info, "package_text")

        paragraph_actions = []
        for paragraph in block.get("metadata", {}).get("paragraphs", []):
            raw_text = (paragraph.get("raw_text") or "").strip()

            if ("项目名称" in raw_text and "招标编号" in raw_text) or ("（项目名称）" in raw_text and "（招标编号）" in raw_text):
                paragraph_actions.append(
                    self._full_replace_action(
                        paragraph,
                        field_name="project_name",
                        value=build_integrity_project_bid_text(
                            raw_text,
                            project_name=project_name,
                            bid_no=bid_no,
                            package_text=package_text,
                        ),
                    )
                )
            elif "（项目名称）" in raw_text or "（招标项目名称）" in raw_text:
                paragraph_actions.append(
                    self._placeholder_replace_action(
                        paragraph,
                        field_name="project_name",
                        replacements=[
                            ("（项目名称）", project_name),
                            ("（招标项目名称）", project_name),
                        ],
                    )
                )
            elif "（项目编号）" in raw_text or "（招标编号）" in raw_text:
                paragraph_actions.append(
                    self._placeholder_replace_action(
                        paragraph,
                        field_name="bid_no",
                        replacements=[
                            ("（项目编号）", bid_no or "【待人工确认】"),
                            ("（招标编号）", bid_no or "【待人工确认】"),
                        ],
                    )
                )
            elif "（投标人全称）" in raw_text or "（单位名称）" in raw_text or "（公司名称）" in raw_text:
                paragraph_actions.append(
                    self._placeholder_replace_action(
                        paragraph,
                        field_name="company_name",
                        replacements=[
                            ("（投标人全称）", company_name),
                            ("（单位名称）", company_name),
                            ("（公司名称）", company_name),
                        ],
                    )
                )
            elif "（法定代表人）" in raw_text or "（法定代表人姓名）" in raw_text:
                paragraph_actions.append(
                    self._placeholder_replace_action(
                        paragraph,
                        field_name="legal_representative_name",
                        replacements=[
                            ("（法定代表人）", legal_representative_name),
                            ("（法定代表人姓名）", legal_representative_name),
                        ],
                    )
                )
            elif raw_text.startswith("投标人（盖章）：") or raw_text.startswith("投标人（公章）：") or raw_text.startswith("单位名称：") or raw_text.startswith("投标人电子印章："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="company_name", value=company_name))
            elif raw_text.startswith("法定代表人（签字）：") or raw_text.startswith("法定代表人（签字或盖章）：") or raw_text.startswith("法定代表人（签名）："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="legal_representative_name", value=legal_representative_name))
            elif raw_text.startswith("日期：") or raw_text.startswith("日期:"):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="service_date", value=service_date))
            elif "年" in raw_text and "月" in raw_text and "日" in raw_text and ("（" in raw_text or "____" in raw_text):
                paragraph_actions.append(
                    self._date_placeholder_action(
                        paragraph,
                        field_name="service_date",
                        date_value=service_date,
                    )
                )
            elif should_normalize_integrity_body(raw_text):
                normalized_text = normalize_integrity_text(raw_text)
                if normalized_text != raw_text:
                    paragraph_actions.append(self._normalize_only_action(paragraph, normalized_text))

        covered_fields = ["company_name", "legal_representative_name", "service_date", "project_name", "bid_no"]
        return self.make_result(
            render_plan={
                "paragraph_actions": paragraph_actions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={"block_id": block.get("block_id"), "title": block.get("title")},
        )

    def _full_replace_action(self, paragraph: dict[str, Any], *, field_name: str, value: str) -> dict[str, Any]:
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
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

    def _label_value_action(self, paragraph: dict[str, Any], *, field_name: str, value: str, status: str = "ready", reason: str | None = None) -> dict[str, Any]:
        actual_status = status if value not in {"", None} else "missing"
        normalized_value = value
        if field_name == "service_date" and value not in {"", None}:
            normalized_value = normalize_integrity_label_value(field_name, value)
        elif value not in {"", None}:
            normalized_value = normalize_integrity_label_value(field_name, value)
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": normalized_value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": actual_status,
            "reason": reason,
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_after_colon",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

    def _placeholder_replace_action(self, paragraph: dict[str, Any], *, field_name: str, replacements: list[tuple[str, str]], blocked: bool = False) -> dict[str, Any]:
        value = paragraph.get("raw_text") or ""
        for old, new in replacements:
            value = value.replace(old, new)
        value = normalize_integrity_text(value)
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": "blocked" if blocked else "ready",
            "reason": "廉洁承诺书复合占位仍有待确认字段" if blocked else None,
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

    def _date_placeholder_action(self, paragraph: dict[str, Any], *, field_name: str, date_value: str) -> dict[str, Any]:
        """处理日期占位符替换"""
        value = paragraph.get("raw_text") or ""
        replacements = []

        if date_value:
            # 尝试解析日期并替换
            if "年" in date_value and "月" in date_value and "日" in date_value:
                year_part = date_value.split("年")[0] + "年"
                month_part = date_value.split("年")[1].split("月")[0] + "月"
                day_part = date_value.split("月")[1].split("日")[0] + "日"

                replacements.append(("（____年）", year_part))
                replacements.append(("（____月）", month_part))
                replacements.append(("（____日）", day_part))
                replacements.append(("____年", year_part))
                replacements.append(("____月", month_part))
                replacements.append(("____日", day_part))
            elif "/" in date_value:
                # 处理 2024/01/15 格式
                parts = date_value.split("/")
                if len(parts) == 3:
                    replacements.append(("（____年）", f"{parts[0]}年"))
                    replacements.append(("（____月）", f"{parts[1]}月"))
                    replacements.append(("（____日）", f"{parts[2]}日"))
                    replacements.append(("____年", f"{parts[0]}年"))
                    replacements.append(("____月", f"{parts[1]}月"))
                    replacements.append(("____日", f"{parts[2]}日"))

        for old, new in replacements:
            value = value.replace(old, new)

        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": "ready" if date_value else "missing",
            "reason": None if date_value else "日期字段缺失",
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

    def _normalize_only_action(self, paragraph: dict[str, Any], value: str) -> dict[str, Any]:
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": "integrity_text_normalized",
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": "ready",
            "reason": None,
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }


