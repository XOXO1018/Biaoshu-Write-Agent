from __future__ import annotations

from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class PricingTableBuilder(BaseDocBuilder):
    """报价表 Builder

    适配各类报价表（折扣率表、费率承诺表等）。
    表格结构因招标文件而异，builder 按行序号匹配 context 数据填入最后一列空单元格。

    数据流：
      Claude 步骤5 分析报价表结构 → 准备报价数据
      → 写入 instruction.json 的 pricing_table 字段
      → 本 builder 从 context["pricing_table"] 读取 → 填入表格
    """

    doc_type = "pricing_table"
    writer_type = "table_form"
    required_fields = []
    optional_fields = ["company_name", "service_date"]

    _PLACEHOLDER = "【待人工填写报价】"

    def build(
        self,
        *,
        block: dict[str, Any],
        mapped_fields: dict[str, str],
        field_packs: dict[str, dict[str, Any]],
        context: dict[str, Any],
    ):
        pricing_data = context.get("pricing_table", {})
        block_id = block.get("block_id", "")
        block_title = block.get("title", "")

        # Support both flat (rows at top) and grouped (tables[].rows) structures
        rows_data = pricing_data.get("rows", [])
        if not rows_data:
            for tbl in pricing_data.get("tables", []):
                if tbl.get("section_id") == block_id:
                    rows_data = tbl.get("rows", [])
                    break

        paragraph_actions: list[dict[str, Any]] = []
        table_actions: list[dict[str, Any]] = []

        # 段落区：签章行
        for paragraph in block.get("metadata", {}).get("paragraphs", []):
            raw_text = (paragraph.get("raw_text") or "").strip()
            if "电子印章" in raw_text or ("投标人" in raw_text and "章" in raw_text):
                company_name = self.get_value(mapped_fields, "company_name")
                paragraph_actions.append(
                    self._label_value_action(
                        paragraph,
                        field_name="company_name",
                        value=f"投标人电子印章：{company_name}",
                    )
                )

        # 表格区：按行填入报价
        for table in block.get("metadata", {}).get("tables", []):
            table_rows = table.get("rows", [])
            if len(table_rows) < 2:
                continue

            header_row_idx = self._find_header_row(table_rows)
            if header_row_idx is None:
                continue

            fill_col = self._find_fill_column(table_rows[header_row_idx])

            for data_idx, row_idx in enumerate(
                range(header_row_idx + 1, len(table_rows))
            ):
                row = table_rows[row_idx]
                if len(row) < 2:
                    continue
                first_cell = (row[0] or "").strip()
                if not first_cell or first_cell in ("合计", "总计", "备注"):
                    continue

                row_data = self._find_row_data(rows_data, data_idx, first_cell)
                value = row_data.get("value", self._PLACEHOLDER) if row_data else self._PLACEHOLDER
                status = "ready" if value != self._PLACEHOLDER else "missing"

                table_actions.append({
                    "anchor_id": f"t-{table['table_index']}-{row_idx}-{fill_col}",
                    "field_name": f"pricing_{row_idx}",
                    "value": value,
                    "anchor_text": row[fill_col] if fill_col < len(row) else "",
                    "target_type": "table_cell",
                    "status": status,
                    "reason": None if status == "ready" else "报价待人工填写",
                    "metadata": {
                        "table_index": table.get("table_index"),
                        "row_index": row_idx,
                        "col_index": fill_col,
                        "block_type": table.get("block_type"),
                        "routes": [f"t-{table['table_index']}-{row_idx}-{fill_col}"],
                        "field_route_count": 1,
                    },
                })

        covered_fields = list({a["field_name"] for a in paragraph_actions + table_actions})
        return self.make_result(
            render_plan={
                "table_actions": table_actions,
                "paragraph_actions": paragraph_actions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={"block_id": block_id, "title": block_title},
        )

    def _find_header_row(self, rows: list[list[str]]) -> int | None:
        for i, row in enumerate(rows):
            text = " ".join(cell or "" for cell in row).lower()
            if any(kw in text for kw in ("序号", "项目", "类型", "业务", "评估", "采购内容", "报价方式")):
                return i
        return 0 if rows else None

    def _find_fill_column(self, header_row: list[str]) -> int:
        for i in range(len(header_row) - 1, -1, -1):
            cell = (header_row[i] or "").strip()
            if any(kw in cell for kw in ("折扣", "费率", "报价", "单价", "金额", "总价", "比率")):
                return i
        return len(header_row) - 1

    def _find_row_data(
        self, rows_data: list[dict], data_idx: int, first_cell: str
    ) -> dict | None:
        for rd in rows_data:
            if rd.get("seq") == first_cell or rd.get("seq") == str(data_idx + 1):
                return rd
        if data_idx < len(rows_data):
            return rows_data[data_idx]
        return None
