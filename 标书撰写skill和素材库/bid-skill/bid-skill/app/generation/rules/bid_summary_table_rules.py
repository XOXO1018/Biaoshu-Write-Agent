from __future__ import annotations


BID_SUMMARY_LABEL_MAP = {
    "商品房住宅评估服务费用单价（不含税）(元/件)": "residential_unit_price_no_tax",
    "商品房住宅评估服务费用单价 （含税）(元/件)": "residential_unit_price_tax_included",
    "商品房住宅外的其他房地产评估服务折扣率(含 税，非 OFF%)": "other_real_estate_discount_rate",
    "纯土地评估服务折扣率(含税，非 OFF%)": "land_discount_rate",
}


def bid_summary_table_field(label: str) -> str | None:
    return BID_SUMMARY_LABEL_MAP.get((label or "").strip())


def is_bid_summary_note(raw_text: str) -> bool:
    text = (raw_text or "").strip()
    return text.startswith("备注：") or text == "担责任。"
