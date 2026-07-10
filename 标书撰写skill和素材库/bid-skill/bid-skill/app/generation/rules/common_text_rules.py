from __future__ import annotations


def compact_chinese_date(value: str | None) -> str | None:
    if value in {"", None}:
        return value
    if "年" in value and "月" in value and "日" in value:
        year = value.split("年")[0].strip()
        month = value.split("年")[1].split("月")[0].strip()
        day = value.split("月")[1].split("日")[0].strip()
        return f"{year}年{int(month)}月{int(day)}日"
    return value


def replace_many(value: str, replacements: list[tuple[str, str]]) -> str:
    result = value
    for old, new in replacements:
        result = result.replace(old, new)
    return result
