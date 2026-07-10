"""检查 paragraph_index 是否在 block 的段落范围内。"""
from __future__ import annotations
from typing import Any
from app.generation.builder_assertions import BaseAssertionRule, AssertionViolation


class AnchorValidityRule(BaseAssertionRule):
    name = "anchor_validity"

    def check(self, *, render_plan: dict[str, Any], block: dict[str, Any], context: dict[str, Any]) -> list[AssertionViolation]:
        violations: list[AssertionViolation] = []
        paragraphs = block.get("metadata", {}).get("paragraphs", [])
        valid_indexes = {p["paragraph_index"] for p in paragraphs if "paragraph_index" in p}

        if not valid_indexes:
            return violations

        for action in render_plan.get("paragraph_actions", []):
            pidx = action.get("metadata", {}).get("paragraph_index")
            if pidx is not None and pidx not in valid_indexes:
                violations.append(AssertionViolation(
                    rule_name=self.name,
                    severity="error",
                    message=f"paragraph_index {pidx} 不在 block 段落范围内 (field: {action.get('field_name')})",
                    context={"paragraph_index": pidx, "field_name": action.get("field_name")},
                ))

        for action in render_plan.get("image_insertions", []):
            pidx = action.get("metadata", {}).get("paragraph_index")
            if pidx is not None and pidx not in valid_indexes:
                violations.append(AssertionViolation(
                    rule_name=self.name,
                    severity="error",
                    message=f"图片锚点 paragraph_index {pidx} 不在 block 段落范围内 (field: {action.get('field_name')})",
                    context={"paragraph_index": pidx, "field_name": action.get("field_name")},
                ))

        return violations
