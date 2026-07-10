from __future__ import annotations

from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class ReviewIndexBuilder(BaseDocBuilder):
    """评审索引表 Builder

    填充评审索引表的"页码"列。数据由 Claude 在步骤 5 准备，
    写入 context["review_index"]["rows"]。
    如果没有提供页码数据，填入占位符并标记 missing。
    """

    doc_type = "review_index"
    writer_type = "table_form"
    required_fields = []
    optional_fields = []

    _PLACEHOLDER = "【待人工补充页码】"

    def build(
        self,
        *,
        block: dict[str, Any],
        mapped_fields: dict[str, str],
        field_packs: dict[str, dict[str, Any]],
        context: dict[str, Any],
    ):
        index_data = context.get("review_index", {})
        rows_data = index_data.get("rows", [])
        block_id = block.get("block_id", "")
        block_title = block.get("title", "")

        table_actions: list[dict[str, Any]] = []

        for table in block.get("metadata", {}).get("tables", []):
            table_rows = table.get("rows", [])
            if len(table_rows) < 2:
                continue

            header_row_idx = self._find_header_row(table_rows)
            if header_row_idx is None:
                continue

            page_col = self._find_page_column(table_rows[header_row_idx])

            for data_idx, row_idx in enumerate(
                range(header_row_idx + 1, len(table_rows))
            ):
                row = table_rows[row_idx]
                if len(row) < 2:
                    continue
                first_cell = (row[0] or "").strip()
                if not first_cell:
                    continue

                row_data = self._find_row_data(rows_data, data_idx, first_cell)
                value = row_data.get("page_ref", self._PLACEHOLDER) if row_data else self._PLACEHOLDER
                status = "ready" if value != self._PLACEHOLDER else "missing"

                table_actions.append({
                    "anchor_id": f"t-{table['table_index']}-{row_idx}-{page_col}",
                    "field_name": f"review_page_{row_idx}",
                    "value": value,
                    "anchor_text": row[page_col] if page_col < len(row) else "",
                    "target_type": "table_cell",
                    "status": status,
                    "reason": None if status == "ready" else "页码待人工补充",
                    "metadata": {
                        "table_index": table.get("table_index"),
                        "row_index": row_idx,
                        "col_index": page_col,
                        "block_type": table.get("block_type"),
                        "routes": [f"t-{table['table_index']}-{row_idx}-{page_col}"],
                        "field_route_count": 1,
                    },
                })

        covered_fields = list({a["field_name"] for a in table_actions})
        return self.make_result(
            render_plan={
                "table_actions": table_actions,
                "paragraph_actions": [],
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={"block_id": block_id, "title": block_title},
        )

    def _find_header_row(self, rows: list[list[str]]) -> int | None:
        for i, row in enumerate(rows):
            text = " ".join(cell or "" for cell in row)
            if any(kw in text for kw in ("序号", "评审", "内容", "页码")):
                return i
        return 0 if rows else None

    def _find_page_column(self, header_row: list[str]) -> int:
        for i, cell in enumerate(header_row):
            if any(kw in (cell or "") for kw in ("页码", "页数", "位置")):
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
