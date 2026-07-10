from __future__ import annotations

from app.generation.base_doc_builder import BaseDocBuilder
from app.generation.rules.bid_summary_table_rules import bid_summary_table_field


class BidSummaryTableBuilder(BaseDocBuilder):
    doc_type = "bid_summary_table"
    writer_type = "table_form"
    required_fields = ["bid_no", "project_name"]
    optional_fields = ["residential_unit_price_no_tax", "residential_unit_price_tax_included", "other_real_estate_discount_rate", "land_discount_rate"]

    def build(self, *, block: dict, mapped_fields: dict[str, str], field_packs: dict[str, dict[str, str]], context: dict):
        paragraph_actions = []
        for paragraph in block.get("metadata", {}).get("paragraphs", []):
            raw_text = (paragraph.get("raw_text") or "").strip()
            if raw_text.startswith("招标编号："):
                paragraph_actions.append(self._paragraph_action(paragraph, "bid_no", mapped_fields.get("bid_no") or "【待人工确认】"))
            elif raw_text.startswith("项目名称："):
                paragraph_actions.append(self._paragraph_action(paragraph, "project_name", mapped_fields.get("project_name") or "【待人工确认】"))

        table_actions = []
        for table in block.get("metadata", {}).get("tables", []):
            for row_index, row in enumerate(table.get("rows", [])):
                if len(row) < 2:
                    continue
                field_name = bid_summary_table_field(row[0])
                if field_name:
                    table_actions.append(self._table_action(table, row_index, 1, field_name, "【待填写】", status="missing", reason="缺少报价数据"))

        covered_fields = ["bid_no", "project_name", "residential_unit_price_no_tax", "residential_unit_price_tax_included", "other_real_estate_discount_rate", "land_discount_rate"]
        return self.make_result(
            render_plan={
                "table_actions": table_actions,
                "paragraph_actions": paragraph_actions,
                "covered_fields": covered_fields,
                "preserve_readonly_paragraphs": [1266, 1267],
            },
            covered_fields=covered_fields,
            metadata={"block_id": block.get("block_id"), "title": block.get("title")},
        )

    def _table_action(self, table: dict, row_index: int, col_index: int, field_name: str, value: str, status: str, reason: str) -> dict:
        return {
            "anchor_id": f"t-{table['table_index']}-{row_index}-{col_index}",
            "field_name": field_name,
            "value": value,
            "anchor_text": table.get("rows", [[]])[row_index][col_index],
            "target_type": "table_cell",
            "status": status,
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
                "render_mode": "replace_after_colon",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }
