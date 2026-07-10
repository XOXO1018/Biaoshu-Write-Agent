from __future__ import annotations

from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class RequirementResponseTableBuilder(BaseDocBuilder):
    """条款响应表 Builder（商务条款响应表 / 技术条款响应表）

    与 P2pResponseBuilder 的区别：
      - P2pResponse：逐条详细应答，支持段落和表格两种形式，内容较长
      - RequirementResponseTable：纯表格形式，对采购需求逐条简短回复

    表格结构：序号 | 招标要求/采购需求 | 投标人响应 | 备注（可选）

    数据流：
      Claude 步骤6 分析招标文件中的采购需求条款 → 生成响应内容
      → 写入 materials.json.requirement_response_table → build_instruction 透传
      → 本 builder 从 context["requirement_response_table"] 读取 → 生成 table_actions
    """

    doc_type = "requirement_response_table"
    writer_type = "table_form"
    required_fields = []
    optional_fields = ["company_name", "service_date"]

    _DEFAULT_RESPONSE = "完全响应，满足招标要求"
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
        response_data = context.get("requirement_response_table", {})

        block_id = block.get("block_id", "")
        block_title = block.get("title", "")

        paragraph_actions: list[dict[str, Any]] = []
        table_actions: list[dict[str, Any]] = []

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

        block_response = self._resolve_response_data(response_data, block_id)
        rows_data = block_response.get("rows", [])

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
                            field_name=f"req_response_{row_idx}",
                            value=response_value,
                        )
                    )

                if "note_col" in col_map:
                    note_value = row_data.get("note", self._DEFAULT_NOTE) if row_data else self._DEFAULT_NOTE
                    table_actions.append(
                        self._make_table_action(
                            table, row_idx, col_map["note_col"],
                            field_name=f"req_note_{row_idx}",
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

    def _resolve_response_data(self, response_data: dict, block_id: str) -> dict:
        sections = response_data.get("sections", {})
        if block_id and block_id in sections:
            return sections[block_id]
        if "rows" in response_data:
            return response_data
        return {}

    def _find_header_row(self, rows: list[list[str]]) -> int | None:
        for i, row in enumerate(rows):
            row_text = " ".join((cell or "") for cell in row)
            if any(kw in row_text for kw in ("序号", "编号", "条款号", "条款")):
                return i
        return 0 if rows else None

    def _iter_candidate_tables(self, block: dict, context: dict) -> list[dict]:
        tables = list(block.get("metadata", {}).get("tables", []))
        seen = {table.get("table_index") for table in tables}
        for table in context.get("template_tables", []):
            idx = table.get("table_index")
            if idx in seen:
                continue
            if self._is_response_table(table):
                tables.append(table)
                seen.add(idx)
        return tables

    def _is_response_table(self, table: dict) -> bool:
        rows = table.get("rows", [])
        if not rows:
            return False
        header = "".join(str(cell) for cell in rows[0])
        has_requirement = any(kw in header for kw in ("条款", "要求", "需求", "内容"))
        has_response = any(kw in header for kw in ("响应", "应答", "回复"))
        return has_requirement and has_response

    def _map_columns(self, header: list[str]) -> dict[str, int]:
        col_map: dict[str, int] = {}
        for i, cell in enumerate(header):
            cell_text = (cell or "").strip()
            if any(kw in cell_text for kw in ("响应", "应答", "回复", "投标人")):
                if "偏离" not in cell_text:
                    col_map.setdefault("response_col", i)
            elif any(kw in cell_text for kw in ("说明", "备注")):
                col_map.setdefault("note_col", i)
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
