from __future__ import annotations

from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class P2pResponseBuilder(BaseDocBuilder):
    """点对点应答 Builder

    适配"《技术要求与服务内容》点对点应答"章节。
    该章节要求投标人对招标文件中的技术要求和服务内容逐条进行应答。

    典型结构：
      - 段落区：标题 + 说明文字 + 签章行
      - 表格区：序号 | 招标文件要求/技术要求 | 投标人响应/应答 | 备注

    数据流：
      Claude 步骤5 逐条分析招标技术要求 → 生成点对点应答
      → 写入 instruction.json.p2p_response → build_instruction 透传
      → 本 builder 从 context["p2p_response"] 读取 → 生成 table_actions + paragraph_actions
    """

    doc_type = "p2p_response"
    writer_type = "table_form"
    required_fields = []
    optional_fields = ["company_name", "service_date"]

    _DEFAULT_RESPONSE = "完全满足"

    def validate_context(self, context: dict) -> list[str]:
        errors: list[str] = []
        p2p_data = context.get("p2p_response")
        if p2p_data is None:
            errors.append("缺少 'p2p_response' 字段")
            return errors
        if not isinstance(p2p_data, dict):
            errors.append(f"'p2p_response' 应为 dict，实际为 {type(p2p_data).__name__}")
            return errors
        rows = p2p_data.get("rows")
        if rows is not None and not isinstance(rows, list):
            errors.append(f"'p2p_response.rows' 应为 list[dict]，实际为 {type(rows).__name__}")
        elif isinstance(rows, list):
            for i, row in enumerate(rows):
                if not isinstance(row, dict):
                    errors.append(f"p2p_response.rows[{i}] 应为 dict")
                    break
        return errors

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
        p2p_data = context.get("p2p_response", {})
        block_id = block.get("block_id", "")

        block_title = block.get("title", "")

        # 标记主 block：首次调用时将当前 block_id 写入 p2p_data
        if isinstance(p2p_data, dict) and "primary_block_id" not in p2p_data and "rows" in p2p_data:
            p2p_data["primary_block_id"] = block_id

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
        block_p2p = self._resolve_p2p_data(p2p_data, block_id)
        rows_data = block_p2p.get("rows", [])
        table_count_before = len(table_actions)

        for table in block.get("metadata", {}).get("tables", []):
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

                # 填充"投标人响应/应答"列
                if "response_col" in col_map:
                    response_value = row_data.get("response", self._DEFAULT_RESPONSE) if row_data else self._DEFAULT_RESPONSE
                    table_actions.append(
                        self._make_table_action(
                            table, row_idx, col_map["response_col"],
                            field_name=f"p2p_response_{row_idx}",
                            value=response_value,
                        )
                    )

                # 填充"备注/说明"列
                if "note_col" in col_map:
                    note_value = row_data.get("note", "/") if row_data else "/"
                    table_actions.append(
                        self._make_table_action(
                            table, row_idx, col_map["note_col"],
                            field_name=f"p2p_note_{row_idx}",
                            value=note_value,
                        )
                    )

        if rows_data and len(table_actions) == table_count_before:
            paragraph_actions.extend(
                self._build_paragraph_response_actions(block, rows_data)
            )

        covered_fields = list({a["field_name"] for a in paragraph_actions + table_actions})
        return self.make_result(
            render_plan={
                "table_actions": table_actions,
                "paragraph_actions": paragraph_actions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={
                "block_id": block_id,
                "title": block_title,
            },
        )

    # ────────────────── helpers ──────────────────

    def _resolve_p2p_data(self, p2p_data: dict, block_id: str) -> dict:
        """按 block_id 查找点对点应答数据。

        扁平结构（无 sections）时，仅主 block 可获取数据，
        防止多个被分类为 p2p_response 的 block 重复拿到全量 rows。
        """
        sections = p2p_data.get("sections", {})
        if block_id and block_id in sections:
            return sections[block_id]
        if not sections and "rows" in p2p_data:
            primary = p2p_data.get("primary_block_id")
            if primary is None or primary == block_id:
                return p2p_data
        return {}

    def _find_header_row(self, rows: list[list[str]]) -> int | None:
        for i, row in enumerate(rows):
            row_text = " ".join((cell or "") for cell in row).lower()
            if any(kw in row_text for kw in ("序号", "编号", "条款")):
                return i
        return 0 if rows else None

    def _map_columns(self, header: list[str]) -> dict[str, int]:
        col_map: dict[str, int] = {}
        for i, cell in enumerate(header):
            cell_text = (cell or "").strip()
            if any(kw in cell_text for kw in ("响应", "应答", "投标人")):
                col_map["response_col"] = i
            elif any(kw in cell_text for kw in ("备注", "说明")):
                col_map["note_col"] = i
        return col_map

    def _find_row_data(
        self, rows_data: list[dict], data_idx: int, seq_no: str
    ) -> dict | None:
        for rd in rows_data:
            if str(rd.get("seq", "")).strip() == seq_no:
                return rd
        if 0 <= data_idx < len(rows_data):
            return rows_data[data_idx]
        return None

    def _build_paragraph_response_actions(
        self, block: dict, rows_data: list[dict]
    ) -> list[dict[str, Any]]:
        paragraphs = block.get("metadata", {}).get("paragraphs", [])
        anchor = self._find_empty_anchor(paragraphs)
        if anchor is None:
            return []
        lines = []
        for row in rows_data:
            seq = str(row.get("seq") or "").strip()
            clause = str(row.get("clause_no") or "").strip()
            requirement = str(row.get("requirement") or "").strip()
            response = str(row.get("response") or self._DEFAULT_RESPONSE).strip()
            note = str(row.get("note") or "").strip()
            prefix = f"{seq}. " if seq else ""
            clause_text = f"（{clause}）" if clause else ""
            line = f"{prefix}{clause_text}{requirement}：{response}"
            if note and note != "/":
                line = f"{line}（{note}）"
            lines.append(line)
        return [{
            "anchor_id": f"p-{anchor['paragraph_index']}::p2p_response",
            "field_name": "p2p_response_content",
            "value": "\n".join(lines),
            "anchor_text": anchor.get("raw_text"),
            "target_type": "paragraph",
            "status": "ready",
            "reason": None,
            "metadata": {
                "paragraph_index": anchor.get("paragraph_index"),
                "block_type": anchor.get("block_type"),
                "render_mode": "fill_empty_region",
                "region_start": anchor.get("paragraph_index"),
                "region_end": anchor.get("paragraph_index") + len(lines) - 1,
                "routes": [f"p-{anchor['paragraph_index']}"],
                "field_route_count": 1,
            },
        }]

    def _find_empty_anchor(self, paragraphs: list[dict]) -> dict | None:
        after_note = False
        for paragraph in paragraphs:
            raw = (paragraph.get("raw_text") or "").strip()
            if raw.startswith("注"):
                after_note = True
                continue
            if after_note and not raw:
                return paragraph
        for paragraph in paragraphs:
            if not (paragraph.get("raw_text") or "").strip():
                return paragraph
        return paragraphs[-1] if paragraphs else None

    def _make_table_action(
        self,
        table: dict,
        row_index: int,
        col_index: int,
        *,
        field_name: str,
        value: str,
    ) -> dict:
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

    def _make_paragraph_action(
        self, paragraph: dict, *, field_name: str, value: str
    ) -> dict:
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
