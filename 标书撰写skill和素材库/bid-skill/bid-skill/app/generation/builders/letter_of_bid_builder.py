from __future__ import annotations

import re
from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder
from app.generation.rules.letter_of_bid_rules import build_letter_statement, normalize_letter_label_value


class LetterOfBidBuilder(BaseDocBuilder):
    doc_type = "letter_of_bid"
    writer_type = "paragraph_compose"
    required_fields = [
        "company_name",
        "authorized_representative_name",
        "authorized_representative_title",
        "project_name",
        "bid_no",
    ]
    optional_fields = ["address", "postal_code", "contact_name", "phone", "email", "legal_representative"]

    def build(self, *, block: dict[str, Any], mapped_fields: dict[str, str], field_packs: dict[str, dict[str, Any]], context: dict[str, Any]):
        enterprise_profile = context.get("enterprise_profile", {})
        basic_info = context.get("basic_info", {})
        company_name = self.get_value(mapped_fields, "company_name")
        legal_representative = self.get_value(mapped_fields, "legal_representative")
        authorized_representative_name = self.get_value(enterprise_profile, "contacts.authorized_representative", default=legal_representative)
        authorized_representative_title = self.get_value(enterprise_profile, "contacts.authorized_representative_title", default="【待人工确认】")
        legal_representative_title = self.get_value(enterprise_profile, "legal_representative_title", "basic.metadata.legal_representative_title", default="【待人工确认】")
        project_name = self.get_value(mapped_fields, "project_name")
        bid_no = self.get_value(mapped_fields, "bid_no")
        address = self.get_value(enterprise_profile, "address")
        postal_code = self.get_value(enterprise_profile, "postal_code", default="【待人工确认】")
        phone = self.get_value(enterprise_profile, "contacts.phone", "phone")
        email = self.get_value(enterprise_profile, "contacts.email", "email")

        paragraph_actions = []
        for paragraph in block.get("metadata", {}).get("paragraphs", []):
            raw_text = (paragraph.get("raw_text") or "").strip()
            if "（投标人全称）" in raw_text and ("（授权代理人姓名" in raw_text or "（授权代理人姓名）" in raw_text) and ("（招标项目名称、招标编号）" in raw_text or "（项目名称、招标编号）" in raw_text):
                paragraph_actions.append(
                    self._full_replace_action(
                        paragraph,
                        field_name="letter_of_bid_statement",
                        value=build_letter_statement(
                            raw_text,
                            company_name=company_name,
                            authorized_representative_name=authorized_representative_name,
                            authorized_representative_title=authorized_representative_title,
                            project_name=project_name,
                            bid_no=bid_no,
                        ),
                        blocked=authorized_representative_title == "【待人工确认】",
                    )
                )
            elif "(项目名称)" in raw_text and "(项目编号)" in raw_text:
                paragraph_actions.append(self._placeholder_replace_action(paragraph, field_name="letter_bid_main", replacements=[
                    ("(项目名称)", project_name),
                    ("（项目名称）", project_name),
                    ("(项目编号)", bid_no),
                    ("（项目编号）", bid_no),
                    ("(法定代表人姓名、职务)", f"{legal_representative}、{legal_representative_title}"),
                    ("（法定代表人姓名、职务）", f"{legal_representative}、{legal_representative_title}"),
                ]))
            elif raw_text.startswith("地址") and "________________" in raw_text and "邮编" in raw_text:
                paragraph_actions.append(self._placeholder_replace_action(paragraph, field_name="address_postal", replacements=[
                    ("地址_________________________", f"地址：{address}"),
                    ("邮编____________________________", f"邮编：{postal_code}"),
                ]))
            elif raw_text.startswith("电话") and "________________" in raw_text and ("电子函件" in raw_text or "电子" in raw_text):
                paragraph_actions.append(self._placeholder_replace_action(paragraph, field_name="phone_email", replacements=[
                    ("电话_________________________", f"电话：{phone}"),
                    ("电子函件________________________", f"电子函件：{email}"),
                ]))
            elif raw_text.startswith("应答人名称：") and "____" in raw_text:
                paragraph_actions.append(self._placeholder_replace_action(paragraph, field_name="company_name_sig", replacements=[
                    ("应答人名称：___________________", f"应答人名称：{company_name}"),
                ]))
            elif raw_text.startswith("日期") and "____" in raw_text:
                paragraph_actions.append(self._placeholder_replace_action(paragraph, field_name="date_sig", replacements=[
                    ("日期_________________________", f"日期：{self.get_value(basic_info, 'sign_date.display_default')}"),
                ]))
            elif raw_text.startswith("姓名") and "____" in raw_text:
                paragraph_actions.append(self._placeholder_replace_action(paragraph, field_name="name_sig", replacements=[
                    ("姓名_________________________", f"姓名：{legal_representative}"),
                ]))
            elif raw_text.startswith("地址："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="address", value=address))
            elif raw_text.startswith("邮编："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="postal_code", value=postal_code, status="missing" if postal_code == "【待人工确认】" else "ready", reason="企业资料缺少邮编" if postal_code == "【待人工确认】" else None))
            elif raw_text.startswith("联系人："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="contact_name", value=authorized_representative_name))
            elif raw_text.startswith("手机："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="phone", value=phone))
            elif raw_text.startswith("邮箱："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="email", value=email))
            elif raw_text.startswith("投标人电子印章："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="company_name", value=company_name))
            elif raw_text.startswith("法定代表人（签字或电子 印章）") or raw_text.startswith("法定代表人（签字或电子印章）"):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="legal_representative", value=legal_representative))
            elif raw_text.startswith("日期："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="service_date", value=self.get_value(basic_info, "sign_date.display_default")))

        covered_fields = [
            "company_name",
            "authorized_representative_name",
            "authorized_representative_title",
            "project_name",
            "bid_no",
            "address",
            "contact_name",
            "phone",
            "email",
            "legal_representative",
            "service_date",
            "postal_code",
        ]
        return self.make_result(
            render_plan={
                "paragraph_actions": paragraph_actions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={
                "block_id": block.get("block_id"),
                "title": block.get("title"),
            },
        )

    def _full_replace_action(self, paragraph: dict[str, Any], *, field_name: str, value: str, blocked: bool = False) -> dict[str, Any]:
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": "blocked" if blocked else ("ready" if value not in {"", None} else "missing"),
            "reason": "投标函复合占位仍有待确认字段" if blocked else (None if value not in {"", None} else "字段缺失"),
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
        normalized_value = normalize_letter_label_value(field_name, value)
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
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": "blocked" if blocked else "ready",
            "reason": "投标函复合占位仍有待确认字段" if blocked else None,
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

