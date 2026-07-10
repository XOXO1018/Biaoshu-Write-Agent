from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class EvidenceRef:
    source_path: str
    chapter: str | None = None
    heading: str | None = None
    paragraph_index: int | None = None
    table_index: int | None = None
    row_index: int | None = None
    col_index: int | None = None
    excerpt: str | None = None
    confidence: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class EvidenceBundle:
    items: list[EvidenceRef] = field(default_factory=list)

    def add(self, item: EvidenceRef) -> None:
        self.items.append(item)

    def extend(self, items: list[EvidenceRef]) -> None:
        self.items.extend(items)
