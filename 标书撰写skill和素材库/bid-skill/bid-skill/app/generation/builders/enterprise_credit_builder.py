from __future__ import annotations

import re
from pathlib import Path

from app.generation.base_doc_builder import BaseDocBuilder


class EnterpriseCreditBuilder(BaseDocBuilder):
    doc_type = "enterprise_credit"
    writer_type = "paragraph_compose"
    required_fields = []
    optional_fields = ["credit_images"]

    def build(self, *, block: dict, mapped_fields: dict[str, str], field_packs: dict[str, dict[str, str]], context: dict):
        enterprise_profile = context.get("enterprise_profile", {})
        attachments = enterprise_profile.get("attachments", {})
        paragraph_actions = []
        table_actions = []
        image_insertions = []

        paragraphs = block.get("metadata", {}).get("paragraphs", [])

        # 目录区 block 只有标题，不插入图片
        if len(paragraphs) <= 1:
            return self.make_result(
                render_plan={
                    "paragraph_actions": [],
                    "table_actions": [],
                    "image_insertions": [],
                    "covered_fields": [],
                },
                covered_fields=[],
                metadata={"block_id": block.get("block_id"), "title": block.get("title"), "image_count": 0, "skipped": "toc_only"},
            )

        all_images = self._collect_credit_images(attachments)
        images_by_year = self._group_by_year(all_images)

        # --- 填写企业信誉列表表格 ---
        credit_table = self._find_credit_table(block, context)
        if credit_table:
            table_actions = self._build_table_actions(credit_table, images_by_year)

        # --- 在示例段落后按年份插入截图 ---
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if "示例" not in raw_text:
                continue
            m = re.search(r"(\d{4})\s*纳税信用等级", raw_text)
            if not m:
                continue
            year = m.group(1)
            year_images = images_by_year.get(year, [])
            for img_index, img_path in enumerate(year_images):
                image_insertions.append(
                    self._image_insertion(paragraph, f"credit_{year}_{img_index}", img_path, insert_after=True, image_width_inches=5.0, sort_key=img_index)
                )

        covered_fields = []
        if image_insertions:
            covered_fields.append("credit_images")
        if table_actions:
            covered_fields.append("credit_table")
        return self.make_result(
            render_plan={
                "paragraph_actions": paragraph_actions,
                "table_actions": table_actions,
                "image_insertions": image_insertions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={"block_id": block.get("block_id"), "title": block.get("title"), "image_count": len(image_insertions), "table_filled": bool(table_actions)},
        )

    def _collect_credit_images(self, attachments: dict) -> list[tuple[str, str]]:
        pages = attachments.get("tax_credit_pages", [])
        return [(Path(p).stem, p) for p in pages if p and Path(p).exists()]

    def _group_by_year(self, images: list[tuple[str, str]]) -> dict[str, list[str]]:
        """按文件名中的年份分组，优先使用全年纳税证明（文件名最短/最简洁的）。"""
        by_year: dict[str, list[str]] = {}
        for name, path in images:
            m = re.search(r"(\d{4})年", name)
            if not m:
                continue
            by_year.setdefault(m.group(1), []).append(path)
        for year in by_year:
            by_year[year].sort(key=lambda p: len(Path(p).stem))
        return by_year

    def _find_credit_table(self, block: dict, context: dict) -> dict | None:
        """从 block 内的 tables 或 context 的 template_tables 中找到企业信誉列表表格。"""
        # 先在 block 自身的 tables 中找
        for table in block.get("metadata", {}).get("tables", []):
            if self._is_credit_table(table):
                return table
        # block 内没有，从 context 的 template_tables 中按表头特征找
        for table in context.get("template_tables", []):
            if self._is_credit_table(table):
                return table
        return None

    def _is_credit_table(self, table: dict) -> bool:
        rows = table.get("rows", [])
        if not rows:
            return False
        header = rows[0]
        return "纳税信用等级" in header and "年度" in header

    def _build_table_actions(self, table: dict, images_by_year: dict[str, list[str]]) -> list[dict]:
        """填写企业信誉列表表格：纳税信用等级和证明渠道。"""
        actions = []
        rows = table.get("rows", [])
        table_index = table.get("table_index")
        # 找到列索引
        header = rows[0] if rows else []
        grade_col = next((i for i, h in enumerate(header) if "纳税信用等级" in h), None)
        channel_col = next((i for i, h in enumerate(header) if "证明渠道" in h), None)

        for row_index in range(1, len(rows)):
            row = rows[row_index]
            year_text = row[1] if len(row) > 1 else ""
            m = re.search(r"(\d{4})", year_text)
            year = m.group(1) if m else None
            has_images = year and year in images_by_year and len(images_by_year[year]) > 0

            if grade_col is not None:
                grade_value = "A" if has_images else "【待人工确认】"
                grade_status = "ready" if has_images else "blocked"
                actions.append({
                    "anchor_id": f"t-{table_index}-{row_index}-{grade_col}",
                    "field_name": f"tax_credit_grade_{year}",
                    "value": grade_value,
                    "anchor_text": row[grade_col],
                    "target_type": "table_cell",
                    "status": grade_status,
                    "reason": None if has_images else "缺少纳税信用等级信息",
                    "metadata": {
                        "table_index": table_index,
                        "row_index": row_index,
                        "col_index": grade_col,
                        "routes": [f"t-{table_index}-{row_index}-{grade_col}"],
                        "field_route_count": 1,
                    },
                })
            if channel_col is not None:
                channel_value = "电子税务局网站查询截图" if has_images else "【待人工确认】"
                channel_status = "ready" if has_images else "blocked"
                actions.append({
                    "anchor_id": f"t-{table_index}-{row_index}-{channel_col}",
                    "field_name": f"tax_credit_channel_{year}",
                    "value": channel_value,
                    "anchor_text": row[channel_col],
                    "target_type": "table_cell",
                    "status": channel_status,
                    "reason": None if has_images else "缺少证明渠道信息",
                    "metadata": {
                        "table_index": table_index,
                        "row_index": row_index,
                        "col_index": channel_col,
                        "routes": [f"t-{table_index}-{row_index}-{channel_col}"],
                        "field_route_count": 1,
                    },
                })
        return actions
