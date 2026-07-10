from __future__ import annotations

from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class ContractDeviationTableBuilder(BaseDocBuilder):
    """合同条款响应偏离表 Builder

    适配"合同条款响应偏离表"章节。
    表格结构：序号 | 合同条款 | 投标文件响应 | 偏离情况 | 说明

    数据流：
      Claude 步骤5 分析招标文件中的合同条款 → 生成偏离响应
      → 写入 instruction.json.contract_deviation_table → build_instruction 透传
      → 本 builder 从 context["contract_deviation_table"] 读取 → 生成 table_actions + paragraph_actions
    """

    doc_type = "contract_deviation_table"
    writer_type = "table_form"
    required_fields = []
    optional_fields = ["company_name", "service_date"]

    _DEFAULT_RESPONSE = "完全响应"
    _DEFAULT_DEVIATION = "无偏离"
    _DEFAULT_NOTE = "/"

    def build(
        self,
        *,
        block: dict[str, Any],
        mapped_fields: dict[str, str],
        field_packs: dict[str, dict[str, Any]],
        context: dict[str, Any],
    ):
        basic_info = context.get("basic_info", {})
        company_name = self.get_value(mapped_fields, "company_name")
        deviation_data = context.get("contract_deviation_table", {})

        block_id = block.get("block_id", "")
        block_title = block.get("title", "")

        paragraph_actions: list[dict[str, Any]] = []
        table_actions: list[dict[str, Any]] = []

        # ── 1. 段落区处理：签章行 ──
        for paragraph in block.get("metadata", {}).get("paragraphs", []):
            raw_text = (paragraph.get("raw_text") or "").strip()
            if raw_text.startswith("投标人电子印章") or raw_text.startswith("投标人（电子印章"):
                paragraph_actions.append(
                    self._make_paragraph_action(
                        paragraph,
                        field_name="company_name",
                        value=f"投标人电子印章：{company_name}",
                    )
                )
            elif raw_text.startswith("日期") and (
                raw_text.endswith("：") or raw_text.endswith(":")
            ):
                service_date = self.get_value(
                    basic_info,
                    "sign_date.display_default",
                    default="【待人工确认】",
                )
                paragraph_actions.append(
                    self._make_paragraph_action(
                        paragraph,
                        field_name="service_date",
                        value=f"日期：{service_date}",
                    )
                )

        # ── 2. 表格区处理 ──
        block_deviation = self._resolve_deviation_data(deviation_data, block_id)
        rows_data = block_deviation.get("rows", [])

        for table in self._iter_candidate_tables(block, context):
            table_rows = table.get("rows", [])
            if not table_rows:
                continue

            header_row_idx = self._find_header_row(table_rows)
            if header_row_idx is None:
                continue

            header = table_rows[header_row_idx]
            col_map = self._map_columns(header)

            for row_idx in range(header_row_idx + 1, len(table_rows)):
                row = table_rows[row_idx]
                if len(row) < 2:
                    continue

                first_cell = (row[0] or "").strip()
                if not first_cell or first_cell in ("合计", "总计"):
                    continue

                row_data = self._find_row_data(rows_data, row_idx - header_row_idx - 1, first_cell)

                if "response_col" in col_map:
                    response_value = row_data.get("response", self._DEFAULT_RESPONSE) if row_data else self._DEFAULT_RESPONSE
                    table_actions.append(
                        self._make_table_action(
                            table, row_idx, col_map["response_col"],
                            field_name=f"contract_response_{row_idx}",
                            value=response_value,
                        )
                    )

                if "deviation_col" in col_map:
                    deviation_value = row_data.get("deviation", self._DEFAULT_DEVIATION) if row_data else self._DEFAULT_DEVIATION
                    table_actions.append(
                        self._make_table_action(
                            table, row_idx, col_map["deviation_col"],
                            field_name=f"contract_deviation_{row_idx}",
                            value=deviation_value,
                        )
                    )

                if "note_col" in col_map:
                    note_value = row_data.get("note", self._DEFAULT_NOTE) if row_data else self._DEFAULT_NOTE
                    table_actions.append(
                        self._make_table_action(
                            table, row_idx, col_map["note_col"],
                            field_name=f"contract_note_{row_idx}",
                            value=note_value,
                        )
                    )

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

    # ────────────────── helpers ──────────────────

    def _resolve_deviation_data(self, deviation_data: dict, block_id: str) -> dict:
        sections = deviation_data.get("sections", {})
        if block_id and block_id in sections:
            return sections[block_id]
        if "rows" in deviation_data:
            return deviation_data
        return {}

    def _find_header_row(self, rows: list[list[str]]) -> int | None:
        for i, row in enumerate(rows):
            row_text = " ".join((cell or "") for cell in row)
            if any(kw in row_text for kw in ("序号", "编号", "条款")):
                return i
        return 0 if rows else None

    def _iter_candidate_tables(self, block: dict, context: dict) -> list[dict]:
        tables = list(block.get("metadata", {}).get("tables", []))
        seen = {table.get("table_index") for table in tables}
        for table in context.get("template_tables", []):
            idx = table.get("table_index")
            if idx in seen:
                continue
            if self._is_contract_deviation_table(table):
                tables.append(table)
                seen.add(idx)
        return tables

    def _is_contract_deviation_table(self, table: dict) -> bool:
        rows = table.get("rows", [])
        if not rows:
            return False
        header = "".join(str(cell) for cell in rows[0])
        return (
            "合同" in header
            and "条款" in header
            and "投标文件" in header
            and "偏离" in header
        )

    def _map_columns(self, header: list[str]) -> dict[str, int]:
        col_map: dict[str, int] = {}
        for i, cell in enumerate(header):
            cell_text = (cell or "").strip()
            if any(kw in cell_text for kw in ("响应", "投标文件", "应答")):
                col_map["response_col"] = i
            elif "偏离" in cell_text:
                col_map["deviation_col"] = i
            elif any(kw in cell_text for kw in ("说明", "备注")):
                col_map["note_col"] = i
        return col_map

    def _find_row_data(self, rows_data: list[dict], data_idx: int, seq_no: str) -> dict | None:
        for rd in rows_data:
            if str(rd.get("seq", "")).strip() == seq_no:
                return rd
        if 0 <= data_idx < len(rows_data):
            return rows_data[data_idx]
        return None

    def _make_table_action(self, table: dict, row_index: int, col_index: int, *, field_name: str, value: str) -> dict:
        rows = table.get("rows", [])
        anchor_text = rows[row_index][col_index] if row_index < len(rows) and col_index < len(rows[row_index]) else ""
        return {
            "anchor_id": f"t-{table['table_index']}-{row_index}-{col_index}",
            "field_name": field_name,
            "value": value,
            "anchor_text": anchor_text,
            "target_type": "table_cell",
            "status": "ready" if value not in {"", None} else "missing",
            "reason": None if value not in {"", None} else "字段缺失",
            "metadata": {
                "table_index": table.get("table_index"),
                "row_index": row_index,
                "col_index": col_index,
                "block_type": table.get("block_type"),
                "routes": [f"t-{table['table_index']}-{row_index}-{col_index}"],
                "field_route_count": 1,
            },
        }

    def _make_paragraph_action(self, paragraph: dict, *, field_name: str, value: str) -> dict:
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
