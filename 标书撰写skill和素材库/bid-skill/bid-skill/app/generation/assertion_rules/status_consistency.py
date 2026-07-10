"""检查 status=ready 的 action 是否有非空 value。"""
from __future__ import annotations
from typing import Any
from app.generation.builder_assertions import BaseAssertionRule, AssertionViolation


class StatusConsistencyRule(BaseAssertionRule):
    name = "status_consistency"

    def check(self, *, render_plan: dict[str, Any], block: dict[str, Any], context: dict[str, Any]) -> list[AssertionViolation]:
        violations: list[AssertionViolation] = []

        all_actions = (
            render_plan.get("paragraph_actions", [])
            + render_plan.get("table_actions", [])
            + render_plan.get("image_insertions", [])
        )

        for action in all_actions:
            status = action.get("status", "")
            value = action.get("value")
            field_name = action.get("field_name", "")

            if status == "ready" and (value is None or value == ""):
                violations.append(AssertionViolation(
                    rule_name=self.name,
                    severity="error",
                    message=f"status=ready 但 value 为空 (field: {field_name})",
                    context={"field_name": field_name, "anchor_id": action.get("anchor_id")},
                ))

            if status == "ready" and isinstance(value, str) and "待人工确认" in value:
                violations.append(AssertionViolation(
                    rule_name=self.name,
                    severity="warning",
                    message=f"status=ready 但 value 含占位符 '待人工确认' (field: {field_name})",
                    context={"field_name": field_name, "value_preview": value[:60]},
                ))

        return violations
