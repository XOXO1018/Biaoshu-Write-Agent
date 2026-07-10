"""检查表格 action 的 row/col 是否在表格维度内。"""
from __future__ import annotations
from typing import Any
from app.generation.builder_assertions import BaseAssertionRule, AssertionViolation


class TableBoundsRule(BaseAssertionRule):
    name = "table_bounds"

    def check(self, *, render_plan: dict[str, Any], block: dict[str, Any], context: dict[str, Any]) -> list[AssertionViolation]:
        violations: list[AssertionViolation] = []
        # 兼容两种数据结构：block["metadata"]["tables"] 和 block["tables"]
        tables = block.get("metadata", {}).get("tables") or block.get("tables", [])
        table_dims: dict[int, tuple[int, int]] = {}
        for t in tables:
            tidx = t.get("table_index")
            if tidx is None:
                continue
            rows = t.get("rows", [])
            max_cols = max((len(r) for r in rows), default=0) if rows else 0
            table_dims[tidx] = (len(rows), max_cols)

        for action in render_plan.get("table_actions", []):
            meta = action.get("metadata", {})
            # 兼容两种数据结构：metadata 内嵌和 action 顶层
            tidx = meta.get("table_index") or action.get("table_index")
            ridx = meta.get("row_index") or action.get("row_index")
            cidx = meta.get("col_index") or action.get("col_index")

            if tidx is None:
                continue

            if table_dims and tidx not in table_dims:
                violations.append(AssertionViolation(
                    rule_name=self.name,
                    severity="error",
                    message=f"table_index {tidx} 不在 block 的表格列表中 (field: {action.get('field_name')})",
                    context={"table_index": tidx, "field_name": action.get("field_name")},
                ))
                continue

            if tidx in table_dims:
                max_rows, max_cols = table_dims[tidx]
                if ridx is not None and ridx >= max_rows:
                    violations.append(AssertionViolation(
                        rule_name=self.name,
                        severity="error",
                        message=f"row_index {ridx} >= 表格行数 {max_rows} (table {tidx}, field: {action.get('field_name')})",
                        context={"table_index": tidx, "row_index": ridx, "max_rows": max_rows},
                    ))
                if cidx is not None and cidx >= max_cols:
                    violations.append(AssertionViolation(
                        rule_name=self.name,
                        severity="error",
                        message=f"col_index {cidx} >= 表格列数 {max_cols} (table {tidx}, field: {action.get('field_name')})",
                        context={"table_index": tidx, "col_index": cidx, "max_cols": max_cols},
                    ))

        return violations
