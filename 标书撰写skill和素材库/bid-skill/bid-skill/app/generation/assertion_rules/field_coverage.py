"""检查 required_fields 是否全部被 covered_fields 覆盖。"""
from __future__ import annotations
from typing import Any
from app.generation.builder_assertions import BaseAssertionRule, AssertionViolation


class FieldCoverageRule(BaseAssertionRule):
    name = "field_coverage"

    def check(self, *, render_plan: dict[str, Any], block: dict[str, Any], context: dict[str, Any]) -> list[AssertionViolation]:
        violations: list[AssertionViolation] = []
        # 兼容两种数据结构：render_plan 和 context
        covered = set(render_plan.get("covered_fields", []) or context.get("covered_fields", []))
        required = set(render_plan.get("required_fields", []) or context.get("required_fields", []))

        missing = required - covered
        for f in sorted(missing):
            violations.append(AssertionViolation(
                rule_name=self.name,
                severity="warning",
                message=f"必填字段 '{f}' 未被覆盖",
                context={"field": f},
            ))

        all_actions = (
            render_plan.get("paragraph_actions", [])
            + render_plan.get("table_actions", [])
            + render_plan.get("image_insertions", [])
        )
        if not all_actions and required:
            violations.append(AssertionViolation(
                rule_name=self.name,
                severity="error",
                message="Builder 产出 0 个 action，但有必填字段要求",
                context={"required_fields": sorted(required)},
            ))

        return violations
