from __future__ import annotations

import re

from app.generation.rules.common_text_rules import compact_chinese_date, replace_many


def resolve_cover_paragraph_value(
    raw_text: str,
    *,
    project_name: str,
    company_name: str,
    bid_no: str | None,
    service_date: str | None,
    purchaser_name: str | None = None,
    package_info: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    """解析封面段落，识别并替换占位符

    支持的占位符格式：
    1. 中文括号格式：（招标项目名称）、（投标人名称）、（投标人全称）
    2. XX 格式：XX 项目、XX 公司、XX 分行、招标编号：XX
    3. 日期格式：20XX 年 XX 月、年 月 日
    4. 标签+值格式：投标人：、项目编号：、招标编号：、日期：

    参数：
      purchaser_name: 采购人名称（如"中国农业银行股份有限公司河南省分行"），用于替换 XX 分行
      package_info: 包件信息（如"包件 1：房地产评估"），用于替换 包件 X：XX
    """
    text = (raw_text or "").strip()
    if not text:
        return None, None, None

    # ── 中文括号格式：（招标项目名称）、（项目名称） ──
    if "（招标项目名称）" in text or "（项目名称）" in text:
        return "project_name", replace_many(text, [("（招标项目名称）", project_name), ("（项目名称）", project_name)]), None

    if "（招标项目编号）" in text or "（项目编号）" in text:
        value = bid_no or "【待人工确认】"
        return "bid_no", replace_many(text, [("（招标项目编号）", value), ("（项目编号）", value)]), ("招标文件未提供项目编号" if bid_no is None else None)

    if "（招标编号：" in text:
        value = bid_no or "【待人工确认】"
        prefix = text.split("：", 1)[0]
        return "bid_no", f"{prefix}：{value}）", ("招标文件未提供项目编号" if bid_no is None else None)

    if "（投标人名称）" in text or "（投标人全称）" in text:
        return "company_name", replace_many(text, [("（投标人名称）", company_name), ("（投标人全称）", company_name)]), None

    # ── XX 格式：XX 公司（公章）→ 公司名称（公章） ──
    if "XX 公司" in text or "XX公司" in text:
        return "company_name", text.replace("XX 公司", company_name).replace("XX公司", company_name), None

    # ── XX 格式：中国农业银行（XX 分行）→ 替换为采购人名称 ──
    if re.search(r"[（(]?\s*XX\s*分行\s*[）)]?", text):
        if purchaser_name:
            # 直接替换整段为采购人名称
            value = re.sub(r"[（(]?\s*XX\s*分行\s*[）)]?", "", text).strip()
            if not value:
                value = purchaser_name
            else:
                value = re.sub(r"XX\s*分行", purchaser_name, text)
            return "purchaser_name", value, None
        return "purchaser_name", text, "采购人名称未提供，XX 分行占位符未替换"

    # ── XX 格式：XX 项目 → 项目名称 ──
    if re.match(r"^XX\s*项目$", text):
        return "project_name", project_name, None

    # ── XX 格式：包件 X：XX（如有）→ 包件信息 ──
    if re.match(r"^包件\s*X[：:].*", text):
        if package_info:
            return "package_info", package_info, None
        # 如果没有包件信息，标记为可选跳过
        return "package_info", "", "招标文件无包件信息，跳过"

    # ── XX 格式：（第 X 册，如有）→ 条件跳过 ──
    if re.match(r"^[（(]第\s*X\s*册.*[）)]$", text):
        return "volume_info", "", "无分册信息，跳过"

    # ── XX 格式：招标编号：XX → 招标编号值 ──
    # （注意与下面的"标签+值"格式区分：这里 XX 是占位符，不是空白）
    if re.match(r"^招标编号[：:]\s*XX\s*$", text):
        value = bid_no or "【待人工确认】"
        return "bid_no", value, ("招标文件未提供项目编号" if bid_no is None else None)

    # ── 日期格式：20XX 年 XX 月 → 实际日期 ──
    if re.match(r"^20XX\s*年\s*XX\s*月$", text):
        compact = compact_chinese_date(service_date)
        if compact:
            return "service_date", compact, None
        return "service_date", text, "日期字段缺失"

    # ── 日期格式：年 月 日 ──
    if "年" in text and "月" in text and "日" in text and len(text) < 20:
        compact = compact_chinese_date(service_date)
        return "service_date", compact, None

    # ── 标签+值格式 ──
    if text.startswith("日期：") or text.startswith("日期:"):
        return "service_date", compact_chinese_date(service_date), None

    if text.startswith("投标人：") or text.startswith("投标人名称："):
        return "company_name", company_name, None

    if text.startswith("项目编号：") or text.startswith("招标编号："):
        return "bid_no", bid_no, ("招标文件未提供项目编号" if bid_no is None else None)

    return None, None, None
