from __future__ import annotations

from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder
from app.generation.rules.bid_cover_rules import resolve_cover_paragraph_value


class BidCoverBuilder(BaseDocBuilder):
    """投标文件封面生成器

    处理封面字段：
    - 项目名称
    - 项目编号
    - 投标人名称
    - 日期
    """
    doc_type = "bid_cover"
    writer_type = "paragraph_compose"
    required_fields = [
        "company_name",
        "project_name",
    ]
    optional_fields = ["bid_no", "service_date"]

    def build(self, *, block: dict[str, Any], mapped_fields: dict[str, str], field_packs: dict[str, dict[str, Any]], context: dict[str, Any]):
        enterprise_profile = context.get("enterprise_profile", {})
        basic_info = context.get("basic_info", {})

        company_name = self.get_value(mapped_fields, "company_name")
        project_name = self.get_value(mapped_fields, "project_name")
        bid_no = self.get_value(mapped_fields, "bid_no")
        service_date = self.get_value(basic_info, "sign_date.display_default")
        purchaser_name = self.get_value(basic_info, "purchaser") or self.get_value(basic_info, "purchaser_name")
        package_info = self.get_value(basic_info, "package_info")

        paragraph_actions = []
        for paragraph in block.get("metadata", {}).get("paragraphs", []):
            raw_text = (paragraph.get("raw_text") or "").strip()
            field_name, resolved_value, resolved_reason = resolve_cover_paragraph_value(
                raw_text,
                project_name=project_name,
                company_name=company_name,
                bid_no=bid_no,
                service_date=service_date,
                purchaser_name=purchaser_name,
                package_info=package_info,
            )
            if not field_name or resolved_value is None:
                continue
            if field_name == "bid_no" and (raw_text.startswith("项目编号：") or raw_text.startswith("招标编号：")):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="bid_no", value=resolved_value, status="missing" if bid_no is None else "ready", reason=resolved_reason))
            elif field_name == "company_name" and (raw_text.startswith("投标人：") or raw_text.startswith("投标人名称：")):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="company_name", value=resolved_value))
            elif field_name == "service_date" and (raw_text.startswith("日期：") or raw_text.startswith("日期:")):
                paragraph_actions.append(self._label_value_action(paragraph, field_name="service_date", value=resolved_value))
            elif raw_text.startswith(("投标人：", "投标人名称：", "项目编号：", "招标编号：", "日期：", "日期:")):
                continue
            else:
                paragraph_actions.append(
                    self._full_replace_action(
                        paragraph,
                        field_name=field_name,
                        value=resolved_value,
                        status="missing" if field_name == "bid_no" and bid_no is None else "ready",
                        reason=resolved_reason,
                    )
                )

        covered_fields = ["company_name", "project_name", "bid_no", "service_date"]
        return self.make_result(
            render_plan={
                "paragraph_actions": paragraph_actions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={"block_id": block.get("block_id"), "title": block.get("title")},
        )

    def _full_replace_action(self, paragraph: dict[str, Any], *, field_name: str, value: str, status: str = "ready", reason: str | None = None) -> dict[str, Any]:
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": status if value not in {"", None} else "missing",
            "reason": reason,
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

    def _label_value_action(self, paragraph: dict[str, Any], *, field_name: str, value: str, status: str = "ready", reason: str | None = None) -> dict[str, Any]:
        actual_status = status if value not in {"", None} else "missing"
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": actual_status,
            "reason": reason,
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_after_colon",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

    def _placeholder_replace_action(self, paragraph: dict[str, Any], *, field_name: str, replacements: list[tuple[str, str]], blocked: bool = False) -> dict[str, Any]:
        value = paragraph.get("raw_text") or ""
        for old, new in replacements:
            value = value.replace(old, new)
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": "blocked" if blocked else "ready",
            "reason": "封面复合占位仍有待确认字段" if blocked else None,
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

    def _replace_between_parentheses_action(self, paragraph: dict[str, Any], *, field_name: str, value: str, status: str = "ready", reason: str | None = None) -> dict[str, Any]:
        """替换中文括号内的内容，如（招标编号：   ）-> （招标编号：HXTDZB20261041）"""
        raw_text = paragraph.get("raw_text") or ""
        # 替换括号内的空白为实际值
        import re
        value_text = re.sub(r"[（(][^()：:]+[：:]\s*[）)]", lambda m: m.group(0).split(":")[0] + ":" + value + "）" if ":" in m.group(0) else m.group(0).split(":")[0] + ":" + value + ")", raw_text)
        # 简单替换：把括号内的空白替换为值
        if "（" in raw_text and "）" in raw_text:
            start = raw_text.find("（")
            end = raw_text.find("）")
            if start != -1 and end != -1 and start < end:
                inner = raw_text[start+1:end]
                value_text = raw_text[:start+1] + inner.strip() + value + raw_text[end:]

        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value_text,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": status if value not in {"", None} else "missing",
            "reason": reason,
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

    def _replace_after_xx_company_action(self, paragraph: dict[str, Any], *, field_name: str, value: str) -> dict[str, Any]:
        """替换 XX 公司后面的内容为实际投标人名称"""
        raw_text = paragraph.get("raw_text") or ""
        # 替换 XX 公司为实际公司名
        value_text = raw_text.replace("XX 公司", value).replace("XX 公司", value)
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value_text,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": "ready" if value not in {"", None} else "missing",
            "reason": None if value not in {"", None} else "投标人名称缺失",
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

    def _replace_date_placeholders_action(self, paragraph: dict[str, Any], *, field_name: str, date_value: str) -> dict[str, Any]:
        """替换日期占位符，如 年   月    日 -> 2026年3月4日"""
        raw_text = paragraph.get("raw_text") or ""

        if date_value and "年" in date_value and "月" in date_value and "日" in date_value:
            year_str = date_value.split("年")[0].strip()
            month_str = date_value.split("年")[1].split("月")[0].strip()
            day_str = date_value.split("月")[1].split("日")[0].strip()
            month_part = str(int(month_str))
            day_part = str(int(day_str))
            compact_date = f"{year_str}年{month_part}月{day_part}日"
            value_text = compact_date
        else:
            value_text = raw_text

        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value_text,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": "ready" if date_value else "missing",
            "reason": None if date_value else "日期字段缺失",
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

