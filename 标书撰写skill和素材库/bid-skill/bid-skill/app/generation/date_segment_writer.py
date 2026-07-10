from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class DateSegments:
    year: str | None = None
    month: str | None = None
    day: str | None = None


class DateSegmentWriter:
    def split(self, value: str | None) -> DateSegments:
        if not value:
            return DateSegments()
        normalized = value.replace("年", " ").replace("月", " ").replace("日", " ").strip()
        parts = [part for part in normalized.split() if part]
        if len(parts) >= 3:
            return DateSegments(year=parts[0], month=parts[1], day=parts[2])
        return DateSegments()
