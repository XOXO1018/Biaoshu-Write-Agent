"""检查图片插入 action 的文件路径是否存在。"""
from __future__ import annotations
from pathlib import Path
from typing import Any
from app.generation.builder_assertions import BaseAssertionRule, AssertionViolation


class ImagePathExistsRule(BaseAssertionRule):
    name = "image_path_exists"

    def check(self, *, render_plan: dict[str, Any], block: dict[str, Any], context: dict[str, Any]) -> list[AssertionViolation]:
        violations: list[AssertionViolation] = []

        for action in render_plan.get("image_insertions", []):
            if action.get("status") != "ready":
                continue
            img_path = action.get("value", "")
            if not img_path:
                violations.append(AssertionViolation(
                    rule_name=self.name,
                    severity="error",
                    message=f"图片路径为空 (field: {action.get('field_name')})",
                    context={"field_name": action.get("field_name")},
                ))
                continue
            if not Path(img_path).exists():
                violations.append(AssertionViolation(
                    rule_name=self.name,
                    severity="error",
                    message=f"图片文件不存在: {img_path}",
                    context={"path": img_path, "field_name": action.get("field_name")},
                ))

        return violations
