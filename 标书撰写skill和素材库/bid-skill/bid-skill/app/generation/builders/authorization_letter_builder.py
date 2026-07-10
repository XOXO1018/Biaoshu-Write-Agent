from __future__ import annotations

import re
from pathlib import Path

from app.generation.base_doc_builder import BaseDocBuilder
from app.generation.rules.authorization_letter_rules import (
    build_authorization_effective_statement,
    build_authorization_statement,
    existing_identity_paths,
)


class AuthorizationLetterBuilder(BaseDocBuilder):
    doc_type = "authorization_letter"
    writer_type = "paragraph_compose"
    required_fields = [
        "company_name",
        "legal_representative_name",
        "legal_representative_title",
        "authorized_representative_name",
        "authorized_representative_title",
        "project_name",
        "bid_no",
    ]
    optional_fields = [
        "authorized_representative_id",
        "legal_representative_id",
        "service_date",
        "country_or_region",
        "company_type",
        "established_date",
        "business_term",
        "legal_representative_birth",
        "legal_representative_gender",
        "legal_representative_age",
    ]

    def build(self, *, block: dict, mapped_fields: dict[str, str], field_packs: dict[str, dict[str, str]], context: dict):
        enterprise_profile = context.get("enterprise_profile", {})
        basic_info = context.get("basic_info", {})
        attachments = enterprise_profile.get("attachments", {})
        company_name = self.get_value(mapped_fields, "company_name")
        legal_representative_name = self.get_value(mapped_fields, "legal_representative")
        legal_representative_title = self.get_value(enterprise_profile, "legal_representative_title", "basic.metadata.legal_representative_title", default="【待人工确认】")
        authorized_representative_name = self.get_value(enterprise_profile, "contacts.authorized_representative", default="【待人工确认】")
        authorized_representative_title = self.get_value(enterprise_profile, "contacts.authorized_representative_title", default="【待人工确认】")
        country_or_region = self.get_value(enterprise_profile, "country_or_region", "basic.metadata.country_or_region", default="【待人工确认】")
        project_name = self.get_value(mapped_fields, "project_name")
        bid_no = self.get_value(mapped_fields, "bid_no")
        service_date = self.get_value(basic_info, "sign_date.display_default")
        legal_representative_id = self.get_value(enterprise_profile, "legal_representative_id", "basic.metadata.legal_representative_id", default="【待人工确认】")
        authorized_representative_id = self.get_value(enterprise_profile, "contacts.authorized_representative_id", default="【待人工确认】")

        company_type = self.get_value(enterprise_profile, "company_type", default="【待人工确认】")
        established_date = self.get_value(enterprise_profile, "established_date", default="【待人工确认】")
        business_term = self.get_value(enterprise_profile, "business_term", default="【待人工确认】")
        legal_representative_birth = self.get_value(enterprise_profile, "legal_representative_birth", default="【待人工确认】")
        legal_representative_gender = self._derive_gender_from_id(legal_representative_id)
        legal_representative_age = self._derive_age_from_birth(legal_representative_birth)
        authorized_rep_address = self.get_value(enterprise_profile, "contacts.address", "address", default="【待人工确认】")
        authorized_rep_postal = self.get_value(enterprise_profile, "contacts.postal_code", "postal_code", default="【待人工确认】")
        authorized_rep_phone = self.get_value(enterprise_profile, "contacts.phone", "phone", default="【待人工确认】")
        authorized_rep_fax = self.get_value(enterprise_profile, "contacts.fax", default="【待人工确认】")

        paragraphs = block.get("metadata", {}).get("paragraphs", [])
        tables = block.get("metadata", {}).get("tables", [])
        pasteboards = self._find_identity_pasteboards(tables)
        # 当 block 含粘贴框（即使 paragraph raw_text 因前缀 "（1）" 等不匹配），
        # 也根据 block.title 决定填法代或授权代理
        pasteboard_routed = self._route_pasteboards_by_title(block, pasteboards, attachments)
        # pasteboards[0] → 法代；pasteboards[1] → 授权代理人（按出现顺序）
        paragraph_actions = []
        image_insertions = list(pasteboard_routed)
        identity_slot_index = 0
        for index, paragraph in enumerate(paragraphs):
            raw_text = (paragraph.get("raw_text") or "").strip()
            if raw_text.startswith("应答人名称："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="company_name", value=company_name))
            elif raw_text.startswith("单位性质："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="company_type", value=company_type, status="blocked" if company_type == "【待人工确认】" else "ready", reason="缺少单位性质信息" if company_type == "【待人工确认】" else None))
            elif raw_text.startswith("成立时间：") and "年" in raw_text and "月" in raw_text and "日" in raw_text:
                paragraph_actions.append(self._label_value_action(paragraph, field_name="established_date", value=established_date, status="blocked" if established_date == "【待人工确认】" else "ready", reason="缺少成立时间信息" if established_date == "【待人工确认】" else None))
            elif raw_text.startswith("经营期限："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="business_term", value=business_term, status="blocked" if business_term == "【待人工确认】" else "ready", reason="缺少经营期限信息" if business_term == "【待人工确认】" else None))
            elif raw_text.startswith("姓名：") and "性别：" in raw_text and "年龄：" in raw_text and "职务：" in raw_text:
                id_value = f"姓名：{legal_representative_name}          性别：{legal_representative_gender}          年龄：{legal_representative_age}          职务：{legal_representative_title}          "
                paragraph_actions.append(self._full_replace_action(paragraph, field_name="legal_representative_identity", value=id_value, blocked=any(v == "【待人工确认】" for v in (legal_representative_gender, legal_representative_age, legal_representative_title))))
            elif "（应答人名称）" in raw_text and "法定代表人" in raw_text:
                paragraph_actions.append(self._placeholder_replace_action(paragraph, field_name="legal_rep_cert_statement", replacements=[("（应答人名称）", company_name)]))
            elif ("本授权书声明：" in raw_text or "本授权书声明" in raw_text) and ("（公司名称）" in raw_text or "(公司名称)" in raw_text):
                paragraph_actions.append(
                    self._full_replace_action(
                        paragraph,
                        field_name="authorization_statement",
                        value=build_authorization_statement(
                            raw_text,
                            country_or_region=country_or_region,
                            company_name=company_name,
                            legal_representative_name=legal_representative_name,
                            legal_representative_title=legal_representative_title,
                            authorized_representative_name=authorized_representative_name,
                            authorized_representative_title=authorized_representative_title,
                            authorized_representative_id=authorized_representative_id,
                            project_name=project_name,
                            bid_no=bid_no,
                        ),
                        blocked=any(value == "【待人工确认】" for value in (country_or_region, legal_representative_title, authorized_representative_title, authorized_representative_id)),
                    )
                )
            elif raw_text.startswith("本授权书于") and "年" in raw_text and "月" in raw_text and "日" in raw_text:
                paragraph_actions.append(
                    self._full_replace_action(
                        paragraph,
                        field_name="service_date",
                        value=build_authorization_effective_statement(service_date),
                    )
                )
            elif raw_text.startswith("投标人（"):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="company_name", value=company_name))
            elif raw_text.startswith("法定代表人（签字或电子印章"):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="legal_representative_name", value=legal_representative_name))
            elif raw_text.startswith("授权代理人姓名：") or raw_text.startswith("授权代理人："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="authorized_representative_name_detail", value=authorized_representative_name))
            elif "职" in raw_text and "务" in raw_text and "：" in raw_text and raw_text.replace("　","").replace(" ","").startswith("职务："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="authorized_representative_title_detail", value=authorized_representative_title))
            elif raw_text.startswith("详细通讯地址："):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="authorized_representative_address", value=authorized_rep_address))
            elif raw_text.startswith("邮") and "编" in raw_text and "：" in raw_text:
                paragraph_actions.append(self._label_value_action(paragraph, field_name="authorized_representative_postal", value=authorized_rep_postal))
            elif raw_text.startswith("电") and "话" in raw_text and "：" in raw_text:
                paragraph_actions.append(self._label_value_action(paragraph, field_name="authorized_representative_phone", value=authorized_rep_phone))
            elif raw_text.startswith("传") and "真" in raw_text and "：" in raw_text:
                paragraph_actions.append(self._label_value_action(paragraph, field_name="authorized_representative_fax", value=authorized_rep_fax))
            elif raw_text.startswith("授权代理人（签字或电子印章"):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="authorized_representative_name", value=authorized_representative_name))
            elif raw_text.startswith("身份证号码："):
                identity_slot_index += 1
                if identity_slot_index == 1:
                    paragraph_actions.append(self._label_value_action(paragraph, field_name="legal_representative_id", value=legal_representative_id, status="blocked" if legal_representative_id == "【待人工确认】" else "ready", reason="缺少法定代表人身份证号码" if legal_representative_id == "【待人工确认】" else None))
                elif identity_slot_index == 2:
                    paragraph_actions.append(self._label_value_action(paragraph, field_name="authorized_representative_id", value=authorized_representative_id, status="blocked" if authorized_representative_id == "【待人工确认】" else "ready", reason="缺少授权代理人身份证号码" if authorized_representative_id == "【待人工确认】" else None))
            elif raw_text == "法定代表人身份证复印件（正反面）":
                if not pasteboard_routed:
                    image_insertions.extend(self._pair_insertions(paragraph, "legal_representative_identity_pair", self._identity_paths(attachments, "legal_representative"), insert_after=True))
            elif raw_text == "授权代理人身份证复印件（正反面）":
                if not pasteboard_routed:
                    image_insertions.extend(self._pair_insertions(paragraph, "authorized_representative_identity_pair", self._identity_paths(attachments, "authorized_representative"), insert_after=True))
            elif raw_text == "授权代理人社保缴纳证明：":
                social_security_pages = self._social_security_paths(attachments)
                if social_security_pages:
                    image_insertions.extend(self._pair_insertions(paragraph, "authorized_representative_social_security", social_security_pages, insert_after=True, image_width_inches=5.0))
                else:
                    paragraph_actions.append(self._full_replace_action(paragraph, field_name="authorized_representative_social_security_note", value="授权代理人社保缴纳证明：待后续补充"))

        covered_fields = [
            "company_name",
            "legal_representative_name",
            "legal_representative_title",
            "authorized_representative_name",
            "authorized_representative_title",
            "project_name",
            "bid_no",
            "service_date",
            "legal_representative_id",
            "authorized_representative_id",
            "country_or_region",
            "company_type",
            "established_date",
            "business_term",
            "legal_representative_birth",
            "legal_representative_gender",
            "legal_representative_age",
        ]
        return self.make_result(
            render_plan={
                "paragraph_actions": paragraph_actions,
                "image_insertions": image_insertions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={"block_id": block.get("block_id"), "title": block.get("title")},
        )

    def _nth_blank_paragraph(self, paragraphs: list[dict], start_index: int, n: int) -> dict | None:
        count = 0
        for paragraph in paragraphs[start_index + 1:]:
            if (paragraph.get("raw_text") or "").strip() == "":
                count += 1
                if count == n:
                    return paragraph
        return None

    def _identity_paths(self, attachments: dict, prefix: str) -> list[str]:
        return existing_identity_paths(attachments, prefix)

    def _social_security_paths(self, attachments: dict) -> list[str]:
        pages = attachments.get("authorized_representative_social_security_pages", [])
        return [p for p in pages if p and Path(p).exists()]

    @staticmethod
    def _find_identity_pasteboards(tables: list[dict]) -> list[dict]:
        """识别 [正面/空/反面/空] 形状的身份证粘贴框表。"""
        matches = []
        for t in tables:
            rows = [[(c or "").strip() for c in row] for row in t.get("rows", [])]
            if len(rows) == 4 and rows[0] and rows[2]:
                if rows[0][0] == "正面" and rows[2][0] == "反面":
                    matches.append(t)
        return matches

    @staticmethod
    def _cell_image_insertion(table_index: int, row_index: int, col_index: int,
                              image_path: str, field_name: str,
                              image_width_inches: float = 2.6) -> dict:
        return {
            "anchor_id": f"t-{table_index}-{row_index}-{col_index}::image",
            "field_name": field_name,
            "value": image_path,
            "anchor_text": "",
            "status": "ready",
            "reason": None,
            "metadata": {
                "cell_target": {
                    "table_index": table_index,
                    "row_index": row_index,
                    "col_index": col_index,
                },
                "image_width_inches": image_width_inches,
            },
        }

    def _route_pasteboards_by_title(self, block: dict, pasteboards: list[dict],
                                    attachments: dict) -> list[dict]:
        """根据 block.title 把粘贴框分给法代或授权代理人。

        当 block 拆分让 (1)/(2) 子块带前缀（如 "（1）法定代表人..."），段落 raw_text 严格相等
        匹配会失败；此处直接基于 title 关键词判断填谁。
        """
        if not pasteboards:
            return []
        title = block.get("title", "") or ""
        is_legal = "法定代表人" in title or "法人" in title
        is_auth = ("授权" in title or "被授权" in title or "代理" in title) and not is_legal
        if is_legal:
            prefix = "legal_representative"
            front_field = "legal_representative_id_front"
            back_field = "legal_representative_id_back"
        elif is_auth:
            prefix = "authorized_representative"
            front_field = "authorized_representative_id_front"
            back_field = "authorized_representative_id_back"
        else:
            return []
        paths = self._identity_paths(attachments, prefix)
        insertions: list[dict] = []
        for board in pasteboards:
            insertions.extend(self._fill_pasteboard(
                board, paths, front_field=front_field, back_field=back_field,
            ))
        return insertions

    def _fill_pasteboard(self, table: dict, paths: list[str], *,
                         front_field: str, back_field: str) -> list[dict]:
        """正/反两张图填入 [正面/空/反面/空] 粘贴框表的 cell(1,0) 和 cell(3,0)。"""
        insertions = []
        tidx = table.get("table_index")
        if tidx is None:
            return insertions
        if len(paths) >= 1 and paths[0]:
            insertions.append(self._cell_image_insertion(
                table_index=tidx, row_index=1, col_index=0,
                image_path=paths[0], field_name=front_field,
            ))
        if len(paths) >= 2 and paths[1]:
            insertions.append(self._cell_image_insertion(
                table_index=tidx, row_index=3, col_index=0,
                image_path=paths[1], field_name=back_field,
            ))
        return insertions

    def _pair_insertions(self, insertion_paragraph: dict, field_name: str, image_paths: list[str], insert_after: bool = False, image_width_inches: float = 2.6) -> list[dict]:
        insertions = []
        for image_index, image_path in enumerate(image_paths):
            insertions.append(
                {
                    "anchor_id": f"p-{insertion_paragraph['paragraph_index']}::image::{field_name}::{image_index}",
                    "field_name": field_name,
                    "value": image_path,
                    "anchor_text": insertion_paragraph.get("raw_text"),
                    "status": "ready",
                    "reason": None,
                    "metadata": {
                        "paragraph_index": insertion_paragraph.get("paragraph_index"),
                        "block_type": insertion_paragraph.get("block_type"),
                        "image_width_inches": image_width_inches,
                        "append_image": image_index > 0,
                        "insert_after_paragraph": insert_after,
                        "insertion_group": field_name,
                    },
                }
            )
        return insertions

    def _label_value_action(self, paragraph: dict, *, field_name: str, value: str, status: str = "ready", reason: str | None = None) -> dict:
        actual_status = status if value not in {"", None} else "missing"
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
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

    def _full_replace_action(self, paragraph: dict, *, field_name: str, value: str, blocked: bool = False) -> dict:
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": "blocked" if blocked else "ready",
            "reason": "授权书复合占位仍有待确认字段" if blocked else None,
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

    def _derive_gender_from_id(self, id_number: str) -> str:
        if not id_number or id_number == "【待人工确认】" or len(id_number) != 18:
            return "【待人工确认】"
        if id_number[16].isdigit():
            return "男" if int(id_number[16]) % 2 == 1 else "女"
        return "【待人工确认】"

    def _derive_age_from_birth(self, birth: str) -> str:
        if not birth or birth == "【待人工确认】":
            return "【待人工确认】"
        m = re.search(r"(\d{4})\s*年", birth)
        if m:
            return f"{2026 - int(m.group(1))}岁"
        return "【待人工确认】"

    def _placeholder_replace_action(self, paragraph: dict, *, field_name: str, replacements: list[tuple[str, str]], blocked: bool = False) -> dict:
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
            "reason": "授权书复合占位仍有待确认字段" if blocked else None,
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

