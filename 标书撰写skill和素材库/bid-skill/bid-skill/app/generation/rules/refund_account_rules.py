from __future__ import annotations


def refund_account_table_field(label: str) -> str | None:
    normalized = (label or "").strip()
    if normalized.startswith("开户名称"):
        return "account_name"
    if normalized.startswith("开户银行"):
        return "bank_name"
    if normalized.startswith("账号"):
        return "bank_account"
    return None
