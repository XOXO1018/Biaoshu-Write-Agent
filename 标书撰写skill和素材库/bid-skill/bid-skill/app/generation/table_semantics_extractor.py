from __future__ import annotations

from typing import Any


class TableSemanticsExtractor:
    """从表格中提取语义化的表单结构，供 builder 按字段名填值。

    目前支持两种 doc_type 的表格语义提取：
    - bid_summary_table: 报价汇总表（label → 报价字段名映射）
    - bid_bond_refund_account: 退款账户表（label → 银行账户字段名映射）
    """
    def extract(self, *, doc_type: str, tables: list[dict[str, Any]], paragraphs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        forms: list[dict[str, Any]] = []
        readonly_paragraph_indexes: list[int] = []

        if doc_type == "bid_summary_table":
            # 报价汇总表的表头文本 → 字段名映射（硬编码，来自特定招标文件模板）
            # 如果招标文件的报价表表头不同，需要在此扩展
            label_map = {
                "商品房住宅评估服务费用单价（不含税）(元/件)": "residential_unit_price_no_tax",
                "商品房住宅评估服务费用单价 （含税）(元/件)": "residential_unit_price_tax_included",
                "商品房住宅外的其他房地产评估服务折扣率(含 税，非 OFF%)": "other_real_estate_discount_rate",
                "纯土地评估服务折扣率(含税，非 OFF%)": "land_discount_rate",
            }
            for table in tables:
                rows = []
                for row_index, row in enumerate(table.get("rows", [])):
                    if len(row) < 2:
                        continue
                    label = row[0]
                    if label in label_map:
                        rows.append(
                            {
                                "row_index": row_index,
                                "label": label,
                                "field_name": label_map[label],
                                "label_col_index": 0,
                                "value_col_index": 1,
                            }
                        )
                if rows:
                    forms.append(
                        {
                            "table_index": table.get("table_index"),
                            "label_columns": [0],
                            "value_columns": [1],
                            "readonly_row_indexes": [0],
                            "rows": rows,
                        }
                    )
            for paragraph in paragraphs or []:
                raw_text = (paragraph.get("raw_text") or "").strip()
                if raw_text.startswith("备注：") or raw_text == "担责任。":
                    readonly_paragraph_indexes.append(paragraph.get("paragraph_index"))

        elif doc_type == "bid_bond_refund_account":
            # 退款账户表的表头文本 → 字段名映射
            label_map = {
                "开户名称：": "account_name",
                "开户银行：": "bank_name",
                "账号：": "bank_account",
            }
            for table in tables:
                rows = []
                for row_index, row in enumerate(table.get("rows", [])):
                    if len(row) < 2:
                        continue
                    label = row[0].strip()
                    if label in label_map:
                        rows.append(
                            {
                                "row_index": row_index,
                                "label": label,
                                "field_name": label_map[label],
                                "label_col_index": 0,
                                "value_col_index": 1,
                            }
                        )
                if rows:
                    forms.append(
                        {
                            "table_index": table.get("table_index"),
                            "label_columns": [0],
                            "value_columns": [1],
                            "readonly_row_indexes": [],
                            "rows": rows,
                        }
                    )

        return {
            "forms": forms,
            "readonly_paragraph_indexes": sorted(set(index for index in readonly_paragraph_indexes if index is not None)),
        }
