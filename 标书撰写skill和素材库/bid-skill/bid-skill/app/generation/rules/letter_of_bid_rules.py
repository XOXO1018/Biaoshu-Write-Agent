from __future__ import annotations

from app.generation.rules.common_text_rules import compact_chinese_date, replace_many


def build_letter_statement(raw_text: str, *, company_name: str, authorized_representative_name: str, authorized_representative_title: str, project_name: str, bid_no: str) -> str:
    return replace_many(
        raw_text,
        [
            ("（投标人全称）", company_name),
            ("（授权代理人姓名）", authorized_representative_name),
            ("（授权代理人姓名", authorized_representative_name),
            ("（职位）", authorized_representative_title),
            ("（职位", authorized_representative_title),
            ("（招标项目名称、招标编号）", f"{project_name}（招标编号：{bid_no}）"),
            ("（项目名称、招标编号）", f"{project_name}（招标编号：{bid_no}）"),
        ],
    )


def normalize_letter_label_value(field_name: str, value: str | None) -> str | None:
    if field_name == "service_date":
        return compact_chinese_date(value)
    return value
