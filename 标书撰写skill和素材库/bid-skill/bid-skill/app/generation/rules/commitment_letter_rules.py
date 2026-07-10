from __future__ import annotations

import re
from typing import Any

from app.generation.rules.common_text_rules import compact_chinese_date


# ---------------------------------------------------------------------------
# 1. 从招标文件 IR 提取需要出具承诺书的条目
# ---------------------------------------------------------------------------

_COMMITMENT_TRIGGER = re.compile(
    r"[（(]出具承诺书[）)]"
    r"|[（(]同时出具[^）)]*承诺书[）)]"
    r"|[（(]投标人须提供相关承诺[）)]"
    r"|[（(]提供相关承诺[）)]"
    r"|[（(]\s*投标人须提供相关材料及真实性承诺\s*[）)]"
    r"|出具承诺书[。.]"
    r"|出具承诺书\s*$"
)

_ITEM_NUMBER_PREFIX = re.compile(r"^[（(]\s*\d+\s*[）)]")


def extract_commitment_items(paragraphs: list[Any]) -> list[dict[str, Any]]:
    """从招标文件段落中提取所有标注了'出具承诺书/提供相关承诺'的条目。

    返回 list[{"source_index": int, "raw_text": str, "summary": str, "type": "single"|"group"}]
    """
    items: list[dict[str, Any]] = []
    seen_texts: set[str] = set()

    for i, p in enumerate(paragraphs):
        text = _get_text(p).strip()
        if not text:
            continue

        if not _COMMITMENT_TRIGGER.search(text):
            continue

        # 处理跨段落的情况：向上合并直到找到条目编号起始
        full_text = _merge_preceding_paragraphs(paragraphs, i)

        cleaned = _COMMITMENT_TRIGGER.sub("", full_text).strip().rstrip("。：:")

        # B 情况: 组标题（如"3.投标人不得存在以下情形（投标人须提供相关承诺）："）
        if _is_header_line(full_text):
            sub_items = _collect_sub_items(paragraphs, i + 1)
            if sub_items:
                items.append({
                    "source_index": i,
                    "raw_text": full_text,
                    "summary": cleaned,
                    "sub_items": sub_items,
                    "type": "group",
                })
                seen_texts.add(full_text)
                continue
            # 组标题但无直接子条目 → 收集为概括性承诺
            summarized = _summarize_group_header(paragraphs, i, cleaned)
            if summarized and summarized not in seen_texts:
                items.append({
                    "source_index": i,
                    "raw_text": full_text,
                    "summary": summarized,
                    "type": "single",
                })
                seen_texts.add(summarized)
                continue

        # 过滤掉大标题误抓（如"（九）其他要求"）
        if _is_section_heading(cleaned):
            continue

        # 过滤"提交材料"类组标题 — 这类不是独立承诺，真实性承诺由 [584] 类处理
        if re.match(r"^[（(]\s*[一二三四五六七八九十]+\s*[）)]", full_text) and "提交以下材料" in full_text:
            continue

        # "须对上述资料的真实性出具承诺书" → 简化为标准化承诺
        if "真实性" in cleaned and "出具承诺书" in full_text:
            standard = "我公司承诺所提交的全部投标材料及资料内容真实、完整、合法有效"
            if standard not in seen_texts:
                items.append({
                    "source_index": i,
                    "raw_text": full_text,
                    "summary": standard,
                    "type": "single",
                })
                seen_texts.add(standard)
            continue

        # A 情况: 单条承诺
        if cleaned and cleaned not in seen_texts:
            items.append({
                "source_index": i,
                "raw_text": full_text,
                "summary": _to_commitment_sentence(cleaned),
                "type": "single",
            })
            seen_texts.add(cleaned)

    return items


def _get_text(p: Any) -> str:
    if hasattr(p, "text"):
        return p.text or ""
    if isinstance(p, dict):
        return p.get("text") or p.get("raw_text") or ""
    return ""


def _merge_preceding_paragraphs(paragraphs: list[Any], trigger_index: int) -> str:
    """向上合并段落，直到找到以编号开头的段落。处理跨段落截断问题。"""
    trigger_text = _get_text(paragraphs[trigger_index]).strip()

    # 如果触发行自己以编号开头，无需合并
    if _ITEM_NUMBER_PREFIX.match(trigger_text):
        return trigger_text
    # 如果触发行以数字编号（如 "2.xxx"）开头
    if re.match(r"^\d+\.\s*", trigger_text):
        return trigger_text
    # 如果以大标题编号开头（如"（九）"），不合并
    if re.match(r"^[（(]\s*[一二三四五六七八九十]+\s*[）)]", trigger_text):
        return trigger_text

    # 向上查找编号起始行
    parts = [trigger_text]
    for j in range(trigger_index - 1, max(trigger_index - 10, -1), -1):
        prev_text = _get_text(paragraphs[j]).strip()
        if not prev_text:
            continue
        # 遇到另一个有触发器的条目就停
        if _COMMITMENT_TRIGGER.search(prev_text):
            break
        parts.insert(0, prev_text)
        if _ITEM_NUMBER_PREFIX.match(prev_text):
            break
        if re.match(r"^\d+\.\s*", prev_text):
            break
    return "".join(parts)


def _is_header_line(text: str) -> bool:
    """判断是否是组标题行（后续有子条目列表）"""
    # "提交材料"类不是承诺组标题
    if "提交以下材料" in text:
        return False
    clean = _COMMITMENT_TRIGGER.sub("", text).strip()
    # "以下情形/行为/材料" 类
    if "以下情形" in text or "以下行为" in text:
        return True
    # 大标题 + 带触发器（如 "（九）其他要求（投标人须提供相关承诺）"）
    if re.match(r"^[（(]\s*[一二三四五六七八九十]+\s*[）)]", text) and _COMMITMENT_TRIGGER.search(text):
        return True
    return False


