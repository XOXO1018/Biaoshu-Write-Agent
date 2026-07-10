from __future__ import annotations

import re
from datetime import datetime, timedelta

from app.agents.base import AgentContext, BaseAgent
from app.agents.helpers import ExtractionHelpers


DATE_PATTERN = re.compile(r"20\d{2}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日")
URL_PATTERN = re.compile(r"https?://[^\s）)（(]+")
BID_NO_PATTERN = re.compile(r"HXTDZB\d+")


def _build_sign_date(deadline: str | None) -> dict[str, str] | None:
    if deadline in {None, ""}:
        return None
    matched = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", deadline)
    if not matched:
        return None
    base_date = datetime(
        year=int(matched.group(1)),
        month=int(matched.group(2)),
        day=int(matched.group(3)),
    ) - timedelta(days=1)
    return {
        "base_date": base_date.strftime("%Y-%m-%d"),
        "display_default": f"{base_date.year}年{base_date.month}月{base_date.day}日",
        "source": "deadline_minus_one_day",
    }


class BasicInfoAgent(BaseAgent):
    name = "basic-info-agent"

    def run(self, context: AgentContext) -> dict:
        document_ir = context.payload["document_ir"]
        announcement = ExtractionHelpers.chapter_window(document_ir, "招标公告")
        instruction = ExtractionHelpers.chapter_window(document_ir, "投标人须知")
        paragraphs = announcement.paragraphs or document_ir.paragraphs

        project_name_node = next(
            (
                paragraph
                for paragraph in paragraphs
                if "项目" in paragraph.text and "招标文件" not in paragraph.text and "招标公告" not in paragraph.text
                and "招标编号" not in paragraph.text and len(paragraph.text) >= 8
            ),
            None,
        )
        bid_no_node = next((paragraph for paragraph in paragraphs if BID_NO_PATTERN.search(paragraph.text)), None)
        deadline_node = ExtractionHelpers.find_first(document_ir.paragraphs, "投标截止时间")
        purchaser_node = ExtractionHelpers.find_first(document_ir.paragraphs, "招标人名称")
        platform_node = next(
            (
                paragraph
                for paragraph in document_ir.paragraphs
                if "电子招采中心" in paragraph.text and URL_PATTERN.search(paragraph.text)
            ),
            None,
        )
        package_node = next((p for p in paragraphs if "包件" in p.text), None)

        project_name = project_name_node.text.strip() if project_name_node else None
        bid_no = None
        if bid_no_node:
            matched = BID_NO_PATTERN.search(bid_no_node.text)
            bid_no = matched.group(0) if matched else bid_no_node.text

        deadline = None
        if deadline_node:
            matched = DATE_PATTERN.search(deadline_node.text)
            if matched:
                deadline_str = matched.group(0)
                parts = deadline_str.split("年")
                year = parts[0]
                rest = parts[1]
                month = rest.split("月")[0].strip().lstrip("0") or "0"
                day = rest.split("月")[1].split("日")[0].strip().lstrip("0") or "0"
                deadline = f"{year}年{month}月{day}日"
            else:
                deadline = deadline_node.text
        sign_date = _build_sign_date(deadline)

        purchaser = None
        if purchaser_node and "：" in purchaser_node.text:
            purchaser = purchaser_node.text.split("：", 1)[1].strip()

        platform_url = None
        if platform_node:
            matched = URL_PATTERN.search(platform_node.text)
            platform_url = matched.group(0) if matched else None

        evidences = []
        for node in (project_name_node, bid_no_node, deadline_node, purchaser_node, platform_node, package_node):
            if node:
                evidences.append(ExtractionHelpers.to_evidence(document_ir.source_path, node.chapter, node))

        return {
            "basic_info": {
                "project_name": project_name,
                "bid_no": bid_no,
                "deadline": deadline,
                "sign_date": sign_date,
                "purchaser": purchaser,
                "platform_url": platform_url,
                "package_text": package_node.text if package_node else None,
                "chapter_hint": instruction.chapter.title if instruction.chapter else None,
                "evidences": evidences,
            }
        }
