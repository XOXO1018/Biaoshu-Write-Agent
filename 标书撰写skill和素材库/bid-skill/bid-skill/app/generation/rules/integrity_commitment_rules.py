from __future__ import annotations

from app.generation.rules.common_text_rules import compact_chinese_date


def build_integrity_project_bid_text(raw_text: str, *, project_name: str, bid_no: str | None, package_text: str | None = None) -> str:
    value = raw_text or ""
    if "（项目名称、招标编号）" in value or "(项目名称、招标编号)" in value:
        if project_name:
            package_segment = ""
            if package_text:
                normalized_package = package_text.strip().strip("（）()").strip()
                if normalized_package:
                    package_segment = f"、{normalized_package}"
            bid_segment = f"（招标编号：{bid_no}）" if bid_no else ""
            replacement = f"{project_name}{package_segment}{bid_segment}"
        else:
            replacement = "【待人工确认】"
        value = value.replace("            （项目名称、招标编号）              ", replacement)
        value = value.replace("（项目名称、招标编号）", replacement)
        value = value.replace("(项目名称、招标编号)", replacement)
        value = value.replace(" 参与贵行", "参与贵行")
        value = value.replace("              投标", "投标")
    elif "（项目名称）" in value or "(项目名称)" in value:
        value = value.replace("（项目名称）", project_name or "【待人工确认】")
        value = value.replace("(项目名称)", project_name or "【待人工确认】")
        value = value.replace("（招标编号）", bid_no or "【待人工确认】")
        value = value.replace("(招标编号)", bid_no or "【待人工确认】")
    return normalize_integrity_text(value)


def normalize_integrity_text(value: str | None) -> str | None:
    if value in {"", None}:
        return value
    text = value
    if "http://" in text or "https://" in text:
        text = text.replace("二 、", "二、")
        text = text.replace("严 重", "严重")
        text = text.replace("（ ", "（")
        text = text.replace(" ）", "）")
        return text

    replacements = {
        "二 、": "二、",
        "四 、": "四、",
        "五 、": "五、",
        "严 格": "严格",
        "需 求": "需求",
        "严 重": "严重",
        "总公 司": "总公司",
        "本项 目": "本项目",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    return text


def should_normalize_integrity_body(raw_text: str) -> bool:
    if not raw_text:
        return False
    if raw_text.startswith(("投标人电子印章：", "法定代表人（签字", "日期：", "日期:")):
        return False
    return raw_text.startswith(("一", "二", "三", "四", "五", "六", "七", "八", "九", "若违背上述承诺"))


def normalize_integrity_label_value(field_name: str, value: str | None) -> str | None:
    if field_name == "service_date":
        return compact_chinese_date(value)
    return normalize_integrity_text(value)
