from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class DocWriteResult:
    strategy: str
    actions: list[Any] = field(default_factory=list)
    covered_fields: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    insertions: list[dict[str, Any]] = field(default_factory=list)


class BaseDocWriter:
    writer_type = "content_filler_fallback"

    def write(self, *, render_plan: dict[str, Any], context: dict[str, Any]) -> DocWriteResult:
        raise NotImplementedError
