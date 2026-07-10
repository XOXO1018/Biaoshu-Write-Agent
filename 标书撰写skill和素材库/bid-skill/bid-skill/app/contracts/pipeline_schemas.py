"""管道输入 JSON 的 schema 验证 — 薄包装委托 SchemaLoader。

所有真正的类型/必填字段校验都在 app/contracts/schemas/*.schema.json 中定义。
本模块仅提供向后兼容的函数式 API，方便老调用方继续使用。
"""
from __future__ import annotations

from typing import Any

from app.contracts.schema_loader import SchemaLoader

# ---------------------------------------------------------------------------
# 标准键名常量 — 仍然单一来源，pre_pipeline_check.py 等模块从这里 import
# ---------------------------------------------------------------------------

ATTACHMENT_STANDARD_KEYS = frozenset({
    "company_license",
    "legal_representative_id_front",
    "legal_representative_id_back",
    "authorized_representative_id_front",
    "authorized_representative_id_back",
    "authorized_representative_signature",
    "authorized_representative_social_security_pages",
    "qualification_certificate_pages",
    "iso_certifications",
    "iso_certification_pages",
    "tax_credit_pages",
    "tax_credit_structured",
    "years_of_experience_pages",
    "financial_report_2023_pages",
    "financial_report_2024_pages",
    "team_cert_pages",
    "performance_contract_pages",
    "bid_bond_deposit_receipt",
    "bank_account_info",
    "bank_account_permit",
    "legal_representative_identity_pair",
    "authorized_representative_identity_pair",
    "branch_certificates",
    "credit_china_screenshot",
    "enterprise_credit_screenshot",
    "evaluation_report_samples",
    "social_security_pages",
})

CONTENT_OVERRIDE_MODES = frozenset({
    "content_compose",
    "text_replace",
    "docx_merge",
    "evidence_attach",
    "skip",
})


# ---------------------------------------------------------------------------
# 单项验证函数 — 委托 SchemaLoader
# ---------------------------------------------------------------------------

_loader = SchemaLoader()


def validate_basic_info(data: Any) -> list[str]:
    return _loader.validate(data, "basic_info")


def validate_requirements_spec(data: Any) -> list[str]:
    return _loader.validate(data, "requirements_spec")


def validate_search_config(data: Any) -> list[str]:
    return _loader.validate(data, "search_config")


def validate_materials(data: Any) -> list[str]:
    return _loader.validate(data, "materials")


def validate_content_overrides(data: Any) -> list[str]:
    return _loader.validate(data, "content_overrides")


# ---------------------------------------------------------------------------
# 统一入口 — 保留旧签名供 run_bid_pipeline.py 使用
# ---------------------------------------------------------------------------


def validate_pipeline_inputs(
    *,
    basic_info: dict | None = None,
    requirements_spec: dict | None = None,
    search_config: dict | None = None,
    materials: dict | None = None,
    content_overrides: list | None = None,
) -> list[str]:
    """验证所有管道输入，返回错误列表（空 = 全部通过）。"""
    errors: list[str] = []
    if basic_info is not None:
        errors.extend(validate_basic_info(basic_info))
    if requirements_spec is not None:
        errors.extend(validate_requirements_spec(requirements_spec))
    if search_config is not None:
        errors.extend(validate_search_config(search_config))
    if materials is not None:
        errors.extend(validate_materials(materials))
    if content_overrides is not None:
        errors.extend(validate_content_overrides(content_overrides))
    return errors
