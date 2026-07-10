from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class FinancialReportBuilder(BaseDocBuilder):
    doc_type = "financial_report"
    writer_type = "paragraph_compose"
    required_fields = []
    optional_fields = ["financial_images", "financial_table"]

    def build(self, *, block: dict, mapped_fields: dict[str, str], field_packs: dict[str, dict[str, str]], context: dict):
        enterprise_profile = context.get("enterprise_profile", {})
        attachments = enterprise_profile.get("attachments", {})
        financial_metrics = enterprise_profile.get("financial_metrics", {})
        company_name = self.get_value(mapped_fields, "company_name")
        paragraph_actions = []
        table_actions = []
        image_insertions = []

        paragraphs = block.get("metadata", {}).get("paragraphs", [])
        tables = block.get("metadata", {}).get("tables", [])

        # 目录区 block 只有标题，不插入图片
        if len(paragraphs) <= 1:
            return self.make_result(
                render_plan={"paragraph_actions": [], "table_actions": [], "image_insertions": [], "covered_fields": []},
                covered_fields=[],
                metadata={"block_id": block.get("block_id"), "title": block.get("title"), "image_count": 0, "skipped": "toc_only"},
            )

        # Fill signature lines
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if raw_text.startswith("投标人电子印章") or raw_text.startswith("投标人（电子印章"):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="company_name", value=f"投标人电子印章：{company_name}"))
            elif raw_text.startswith("日期") and raw_text.endswith("："):
                service_date = self.get_value(context.get("basic_info", {}), "sign_date.display_default", default="【待人工确认】")
                paragraph_actions.append(self._label_value_action(paragraph, field_name="service_date", value=f"日期：{service_date}"))

        # Fill financial status table if present.
        financial_table = self._find_financial_table(tables, context)
        if financial_table:
            table_actions = self._build_financial_table_actions(financial_table, financial_metrics)

        # Insert financial report images by dynamic year keys (e.g. financial_report_2022_pages).
        # Fallback anchor: 找含 "财务" 关键字的段落作为整体锚点
        fallback_anchor = None
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if "财务" in raw_text and ("状况" in raw_text or "会计报表" in raw_text or "审计报告" in raw_text):
                fallback_anchor = paragraph
                break
        if not fallback_anchor and paragraphs:
            fallback_anchor = paragraphs[-1]

        for year_label, pages in self._collect_yearly_report_pages(attachments).items():
            existing = [p for p in pages if p and Path(p).exists()]
            if existing:
                anchor = None
                for paragraph in paragraphs:
                    raw_text = (paragraph.get("raw_text") or "").strip()
                    if f"{year_label}" in raw_text and "财务报告" in raw_text:
                        anchor = paragraph
                        break
                if not anchor:
                    anchor = fallback_anchor
                if anchor:
                    for img_index, img_path in enumerate(existing):
                        image_insertions.append(
                            self._image_insertion(anchor, f"financial_{year_label}_{img_index}", img_path, insert_after=True, image_width_inches=5.0, sort_key=img_index)
                        )

        covered_fields = list({a["field_name"] for a in paragraph_actions})
        if image_insertions:
            covered_fields.append("financial_images")
        if table_actions:
            covered_fields.append("financial_table")
        return self.make_result(
            render_plan={
                "paragraph_actions": paragraph_actions,
                "table_actions": table_actions,
                "image_insertions": image_insertions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={
                "block_id": block.get("block_id"),
                "title": block.get("title"),
                "image_count": len(image_insertions),
                "table_filled": bool(table_actions),
            },
        )

    def _collect_yearly_report_pages(self, attachments: dict[str, Any]) -> dict[str, list[str]]:
        year_pages: dict[str, list[str]] = {}
        for key, value in attachments.items():
            m = re.match(r"financial_report_(20\d{2})_pages$", str(key))
            if not m:
                continue
            if not isinstance(value, list):
                continue
            year_pages[m.group(1)] = value
        return dict(sorted(year_pages.items()))

    def _find_financial_table(self, block_tables: list[dict], context: dict[str, Any]) -> dict | None:
        for table in block_tables:
            if self._is_financial_table(table):
                return table
        for table in context.get("template_tables", []):
            if self._is_financial_table(table):
                return table
        return None

    def _is_financial_table(self, table: dict[str, Any]) -> bool:
        rows = table.get("rows", [])
        if len(rows) < 2:
            return False
        header_text = " ".join(str(cell or "") for cell in rows[0])
        # 财务表识别关键词：表头含资产/收入/利润相关词即视为财务状况表
        if not any(keyword in header_text for keyword in ("总资产", "资产总计", "资产总额", "营业收入", "营收", "净利润", "利润总额")):
            return False
        return any(self._extract_year_from_row(row) for row in rows[1:])

    def _build_financial_table_actions(self, table: dict[str, Any], financial_metrics: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        rows = table.get("rows", [])
        table_index = table.get("table_index")
        if table_index is None or len(rows) < 2:
            return []

        col_metric = self._detect_metric_columns(rows)
        if not col_metric:
            return []

        actions: list[dict[str, Any]] = []
        year_rows: list[tuple[int, str]] = []
        avg_rows: list[int] = []
        for row_index, row in enumerate(rows):
            if row_index == 0:
                continue
            year = self._extract_year_from_row(row)
            if year:
                year_rows.append((row_index, year))
                continue
            row_text = " ".join(str(cell or "") for cell in row)
            if "平均" in row_text or "均值" in row_text:
                avg_rows.append(row_index)

        for row_index, year in year_rows:
            year_data = financial_metrics.get(year, {}) if isinstance(financial_metrics, dict) else {}
            for col_index, metric_name in col_metric.items():
                value = year_data.get(metric_name)
                rendered = self._format_metric_value(value)
                actions.append(
                    self._table_action(
                        table=table,
                        row_index=row_index,
                        col_index=col_index,
                        field_name=f"{metric_name}_{year}",
                        value=rendered,
                        status="ready" if rendered != "【待人工确认】" else "blocked",
                        reason=None if rendered != "【待人工确认】" else f"缺少{year}年{metric_name}数据",
                    )
                )

        years_in_table = [year for _, year in year_rows]
        for row_index in avg_rows:
            for col_index, metric_name in col_metric.items():
                avg_value = self._calc_average(financial_metrics, years_in_table, metric_name)
                rendered = self._format_metric_value(avg_value)
                actions.append(
                    self._table_action(
                        table=table,
                        row_index=row_index,
                        col_index=col_index,
                        field_name=f"{metric_name}_avg",
                        value=rendered,
                        status="ready" if rendered != "【待人工确认】" else "blocked",
                        reason=None if rendered != "【待人工确认】" else f"缺少{metric_name}平均值数据",
                    )
                )

        return actions

    def _detect_metric_columns(self, rows: list[list[Any]]) -> dict[int, str]:
        header_rows = rows[:2]
        synonyms = {
            "total_assets": ("总资产", "资产总计", "资产总额"),
            "revenue": ("营业收入", "营收", "主营业务收入"),
            "net_profit": ("净利润", "利润总额"),
        }

        col_metric: dict[int, str] = {}
        max_cols = max((len(row) for row in header_rows), default=0)
        for col_index in range(max_cols):
            col_text = " ".join(
                str(row[col_index]).strip() for row in header_rows if col_index < len(row) and str(row[col_index]).strip()
            )
            if not col_text:
                continue
            for metric_name, words in synonyms.items():
                if any(word in col_text for word in words):
                    col_metric[col_index] = metric_name
                    break
        return col_metric

    def _extract_year_from_row(self, row: list[Any]) -> str | None:
        text = " ".join(str(cell or "") for cell in row)
        m = re.search(r"(20\d{2})\s*年", text)
        return m.group(1) if m else None

    def _calc_average(self, financial_metrics: dict[str, dict[str, Any]], years: list[str], metric_name: str) -> float | None:
        numbers: list[float] = []
        for year in years:
            value = financial_metrics.get(year, {}).get(metric_name) if isinstance(financial_metrics, dict) else None
            parsed = self._to_float(value)
            if parsed is not None:
                numbers.append(parsed)
        if not numbers:
            return None
        return sum(numbers) / len(numbers)

    def _format_metric_value(self, value: Any) -> str:
        parsed = self._to_float(value)
        if parsed is None:
            return "【待人工确认】"
        return f"{parsed:.2f}"

    def _to_float(self, value: Any) -> float | None:
        if value is None:
            return None
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value).strip()
        m = re.search(r"-?\d+(?:\.\d+)?", text)
        if not m:
            return None
        try:
            return float(m.group(0))
        except ValueError:
            return None

    def _table_action(
        self,
        *,
        table: dict[str, Any],
        row_index: int,
        col_index: int,
        field_name: str,
        value: str,
        status: str,
        reason: str | None,
    ) -> dict[str, Any]:
        rows = table.get("rows", [])
        anchor_text = rows[row_index][col_index] if row_index < len(rows) and col_index < len(rows[row_index]) else ""
        table_index = table.get("table_index")
        return {
            "anchor_id": f"t-{table_index}-{row_index}-{col_index}",
            "field_name": field_name,
            "value": value,
            "anchor_text": anchor_text,
            "target_type": "table_cell",
            "status": status,
            "reason": reason,
            "metadata": {
                "table_index": table_index,
                "row_index": row_index,
                "col_index": col_index,
                "routes": [f"t-{table_index}-{row_index}-{col_index}"],
                "field_route_count": 1,
            },
        }

