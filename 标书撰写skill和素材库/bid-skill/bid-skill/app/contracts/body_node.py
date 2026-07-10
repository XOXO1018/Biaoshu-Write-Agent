from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class BodyNode:
    node_type: str
    order_index: int
    paragraph_index: int | None = None
    table_index: int | None = None
    chapter: str | None = None
    text: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
