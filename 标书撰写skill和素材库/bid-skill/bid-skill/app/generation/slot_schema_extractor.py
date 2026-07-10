from __future__ import annotations

from typing import Any


class SlotSchemaExtractor:
    def extract(self, *, doc_type: str, paragraphs: list[dict[str, Any]], tables: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        slots: list[dict[str, Any]] = []
        readonly_paragraph_indexes: list[int] = []

        if doc_type == "letter_of_bid":
            for paragraph in paragraphs:
                raw_text = (paragraph.get("raw_text") or "").strip()
                paragraph_index = paragraph.get("paragraph_index")
                if "（投标人全称）" in raw_text and "（授权代理人姓名" in raw_text and "（招标项目名称、招标编号）" in raw_text:
                    slots.append(
                        {
                            "role": "main_statement",
                            "paragraph_index": paragraph_index,
                            "slot_type": "composite",
                            "subfields": [
                                {"name": "company_name", "required": True, "placeholder": "（投标人全称）"},
                                {"name": "authorized_representative_name", "required": True, "placeholder": "（授权代理人姓名）"},
                                {"name": "authorized_representative_title", "required": True, "placeholder": "（职位）"},
                                {"name": "project_name", "required": True, "placeholder": "（招标项目名称、招标编号）"},
                                {"name": "bid_no", "required": True, "placeholder": "（招标项目名称、招标编号）"},
                            ],
                        }
                    )
                elif raw_text.startswith("地址："):
                    slots.append(self._label_slot("address", paragraph_index))
                elif raw_text.startswith("邮编："):
                    slots.append(self._label_slot("postal_code", paragraph_index))
                elif raw_text.startswith("联系人："):
                    slots.append(self._label_slot("contact_name", paragraph_index))
                elif raw_text.startswith("手机："):
                    slots.append(self._label_slot("phone", paragraph_index))
                elif raw_text.startswith("邮箱："):
                    slots.append(self._label_slot("email", paragraph_index))
                elif raw_text.startswith("投标人电子印章："):
                    slots.append(self._label_slot("company_name", paragraph_index, role="company_seal"))
                elif raw_text.startswith("法定代表人（签字"):
                    slots.append(self._label_slot("legal_representative", paragraph_index, role="legal_representative_signoff"))
                elif raw_text.startswith("日期："):
                    slots.append(self._label_slot("service_date", paragraph_index))

        elif doc_type == "authorization_letter":
            identity_slot_index = 0
            for paragraph in paragraphs:
                raw_text = (paragraph.get("raw_text") or "").strip()
                paragraph_index = paragraph.get("paragraph_index")
                if raw_text.startswith("本授权书声明：") and "（公司名称）" in raw_text:
                    slots.append(
                        {
                            "role": "authorization_statement",
                            "paragraph_index": paragraph_index,
                            "slot_type": "composite",
                            "subfields": [
                                {"name": "country_or_region", "required": True, "placeholder": "（ 国家或地区的名称）"},
                                {"name": "company_name", "required": True, "placeholder": "（公司名称）"},
                                {"name": "legal_representative_name", "required": True, "placeholder": "（法 定 代 表 人 姓 名 、 职 务 ）"},
                                {"name": "legal_representative_title", "required": True, "placeholder": "（法 定 代 表 人 姓 名 、 职 务 ）"},
                                {"name": "authorized_representative_name", "required": True, "placeholder": "（授权代 理 人 的姓 名 、职 务）"},
                                {"name": "authorized_representative_title", "required": True, "placeholder": "（授权代 理 人 的姓 名 、职 务）"},
                                {"name": "authorized_representative_id", "required": True, "placeholder": "（身份证号码：            ）"},
                                {"name": "project_name", "required": True, "placeholder": "（项目名称、招标编号）"},
                                {"name": "bid_no", "required": True, "placeholder": "（项目名称、招标编号）"},
                            ],
                        }
                    )
                elif raw_text.startswith("本授权书于") and "年" in raw_text and "月" in raw_text and "日" in raw_text:
                    slots.append(self._label_slot("service_date", paragraph_index, role="effective_date_statement"))
                elif raw_text.startswith("投标人（"):
                    slots.append(self._label_slot("company_name", paragraph_index, role="company_seal"))
                elif raw_text.startswith("法定代表人（签字或电子印章"):
                    slots.append(self._label_slot("legal_representative_name", paragraph_index, role="legal_representative_signoff"))
                elif raw_text.startswith("授权代理人（签字或电子印章"):
                    slots.append(self._label_slot("authorized_representative_name", paragraph_index, role="authorized_representative_signoff"))
                elif raw_text.startswith("身份证号码："):
                    identity_slot_index += 1
                    if identity_slot_index == 1:
                        slots.append(self._label_slot("legal_representative_id", paragraph_index))
                    elif identity_slot_index == 2:
                        slots.append(self._label_slot("authorized_representative_id", paragraph_index))

        elif doc_type == "bid_summary_table":
            for paragraph in paragraphs:
                raw_text = (paragraph.get("raw_text") or "").strip()
                paragraph_index = paragraph.get("paragraph_index")
                if raw_text.startswith("招标编号："):
                    slots.append(self._label_slot("bid_no", paragraph_index))
                elif raw_text.startswith("项目名称："):
                    slots.append(self._label_slot("project_name", paragraph_index))
                elif raw_text.startswith("备注：") or raw_text == "担责任。":
                    readonly_paragraph_indexes.append(paragraph_index)

        return {
            "slots": slots,
            "readonly_paragraph_indexes": sorted(set(index for index in readonly_paragraph_indexes if index is not None)),
        }

    def _label_slot(self, field_name: str, paragraph_index: int | None, role: str | None = None) -> dict[str, Any]:
        return {
            "role": role or field_name,
            "field_name": field_name,
            "paragraph_index": paragraph_index,
            "slot_type": "label_value",
        }
