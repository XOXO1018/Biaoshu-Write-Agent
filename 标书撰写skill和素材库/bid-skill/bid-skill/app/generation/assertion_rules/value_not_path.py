"""检查非图片 action 的 value 是否意外包含文件路径。"""
from __future__ import annotations
import re
from typing import Any
from app.generation.builder_assertions import BaseAssertionRule, AssertionViolation


class ValueNotPathRule(BaseAssertionRule):
    name = "value_not_path"
    _PATH_RE = re.compile(
        r"[A-Z]:\\[^\s\"]{10,}|素材库[/\\][^\s\"]{5,}|\.(png|jpg|jpeg|bmp)$",
        re.IGNORECASE,
    )

    def check(self, *, render_plan: dict[str, Any], block: dict[str, Any], context: dict[str, Any]) -> list[AssertionViolation]:
        violations: list[AssertionViolation] = []

        for action in render_plan.get("paragraph_actions", []):
            if action.get("target_type") == "image_insertion":
                continue
            value = str(action.get("value", ""))
            if not value:
                continue
            if self._PATH_RE.search(value):
                violations.append(AssertionViolation(
                    rule_name=self.name,
                    severity="error",
                    message=f"文件路径泄露到文本字段: {value[:80]}",
                    context={"field_name": action.get("field_name"), "value_preview": value[:100]},
                ))

        for action in render_plan.get("table_actions", []):
            value = str(action.get("value", ""))
            if not value:
                continue
            if self._PATH_RE.search(value):
                violations.append(AssertionViolation(
                    rule_name=self.name,
                    severity="error",
                    message=f"文件路径泄露到表格字段: {value[:80]}",
                    context={"field_name": action.get("field_name"), "value_preview": value[:100]},
                ))

        return violations
