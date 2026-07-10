"""检查同一锚点是否被多个 action 重复覆盖。"""
from __future__ import annotations
from typing import Any
from app.generation.builder_assertions import BaseAssertionRule, AssertionViolation


class DuplicateAnchorRule(BaseAssertionRule):
    name = "duplicate_anchor"

    def check(self, *, render_plan: dict[str, Any], block: dict[str, Any], context: dict[str, Any]) -> list[AssertionViolation]:
        violations: list[AssertionViolation] = []
        seen: dict[str, str] = {}  # anchor_id → first field_name

        for action in render_plan.get("paragraph_actions", []):
            anchor_id = action.get("anchor_id", "")
            if not anchor_id:
                continue
            if anchor_id in seen:
                violations.append(AssertionViolation(
                    rule_name=self.name,
                    severity="warning",
                    message=f"锚点 '{anchor_id}' 被重复覆盖: 首次={seen[anchor_id]}, 当前={action.get('field_name')}",
                    context={"anchor_id": anchor_id, "first_field": seen[anchor_id], "current_field": action.get("field_name")},
                ))
            else:
                seen[anchor_id] = action.get("field_name", "")

        for action in render_plan.get("table_actions", []):
            meta = action.get("metadata", {})
            anchor_id = f"t-{meta.get('table_index')}-{meta.get('row_index')}-{meta.get('col_index')}"
            if anchor_id in seen:
                violations.append(AssertionViolation(
                    rule_name=self.name,
                    severity="warning",
                    message=f"表格单元格 '{anchor_id}' 被重复覆盖: 首次={seen[anchor_id]}, 当前={action.get('field_name')}",
                    context={"anchor_id": anchor_id},
                ))
            else:
                seen[anchor_id] = action.get("field_name", "")

        return violations
