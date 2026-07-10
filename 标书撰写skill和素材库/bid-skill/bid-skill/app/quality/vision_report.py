"""Vision 审核报告数据结构。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class VisionIssue:
    page_number: int
    issue_type: str  # blank_area | table_error | image_error | format_error | content_error | leak
    severity: str  # error | warning
    description: str
    location: str = ""


@dataclass(slots=True)
class VisionReport:
    total_pages: int
    reviewed_pages: int
    issues: list[VisionIssue] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(i.severity == "error" for i in self.issues)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "warning")

    @property
    def overall_grade(self) -> str:
        if self.error_count == 0 and self.warning_count == 0:
            return "pass"
        if self.error_count == 0:
            return "warning"
        return "fail"

    def summary(self) -> str:
        lines = [
            f"Vision 审核: {self.reviewed_pages}/{self.total_pages} 页已检查",
            f"  结果: {self.overall_grade.upper()} ({self.error_count} errors, {self.warning_count} warnings)",
        ]
        for issue in self.issues:
            prefix = "x" if issue.severity == "error" else "!"
            lines.append(f"  [{prefix}] P{issue.page_number} [{issue.issue_type}] {issue.description}")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_pages": self.total_pages,
            "reviewed_pages": self.reviewed_pages,
            "overall_grade": self.overall_grade,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "issues": [
                {
                    "page_number": i.page_number,
                    "issue_type": i.issue_type,
                    "severity": i.severity,
                    "description": i.description,
                    "location": i.location,
                }
                for i in self.issues
            ],
        }
