from __future__ import annotations

from typing import Any

from app.generation.pricing_formatter import PricingFormatter


class FieldPackBuilder:
    """构建四组字段包，供不同 builder 使用。

    field_packs 结构：
      cover          - 封面页字段（项目名、编号、公司名）
      authorization  - 授权书字段（公司名、法人）
      qualification  - 资质相关字段（公司名、统一社会信用代码）
      pricing        - 报价相关字段（项目名、编号、日期、税率、金额、大写金额）
    """
    def build(self, basic_info: dict[str, Any], field_mapping: dict[str, Any]) -> dict[str, dict[str, Any]]:
        mapped = field_mapping.get("mapped_fields", {})
        sign_date = basic_info.get("sign_date") or {}
        pricing = PricingFormatter().build(
            bid_no=basic_info.get("bid_no"),
            service_date=sign_date.get("display_default"),
        )
        return {
            "cover": {
                "project_name": basic_info.get("project_name") or "【待人工确认】",
                "bid_no": basic_info.get("bid_no") or "【待人工确认】",
                "company_name": mapped.get("company_name") or "【待人工确认】",
            },
            "authorization": {
                "company_name": mapped.get("company_name") or "【待人工确认】",
                "legal_representative": mapped.get("legal_representative") or "【待人工确认】",
            },
            "qualification": {
                "company_name": mapped.get("company_name") or "【待人工确认】",
                "unified_social_credit_code": mapped.get("unified_social_credit_code") or "【待人工确认】",
            },
            "pricing": {
                "project_name": basic_info.get("project_name") or "【待人工确认】",
                "bid_no": basic_info.get("bid_no") or "【待人工确认】",
                "service_date": pricing.service_date or "【待人工确认】",
                "tax_rate": pricing.tax_rate or "【待填写】",
                "amount": pricing.amount or "【待填写】",
                "amount_upper": pricing.amount_upper or "【待填写】",
            },
        }
