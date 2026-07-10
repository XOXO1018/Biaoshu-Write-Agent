from __future__ import annotations

from pathlib import Path

from app.generation.rules.common_text_rules import compact_chinese_date, replace_many


def build_authorization_statement(
    raw_text: str,
    *,
    country_or_region: str,
    company_name: str,
    legal_representative_name: str,
    legal_representative_title: str,
    authorized_representative_name: str,
    authorized_representative_title: str,
    authorized_representative_id: str,
    project_name: str,
    bid_no: str,
) -> str:
    return replace_many(
        raw_text,
        [
            ("（ 国家或地区的名称）", country_or_region),
            ("（国家或地区的名称）", country_or_region),
            ("（公司名称）", company_name),
            ("（法 定 代 表 人 姓 名 、 职 务 ）", f"{legal_representative_name}、{legal_representative_title}"),
            ("（法定代表人姓名、职务）", f"{legal_representative_name}、{legal_representative_title}"),
            ("（单位 名称）", company_name),
            ("（单位名称）", company_name),
            ("（授权代理人 的姓名、职务）", f"{authorized_representative_name}、{authorized_representative_title}"),
            ("（授权代理人 的姓 名 、职 务）", f"{authorized_representative_name}、{authorized_representative_title}"),
            ("（被授权人的姓名、职务）", f"{authorized_representative_name}、{authorized_representative_title}"),
            ("（授权代 理 人 的姓 名 、职 务）", f"{authorized_representative_name}、{authorized_representative_title}"),
            ("（授权代理人的姓名、职务）", f"{authorized_representative_name}、{authorized_representative_title}"),
            ("（被授权 人 的姓 名、职务）", f"{authorized_representative_name}、{authorized_representative_title}"),
            ("（身  份证 号码：            ）", f"（身份证号码：{authorized_representative_id}）"),
            ("（身份证号码：            ）", f"（身份证号码：{authorized_representative_id}）"),
            ("（身份证号码： ）", f"（身份证号码：{authorized_representative_id}）"),
            ("（项目名称、招标编号）", f"{project_name}（招标编号：{bid_no}）"),
            ("（ 项目名称、招标编号）", f"{project_name}（招标编号：{bid_no}）"),
            ("（项目名称）", project_name),
        ],
    )


def build_authorization_effective_statement(service_date: str | None) -> str:
    compact = compact_chinese_date(service_date) or "【待人工确认】"
    return f"本授权书于 {compact} 签字生效，特此声明。"


def existing_identity_paths(attachments: dict, prefix: str) -> list[str]:
    front_key = f"{prefix}_id_front"
    back_key = f"{prefix}_id_back"
    return [path for path in [attachments.get(front_key), attachments.get(back_key)] if path and Path(path).exists()]