def _is_section_heading(text: str) -> bool:
    """判断是否是大章节标题（应过滤掉）"""
    return bool(re.match(r"^[（(]\s*[一二三四五六七八九十]+\s*[）)]\s*[、]?\s*\S", text))


def _summarize_group_header(paragraphs: list[Any], index: int, cleaned_header: str) -> str:
    """将组标题（无直接子条目）概括为承诺句式。"""
    # 去掉大标题编号
    text = re.sub(r"^[（(]\s*[一二三四五六七八九十]+\s*[）)]\s*[、]?\s*", "", cleaned_header).strip()
    text = re.sub(r"^\d+\.\s*", "", text).strip()
    if not text:
        return ""
    return f'我公司严格遵守《技术要求与服务内容》中关于"{text}"的全部规定'


def _collect_sub_items(paragraphs: list[Any], start: int) -> list[str]:
    """从 start 开始收集子条目。

    只收集直接的 (1)(2)(3) 编号子条目。
    遇到 "数字.xxx" 类的同级标题或大标题时停止。
    """
    items: list[str] = []
    for j in range(start, min(start + 50, len(paragraphs))):
        text = _get_text(paragraphs[j]).strip()
        if not text:
            continue
        # 遇到新大标题就停止
        if re.match(r"^[（(]\s*[一二三四五六七八九十]+\s*[）)]", text):
            break
        # 遇到同级大编号 "数字.xxx" 就停（如 "3.投标人不得..."）
        if re.match(r"^\d+\.\s*[^\d]", text):
            break
        # 直接的编号子条目 (1) (2)
        if _ITEM_NUMBER_PREFIX.match(text):
            items.append(text)
        elif items:
            # 续行拼到上一个子条目
            items[-1] = items[-1] + text
    return items


# ---------------------------------------------------------------------------
# 2. 拼接承诺书正文
# ---------------------------------------------------------------------------

_CN_NUMBERS = [
    "一", "二", "三", "四", "五", "六", "七", "八", "九", "十",
    "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八", "十九", "二十",
    "二十一", "二十二", "二十三", "二十四", "二十五", "二十六", "二十七", "二十八", "二十九", "三十",
]


def build_commitment_body(
    items: list[dict[str, Any]],
    *,
    company_name: str,
    project_name: str,
    addressee: str = "",
) -> list[str]:
    """根据提取的承诺条目生成承诺书正文段落列表。"""
    paragraphs: list[str] = []

    paragraphs.append("承诺书")
    paragraphs.append("")

    if addressee:
        paragraphs.append(f"致：{addressee}")
    paragraphs.append("")

    paragraphs.append(
        f"{company_name}就参与贵行{project_name}投标，"
        f"根据《技术要求与服务内容》相关要求，特作如下承诺："
    )
    paragraphs.append("")

    clause_num = 0
    for item in items:
        if item.get("type") == "group":
            sub_items = item.get("sub_items", [])
            header_summary = item.get("summary", "")
            for sub in sub_items:
                clause_num += 1
                cn = _cn_num(clause_num)
                sentence = _sub_item_to_commitment(sub, header_summary)
                paragraphs.append(f"{cn}、{sentence}")
        else:
            clause_num += 1
            cn = _cn_num(clause_num)
            paragraphs.append(f"{cn}、{item['summary']}")

    paragraphs.append("")
    paragraphs.append("如有违反上述承诺，我公司愿承担相应法律责任。")

    return paragraphs


def _cn_num(n: int) -> str:
    if 1 <= n <= len(_CN_NUMBERS):
        return _CN_NUMBERS[n - 1]
    return str(n)


def _to_commitment_sentence(raw: str) -> str:
    """将招标文件中的要求描述转换为第一人称承诺语句。"""
    # 去掉条目编号前缀
    text = re.sub(r"^[（(]\s*\d+\s*[）)]\s*", "", raw).strip()
    # 去掉句末句号
    text = text.rstrip("。")

    # 已经是第一人称
    if text.startswith("我公司") or text.startswith("本公司"):
        return _normalize_third_person(text)

    # "供应商须保证：招标人在使用..." → "我公司保证：贵行在使用..."
    m = re.match(r"^(?:投标人|供应商)\s*(?:须|应|需)?\s*保证[：:]\s*", text)
    if m:
        text = text[m.end():]
        return f"我公司保证：{_normalize_third_person(text)}"

    # 主语是"投标人/供应商"开头 → 替换为"我公司"
    text = re.sub(r"^(?:投标人|供应商)\s*(?:须保证：?\s*)?", "", text)

    # 主语是"本次招标对评估机构" → 转为"我公司确认"
    if text.startswith("本次招标"):
        return f"我公司确认：{_normalize_third_person(text)}"

    return f"我公司{_normalize_third_person(text)}"


def _sub_item_to_commitment(sub_text: str, group_header: str) -> str:
    """将子条目转为承诺句式。"""
    text = re.sub(r"^[（(]\s*\d+\s*[）)]\s*", "", sub_text).strip().rstrip("。")

    if "不得存在" in group_header or "不得有" in group_header or "不存在" in group_header:
        return f"我公司不存在{_normalize_third_person(text)}"
    if "不得" in group_header:
        return f"我公司不存在{_normalize_third_person(text)}"
    return _to_commitment_sentence(sub_text)


def _normalize_third_person(text: str) -> str:
    """统一第三人称 '供应商/招标人' 表述"""
    text = text.replace("供应商", "我公司")
    text = text.replace("招标人", "贵行")
    return text


def normalize_commitment_label_value(field_name: str, value: str | None) -> str | None:
    if field_name == "service_date":
        return compact_chinese_date(value)
    return value
