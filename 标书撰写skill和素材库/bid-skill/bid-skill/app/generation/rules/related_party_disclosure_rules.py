from __future__ import annotations

from typing import Any


DISCLOSURE_MODE_CONSERVATIVE_NONE = "conservative_none"
DISCLOSURE_MODE_BLOCKED = "blocked"


def default_relation_value(disclosure_mode: str) -> str:
    if disclosure_mode == DISCLOSURE_MODE_CONSERVATIVE_NONE:
        return "无"
    return "【待人工确认】"


def is_relationship_matrix_table(table: dict[str, Any]) -> bool:
    rows = table.get("rows", [])
    if not rows:
        return False
    header = [str(cell or "").strip().replace(" ", "") for cell in rows[0]]
    header_text = "|".join(header)
    return "关联关系类型" in header_text and "关联单位名称" in header_text


def build_relationship_matrix_cells(table: dict[str, Any], *, disclosure_mode: str = DISCLOSURE_MODE_CONSERVATIVE_NONE) -> list[tuple[int, int, str]]:
    rows = table.get("rows", [])
    if len(rows) <= 1:
        return []

    relation_value = default_relation_value(disclosure_mode)
    cells: list[tuple[int, int, str]] = []
    for row_index, row in enumerate(rows[1:], start=1):
        relation_type = (row[1] or "").strip() if len(row) > 1 else ""
        relation_cell = (row[2] or "").strip() if len(row) > 2 else ""
        if not relation_type or len(row) <= 2 or relation_cell:
            continue
        cells.append((row_index, 2, relation_value))
        if len(row) > 3 and (row[3] or "").strip():
            cells.append((row_index, 3, relation_value))
        if len(row) > 4 and (row[4] or "").strip():
            cells.append((row_index, 4, relation_value))
    return cells


def looks_like_next_top_heading(text: str) -> bool:
    normalized = text.replace(" ", "")
    if not normalized:
        return False
    top_headings = (
        "十二、", "十三、", "十四、", "十五、", "十六、", "十七、", "十八、", "十九、", "二十、", "二十一、", "二十二、", "二十三、", "二十四、", "二十五、", "二十六、", "二十七、", "二十八、",
    )
    return normalized.startswith(top_headings)
