from __future__ import annotations

from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder
from app.config.project_settings import settings
from app.generation.rules.related_party_disclosure_rules import (
    DISCLOSURE_MODE_CONSERVATIVE_NONE,
    build_relationship_matrix_cells,
    is_relationship_matrix_table,
    looks_like_next_top_heading,
)


class RelatedPartyDisclosureBuilder(BaseDocBuilder):
    """投标人关联关系披露表生成器

    处理关联关系披露字段：
    - 投标人名称
    - 统一社会信用代码
    - 法定代表人
    - 控股股东信息
    - 关联公司信息
    - 日期
    """
    doc_type = "related_party_disclosure"
    writer_type = "table_form"
    required_fields = [
        "company_name",
        "unified_social_credit_code",
        "legal_representative_name",
    ]
    optional_fields = [
        "shareholder_info",
        "related_companies",
        "service_date",
        "project_name",
        "bid_no",
    ]

    def build(self, *, block: dict[str, Any], mapped_fields: dict[str, str], field_packs: dict[str, dict[str, Any]], context: dict[str, Any]):
        enterprise_profile = context.get("enterprise_profile", {})
        basic_info = context.get("basic_info", {})

        company_name = self.get_value(mapped_fields, "company_name")
        unified_social_credit_code = self.get_value(mapped_fields, "unified_social_credit_code")
        legal_representative_name = self.get_value(mapped_fields, "legal_representative")
        project_name = self.get_value(mapped_fields, "project_name")
        bid_no = self.get_value(mapped_fields, "bid_no")
        service_date = self.get_value(basic_info, "sign_date.display_default")

        # 股东信息 - 从 enterprise_profile 读取
        shareholder_info = self._format_shareholder_info(enterprise_profile)
        # 关联公司信息
        related_companies = self._format_related_companies(enterprise_profile)

        active_paragraphs, next_heading_order = self._slice_current_section_paragraphs(
            block.get("metadata", {}).get("paragraphs", [])
        )
        active_tables = self._slice_current_section_tables(
            block.get("metadata", {}).get("tables", []),
            active_paragraphs,
            next_heading_order,
        )

        table_actions = []
        for table in active_tables:
            if is_relationship_matrix_table(table):
                for row_index, col_index, value in build_relationship_matrix_cells(
                    table,
                    disclosure_mode=settings.disclosure_mode,
                ):
                    table_actions.append(
                        self._table_action(
                            table,
                            row_index,
                            col_index,
                            "related_companies",
                            value,
                            status="ready",
                            reason=None,
                        )
                    )
                continue
            if self._is_bidder_basic_table(table):
                table_actions.extend(self._bidder_basic_table_actions(table, enterprise_profile, company_name, legal_representative_name))
                continue
            if self._is_branch_table(table):
                table_actions.extend(self._branch_table_actions(table, enterprise_profile))
                continue

            for row_index, row in enumerate(table.get("rows", [])):
                if len(row) < 2:
                    continue
                label = (row[0] or "").strip()

                # 投标人名称
                if "投标人名称" in label or "投标人全称" in label or "单位名称" in label or "公司名称" in label:
                    table_actions.append(self._table_action(table, row_index, 1, "company_name", company_name))
                # 统一社会信用代码
                elif "统一社会信用代码" in label or "社会信用代码" in label:
                    table_actions.append(self._table_action(table, row_index, 1, "unified_social_credit_code", unified_social_credit_code))
                # 法定代表人
                elif "法定代表人" in label:
                    table_actions.append(self._table_action(table, row_index, 1, "legal_representative_name", legal_representative_name))
                # 股东信息/股权结构
                elif "股东" in label or "股权" in label or "出资" in label:
                    table_actions.append(self._table_action(table, row_index, 1, "shareholder_info", shareholder_info, status=shareholder_info.get("status", "ready"), reason=shareholder_info.get("reason")))
                # 关联公司信息
                elif "关联" in label or "关联企业" in label or "关联关系" in label:
                    table_actions.append(self._table_action(table, row_index, 1, "related_companies", related_companies.get("value"), status=related_companies.get("status", "ready"), reason=related_companies.get("reason")))
                # 注册地址/办公地址
                elif "注册地址" in label or "办公地址" in label or "住所" in label:
                    address = self._get_address(enterprise_profile, label)
                    table_actions.append(self._table_action(table, row_index, 1, "address", address.get("value"), status=address.get("status", "ready"), reason=address.get("reason")))
                # 注册资本
                elif "注册资本" in label or "注册资金" in label:
                    registered_capital = self.get_value(enterprise_profile, "registered_capital", default="【待人工确认】")
                    table_actions.append(self._table_action(table, row_index, 1, "registered_capital", registered_capital, status="blocked" if registered_capital == "【待人工确认】" else "ready", reason="缺少注册资本信息" if registered_capital == "【待人工确认】" else None))
                # 成立日期
                elif "成立日期" in label or "设立日期" in label or "注册日期" in label:
                    established_date = self.get_value(enterprise_profile, "established_date", default="【待人工确认】")
                    table_actions.append(self._table_action(table, row_index, 1, "established_date", established_date, status="blocked" if established_date == "【待人工确认】" else "ready", reason="缺少成立日期信息" if established_date == "【待人工确认】" else None))
                # 联系方式
                elif "联系电话" in label or "联系方式" in label:
                    contact_phone = self.get_value(enterprise_profile, "contacts.phone", "company_phone", default="【待人工确认】")
                    table_actions.append(self._table_action(table, row_index, 1, "contact_phone", contact_phone, status="blocked" if contact_phone == "【待人工确认】" else "ready", reason="缺少联系电话信息" if contact_phone == "【待人工确认】" else None))
                # 经营范围
                elif "经营范围" in label or "业务范围" in label:
                    business_scope = self.get_value(enterprise_profile, "business_scope", default="【待人工确认】")
                    table_actions.append(self._table_action(table, row_index, 1, "business_scope", business_scope, status="blocked" if business_scope == "【待人工确认】" else "ready", reason="缺少经营范围信息" if business_scope == "【待人工确认】" else None))

        paragraph_actions = []
        for paragraph in active_paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()

            # 处理项目名称占位
            if "（项目名称）" in raw_text or "（招标项目名称）" in raw_text:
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
            # 处理项目编号占位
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
            # 处理投标人电子印章
            elif raw_text.startswith("投标人（盖章）：") or raw_text.startswith("投标人（公章）：") or raw_text.startswith("投标人电子印章："):
                paragraph_actions.append(self._paragraph_action(paragraph, "company_name", company_name))
            # 处理法定代表人签字
            elif raw_text.startswith("法定代表人（签字）：") or raw_text.startswith("法定代表人（签字或盖章）："):
                paragraph_actions.append(self._paragraph_action(paragraph, "legal_representative_name", legal_representative_name))
            # 处理日期
            elif raw_text.startswith("日期：") or raw_text.startswith("日期:"):
                paragraph_actions.append(self._paragraph_action(paragraph, "service_date", service_date))

        covered_fields = [
            "company_name",
            "unified_social_credit_code",
            "legal_representative_name",
            "shareholder_info",
            "related_companies",
            "service_date",
            "project_name",
            "bid_no",
        ]
        return self.make_result(
            render_plan={
                "table_actions": table_actions,
                "paragraph_actions": paragraph_actions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={"block_id": block.get("block_id"), "title": block.get("title")},
        )

    def _is_bidder_basic_table(self, table: dict[str, Any]) -> bool:
        """判断是否为投标人基本情况表（含投标人名称、统一社会信用代码等行）"""
        rows = table.get("rows", [])
        if not rows:
            return False
        labels = set()
        for row in rows:
            if row:
                label = (row[0] or "").strip()
                labels.add(label)
        return ("投标人名称" in labels or "投标人全称" in labels or "单位名称" in labels) and (
            "统一社会信用代码" in labels or "社会信用代码" in labels or "法定代表人" in labels
        )

    def _bidder_basic_table_actions(
        self,
        table: dict[str, Any],
        enterprise_profile: dict[str, Any],
        company_name: str,
        legal_representative_name: str,
    ) -> list[dict[str, Any]]:
        """处理投标人基本情况表，逐行匹配标签并填值"""
        unified_social_credit_code = self.get_value(enterprise_profile, "unified_social_credit_code", default="【待人工确认】")
        actions: list[dict[str, Any]] = []
        for row_index, row in enumerate(table.get("rows", [])):
            if len(row) < 2:
                continue
            label = (row[0] or "").strip()
            if "投标人名称" in label or "投标人全称" in label or "单位名称" in label or "公司名称" in label:
                actions.append(self._table_action(table, row_index, 1, "company_name", company_name))
            elif "统一社会信用代码" in label or "社会信用代码" in label:
                actions.append(self._table_action(table, row_index, 1, "unified_social_credit_code", unified_social_credit_code))
            elif "法定代表人" in label:
                actions.append(self._table_action(table, row_index, 1, "legal_representative_name", legal_representative_name))
            elif "注册地址" in label or "办公地址" in label or "住所" in label:
                address = self._get_address(enterprise_profile, label)
                actions.append(self._table_action(table, row_index, 1, "address", address.get("value"), status=address.get("status", "ready"), reason=address.get("reason")))
            elif "注册资本" in label or "注册资金" in label:
                registered_capital = self.get_value(enterprise_profile, "registered_capital", default="【待人工确认】")
                actions.append(self._table_action(table, row_index, 1, "registered_capital", registered_capital, status="blocked" if registered_capital == "【待人工确认】" else "ready", reason="缺少注册资本信息" if registered_capital == "【待人工确认】" else None))
            elif "成立日期" in label or "设立日期" in label or "注册日期" in label:
                established_date = self.get_value(enterprise_profile, "established_date", default="【待人工确认】")
                actions.append(self._table_action(table, row_index, 1, "established_date", established_date, status="blocked" if established_date == "【待人工确认】" else "ready", reason="缺少成立日期信息" if established_date == "【待人工确认】" else None))
            elif "联系电话" in label or "联系方式" in label:
                contact_phone = self.get_value(enterprise_profile, "contacts.phone", "company_phone", default="【待人工确认】")
                actions.append(self._table_action(table, row_index, 1, "contact_phone", contact_phone, status="blocked" if contact_phone == "【待人工确认】" else "ready", reason="缺少联系电话信息" if contact_phone == "【待人工确认】" else None))
            elif "经营范围" in label or "业务范围" in label:
                business_scope = self.get_value(enterprise_profile, "business_scope", default="【待人工确认】")
                actions.append(self._table_action(table, row_index, 1, "business_scope", business_scope, status="blocked" if business_scope == "【待人工确认】" else "ready", reason="缺少经营范围信息" if business_scope == "【待人工确认】" else None))
            elif "股东" in label or "股权" in label or "出资" in label:
                shareholder_info = self._format_shareholder_info(enterprise_profile)
                actions.append(self._table_action(table, row_index, 1, "shareholder_info", shareholder_info, status=shareholder_info.get("status", "ready"), reason=shareholder_info.get("reason")))
            elif "关联" in label:
                related_companies = self._format_related_companies(enterprise_profile)
                actions.append(self._table_action(table, row_index, 1, "related_companies", related_companies.get("value"), status=related_companies.get("status", "ready"), reason=related_companies.get("reason")))
        return actions

    def _is_branch_table(self, table: dict[str, Any]) -> bool:
        """判断是否为分支机构/子公司表"""
        rows = table.get("rows", [])
        if not rows:
            return False
        header = [str(cell or "").strip() for cell in rows[0]]
        header_text = "|".join(header)
        return "分支机构" in header_text or "分公司" in header_text or "子公司" in header_text

    def _branch_table_actions(self, table: dict[str, Any], enterprise_profile: dict[str, Any]) -> list[dict[str, Any]]:
        """处理分支机构表 — 当前保守填'无'"""
        actions: list[dict[str, Any]] = []
        rows = table.get("rows", [])
        for row_index, row in enumerate(rows[1:], start=1):
            for col_index in range(len(row)):
                cell = (row[col_index] or "").strip()
                if not cell:
                    actions.append(self._table_action(table, row_index, col_index, "branch_info", "无", status="ready", reason=None))
        return actions

    def _format_shareholder_info(self, enterprise_profile: dict) -> dict:
        """格式化股东信息"""
        # 尝试从 company_basic.md 或 enterprise_profile 读取股东信息
        shareholders = enterprise_profile.get("shareholders", [])

        if not shareholders:
            # 尝试从 field_packs 读取
            basic_info = enterprise_profile.get("basic", {})
            metadata = basic_info.get("metadata", {})
            shareholder_1 = metadata.get("shareholder_1")
            shareholder_2 = metadata.get("shareholder_2")
            shareholder_3 = metadata.get("shareholder_3")
            shareholder_4 = metadata.get("shareholder_4")

            shareholders = []
            if shareholder_1:
                shareholders.append(shareholder_1)
            if shareholder_2:
                shareholders.append(shareholder_2)
            if shareholder_3:
                shareholders.append(shareholder_3)
            if shareholder_4:
                shareholders.append(shareholder_4)

        if shareholders:
            # 用顿号分隔多个股东
            return {"value": "；".join(shareholders), "status": "ready", "reason": None}

        # 如果完全没有股东信息，返回待确认
        return {"value": "【待人工确认】", "status": "blocked", "reason": "企业资料缺少股东信息"}

    def _format_related_companies(self, enterprise_profile: dict) -> dict:
        """格式化关联公司信息"""
        related_company = enterprise_profile.get("related_company")
        related_company_note = enterprise_profile.get("related_company_note")

        if related_company:
            if related_company_note:
                return {"value": f"{related_company}（{related_company_note}）", "status": "ready", "reason": None}
            return {"value": related_company, "status": "ready", "reason": None}

        # 如果没有关联公司，填写"无"或"详见股东信息"
        return {"value": "无", "status": "ready", "reason": None}

    def _slice_current_section_paragraphs(self, paragraphs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int | None]:
        if not paragraphs:
            return [], None

        active: list[dict[str, Any]] = []
        next_heading_order: int | None = None
        first = True
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if first:
                active.append(paragraph)
                first = False
                continue
            if raw_text and looks_like_next_top_heading(raw_text):
                next_heading_order = paragraph.get("order_index")
                break
            active.append(paragraph)
        return active, next_heading_order

    def _slice_current_section_tables(self, tables: list[dict[str, Any]], paragraphs: list[dict[str, Any]], next_heading_order: int | None) -> list[dict[str, Any]]:
        if not tables:
            return []
        start_order = None
        for paragraph in paragraphs:
            start_order = paragraph.get("order_index")
            if start_order is not None:
                break
        if start_order is None:
            return tables

        active_tables: list[dict[str, Any]] = []
        for table in tables:
            order_index = table.get("order_index")
            if order_index is None or order_index < start_order:
                continue
            if next_heading_order is not None and order_index >= next_heading_order:
                continue
            active_tables.append(table)
        return active_tables

    def _get_address(self, enterprise_profile: dict, label: str) -> dict:
        """根据标签语义获取对应地址"""
        # 根据标签关键词判断地址类型
        if "注册" in label or "营业执照" in label:
            # 工商注册地址 - 需要与营业执照核对
            address = enterprise_profile.get("registered_address")
            if address:
                return {"value": address, "status": "ready", "reason": None}
            # 尝试从 company_name 或 contacts 读取
            address = enterprise_profile.get("company_name", {}).get("address")
            if address:
                return {"value": address, "status": "ready", "reason": None}
            return {"value": "【待人工确认】", "status": "blocked", "reason": "工商注册地址需与营业执照核对"}
        elif "联系" in label or "通信" in label or "办公" in label:
            # 投标联系地址
            address = enterprise_profile.get("contacts", {}).get("address")
            if address:
                return {"value": address, "status": "ready", "reason": None}
            return {"value": "【待人工确认】", "status": "blocked", "reason": "缺少联系地址信息"}
        else:
            # 默认尝试读取联系地址
            address = enterprise_profile.get("contacts", {}).get("address")
            if address:
                return {"value": address, "status": "ready", "reason": None}
            return {"value": "【待人工确认】", "status": "blocked", "reason": "缺少地址信息"}

    def _table_action(self, table: dict, row_index: int, col_index: int, field_name: str, value: str | dict, status: str = "ready", reason: str | None = None) -> dict[str, Any]:
        """创建表格单元格动作"""
        # 如果 value 是 dict（带有 status/reason 的结构化返回）
        if isinstance(value, dict):
            actual_status = value.get("status", status)
            actual_value = value.get("value", "")
            actual_reason = value.get("reason", reason)
        else:
            actual_status = status if value not in {"", None} else "missing"
            actual_value = value
            actual_reason = reason

        return {
            "anchor_id": f"t-{table['table_index']}-{row_index}-{col_index}",
            "field_name": field_name,
            "value": actual_value,
            "anchor_text": table.get("rows", [[]])[row_index][col_index] if len(table.get("rows", [])) > row_index and len(table.get("rows", [])[row_index]) > col_index else None,
            "target_type": "table_cell",
            "status": actual_status,
            "reason": actual_reason,
            "metadata": {
                "table_index": table.get("table_index"),
                "row_index": row_index,
                "col_index": col_index,
                "block_type": table.get("block_type"),
                "routes": [f"t-{table['table_index']}-{row_index}-{col_index}"],
                "field_route_count": 1,
            },
        }

    def _paragraph_action(self, paragraph: dict[str, Any], field_name: str, value: str) -> dict[str, Any]:
        """创建段落动作"""
        actual_status = "ready" if value not in {"", None} else "missing"
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": actual_status,
            "reason": None if actual_status == "ready" else "字段缺失",
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_after_colon",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

    def _placeholder_replace_action(self, paragraph: dict[str, Any], *, field_name: str, replacements: list[tuple[str, str]], blocked: bool = False) -> dict[str, Any]:
        """处理占位符替换"""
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
            "reason": "关联关系披露表复合占位仍有待确认字段" if blocked else None,
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

