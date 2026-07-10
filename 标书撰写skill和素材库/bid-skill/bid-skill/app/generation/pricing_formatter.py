from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class PricingValue:
    amount: str | None = None          # 报价金额（数字字符串，已去逗号）
    amount_upper: str | None = None    # 金额大写（如"壹佰贰拾叁万肆仟伍佰陆拾柒元捌角玖分"）
    tax_rate: str | None = None        # 税率（如"6%"）
    unit_price: str | None = None      # 单价（当前未使用，预留）
    service_date: str | None = None    # 服务日期（格式化后的中文日期）


class PricingFormatter:
    # 阿拉伯数字 → 中文大写数字映射（用于金额大写转换）
    CN_DIGITS = {
        '0': '零', '1': '壹', '2': '贰', '3': '叁', '4': '肆',
        '5': '伍', '6': '陆', '7': '柒', '8': '捌', '9': '玖'
    }
    SMALL_UNITS = ['', '拾', '佰', '仟']       # 四位一组内的单位
    LARGE_UNITS = ['', '万', '亿']              # 组间单位

    def normalize_bid_no(self, value: str) -> str:
        return value.replace(" ", "").strip()

    def normalize_date(self, value: str) -> str:
        return value.replace("  ", " ").replace(" 年 ", "年").replace(" 月 ", "月").replace(" 日", "日").strip()

    def normalize_amount(self, value: str) -> str:
        return value.replace(",", "").strip()

    def normalize_tax_rate(self, value: str | None) -> str | None:
        if not value:
            return None
        return value.strip().replace("％", "%")

    def amount_to_upper(self, value: str | None) -> str | None:
        if not value or value.startswith("【"):
            return value
        normalized = self.normalize_amount(value)
        if not normalized or not normalized.replace('.', '').isdigit():
            return None
        integer_part, _, decimal_part = normalized.partition('.')
        integer_upper = self._integer_to_upper(integer_part)
        if not decimal_part:
            return integer_upper + '元整'
        jiao = decimal_part[:1]
        fen = decimal_part[1:2] if len(decimal_part) > 1 else ''
        suffix = ''
        if jiao and jiao != '0':
            suffix += self.CN_DIGITS[jiao] + '角'
        if fen and fen != '0':
            suffix += self.CN_DIGITS[fen] + '分'
        return integer_upper + '元' + (suffix or '整')

    def validate_amount_pair(self, amount: str | None, amount_upper: str | None, tax_rate: str | None = None) -> dict:
        generated_upper = self.amount_to_upper(amount)
        return {
            "amount": amount,
            "amount_upper": amount_upper,
            "generated_amount_upper": generated_upper,
            "tax_rate": self.normalize_tax_rate(tax_rate),
            "consistent": not amount or not amount_upper or generated_upper == amount_upper,
        }

    def validate_tax_triplet(self, amount_with_tax: str | None, amount_without_tax: str | None, tax_rate: str | None) -> dict:
        return {
            "amount_with_tax": amount_with_tax,
            "amount_without_tax": amount_without_tax,
            "tax_rate": self.normalize_tax_rate(tax_rate),
            "has_all_fields": bool(amount_with_tax and amount_without_tax and tax_rate),
        }

    def build(self, *, bid_no: str | None = None, service_date: str | None = None, amount: str | None = None, tax_rate: str | None = None) -> PricingValue:
        normalized_amount = self.normalize_amount(amount) if amount else None
        return PricingValue(
            amount=normalized_amount,
            amount_upper=self.amount_to_upper(normalized_amount),
            tax_rate=self.normalize_tax_rate(tax_rate),
            unit_price=None,
            service_date=self.normalize_date(service_date) if service_date else None,
        )

    def _integer_to_upper(self, value: str) -> str:
        if not value or value == '0':
            return '零'
        groups = []
        while value:
            groups.insert(0, value[-4:])
            value = value[:-4]
        rendered_groups = []
        for group_index, group in enumerate(groups):
            group_text = self._four_digit_group_to_upper(group)
            if group_text:
                rendered_groups.append(group_text + self.LARGE_UNITS[len(groups) - group_index - 1])
        result = ''.join(rendered_groups)
        return result.replace('零零', '零').rstrip('零') or '零'

    def _four_digit_group_to_upper(self, group: str) -> str:
        group = group.zfill(4)
        parts = []
        zero_flag = False
        for idx, char in enumerate(group):
            if char == '0':
                zero_flag = True
                continue
            if zero_flag and parts:
                parts.append('零')
            zero_flag = False
            unit = self.SMALL_UNITS[3 - idx]
            parts.append(self.CN_DIGITS[char] + unit)
        return ''.join(parts)
