from __future__ import annotations

from app.generation.base_doc_builder import BaseDocBuilder
from app.generation.rules.refund_account_rules import refund_account_table_field


class BidBondRefundAccountBuilder(BaseDocBuilder):
    doc_type = "bid_bond_refund_account"
    writer_type = "table_form"
    required_fields = ["account_name", "bank_name", "bank_account", "company_name", "service_date"]
    optional_fields = []

    def build(self, *, block: dict, mapped_fields: dict[str, str], field_packs: dict[str, dict[str, str]], context: dict):
        enterprise_profile = context.get("enterprise_profile", {})
        basic_info = context.get("basic_info", {})
        company_name = self.get_value(mapped_fields, "company_name")
        account_name = self.get_value(enterprise_profile, "company_name")
        bank_name = self.get_value(enterprise_profile, "bank_name", "basic.metadata.bank_name", default="【待人工确认】")
        bank_account = self.get_value(enterprise_profile, "bank_account", "basic.metadata.bank_account", default="【待人工确认】")
        service_date = self.get_value(basic_info, "sign_date.display_default")

        table_actions = []
        for table in block.get("metadata", {}).get("tables", []):
            for row_index, row in enumerate(table.get("rows", [])):
                if len(row) < 2:
                    continue
                field_name = refund_account_table_field((row[0] or "").strip())
                if field_name == "account_name":
                    table_actions.append(self._table_action(table, row_index, 1, "account_name", account_name))
                elif field_name == "bank_name":
                    table_actions.append(self._table_action(table, row_index, 1, "bank_name", bank_name, status="blocked" if bank_name == "【待人工确认】" else "ready", reason="缺少开户银行" if bank_name == "【待人工确认】" else None))
                elif field_name == "bank_account":
                    table_actions.append(self._table_action(table, row_index, 1, "bank_account", bank_account, status="blocked" if bank_account == "【待人工确认】" else "ready", reason="缺少退款账号" if bank_account == "【待人工确认】" else None))

        paragraph_actions = []
        for paragraph in block.get("metadata", {}).get("paragraphs", []):
            raw_text = (paragraph.get("raw_text") or "").strip()
            if raw_text.startswith("投标人电子印章："):
                paragraph_actions.append(self._paragraph_action(paragraph, "company_name", company_name))
            elif raw_text.startswith("日期："):
                paragraph_actions.append(self._paragraph_action(paragraph, "service_date", service_date))

        covered_fields = ["account_name", "bank_name", "bank_account", "company_name", "service_date"]
        return self.make_result(
            render_plan={
                "table_actions": table_actions,
                "paragraph_actions": paragraph_actions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={"block_id": block.get("block_id"), "title": block.get("title")},
        )

    def _table_action(self, table: dict, row_index: int, col_index: int, field_name: str, value: str, status: str = "ready", reason: str | None = None) -> dict:
        actual_status = status if value not in {"", None} else "missing"
        return {
            "anchor_id": f"t-{table['table_index']}-{row_index}-{col_index}",
            "field_name": field_name,
            "value": value,
            "anchor_text": table.get("rows", [[]])[row_index][col_index] if len(table.get("rows", [])) > row_index and len(table.get("rows", [])[row_index]) > col_index else None,
            "target_type": "table_cell",
            "status": actual_status,
            "reason": reason,
            "metadata": {
                "table_index": table.get("table_index"),
                "row_index": row_index,
                "col_index": col_index,
                "block_type": table.get("block_type"),
                "routes": [f"t-{table['table_index']}-{row_index}-{col_index}"],
                "field_route_count": 1,
            },
        }

    def _paragraph_action(self, paragraph: dict, field_name: str, value: str) -> dict:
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

