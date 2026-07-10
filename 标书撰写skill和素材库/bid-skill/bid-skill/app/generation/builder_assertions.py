"""Builder 断言框架 — 在 Builder.build() 产出 render_plan 后立即校验。

用法：
    runner = BuilderAssertionRunner()
    result = runner.check(render_plan=build_result.render_plan, block=block, context=context, doc_type="service_team")
    if result.has_errors:
        raise BuilderAssertionError(result)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class AssertionViolation:
    rule_name: str
    severity: str  # "error" | "warning"
    message: str
    context: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class AssertionResult:
    doc_type: str
    block_id: str | None = None
    violations: list[AssertionViolation] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(v.severity == "error" for v in self.violations)

    @property
    def has_warnings(self) -> bool:
        return any(v.severity == "warning" for v in self.violations)

    @property
    def error_count(self) -> int:
        return sum(1 for v in self.violations if v.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for v in self.violations if v.severity == "warning")

    def summary(self) -> str:
        lines = [f"[{self.doc_type}] block={self.block_id}: {self.error_count} errors, {self.warning_count} warnings"]
        for v in self.violations:
            prefix = "ERROR" if v.severity == "error" else "WARN"
            lines.append(f"  [{prefix}] {v.rule_name}: {v.message}")
        return "\n".join(lines)


class BaseAssertionRule:
    name: str = "base"

    def check(
        self,
        *,
        render_plan: dict[str, Any],
        block: dict[str, Any],
        context: dict[str, Any],
    ) -> list[AssertionViolation]:
        raise NotImplementedError


class BuilderAssertionRunner:
    def __init__(self, rules: list[BaseAssertionRule] | None = None):
        self._rules = rules if rules is not None else self._default_rules()

    def check(
        self,
        *,
        render_plan: dict[str, Any],
        block: dict[str, Any],
        context: dict[str, Any],
        doc_type: str = "",
    ) -> AssertionResult:
        violations: list[AssertionViolation] = []
        for rule in self._rules:
            violations.extend(
                rule.check(render_plan=render_plan, block=block, context=context)
            )
        return AssertionResult(
            doc_type=doc_type,
            block_id=block.get("block_id"),
            violations=violations,
        )

    @staticmethod
    def _default_rules() -> list[BaseAssertionRule]:
        from app.generation.assertion_rules.anchor_validity import AnchorValidityRule
        from app.generation.assertion_rules.table_bounds import TableBoundsRule
        from app.generation.assertion_rules.image_path_exists import ImagePathExistsRule
        from app.generation.assertion_rules.value_not_path import ValueNotPathRule
        from app.generation.assertion_rules.field_coverage import FieldCoverageRule
        from app.generation.assertion_rules.duplicate_anchor import DuplicateAnchorRule
        from app.generation.assertion_rules.status_consistency import StatusConsistencyRule
        return [
            AnchorValidityRule(),
            TableBoundsRule(),
            ImagePathExistsRule(),
            ValueNotPathRule(),
            FieldCoverageRule(),
            DuplicateAnchorRule(),
            StatusConsistencyRule(),
        ]


class BuilderAssertionError(Exception):
    def __init__(self, result: AssertionResult):
        self.result = result
        super().__init__(result.summary())
