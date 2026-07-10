from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from openai import OpenAI

DEFAULT_MODEL = "deepseek-chat"
DEFAULT_BASE_URL = "https://api.deepseek.com"
MAX_WINDOW_SIZE = 400
OVERLAP_SIZE = 50

SYSTEM_PROMPT = """你是中文招投标文件结构分析专家。
任务：从段落列表中识别顶层章节标题（section heading）。

章节标题特征：
- 中文数字编号：一、 二、 十一、
- 阿拉伯数字编号：1、 2、 3.
- 章节标记：第一章 第1章
- 括号编号（仅顶层）：（一）（二）
- 已知文档标题：投标函、封面、授权委托书、报价单、资质证明材料、法定代表人身份证明、开标一览表等
- 通常较短（<30字）、独占一行

排除规则：
- 不标记子项（section 内部的小标题）
- 不标记签字行、声明行、盖章行
- 两个相邻标题之间至少有1个内容段落

输入格式：[段落序号] 段落文本
输出格式：仅输出 JSON 数组，不加任何解释。
[{"index": 段落序号, "title": "标题文本"}]
"""


class AIBlockSplitter:
    def __init__(self, model: str = DEFAULT_MODEL, base_url: str = DEFAULT_BASE_URL):
        self.model = model
        self.base_url = base_url

    def split(
        self,
        paragraphs: list,
        paragraph_order_map: dict[int, int],
        content_start_index: int | None,
    ) -> dict[str, Any] | None:
        filtered = [
            p for p in paragraphs
            if content_start_index is None or p.index >= content_start_index
        ]
        if not filtered:
            return None

        headings = self._detect_headings(filtered)
        if not self._validate(headings, filtered):
            return None

        return self._build_result(headings, filtered, paragraph_order_map)

    def _detect_headings(self, paragraphs: list) -> list[dict]:
        chunks = self._chunk_paragraphs(paragraphs)
        all_headings = []
        seen_indexes = set()

        for chunk in chunks:
            user_prompt = self._format_input(chunk)
            raw = self._call_llm(user_prompt)
            parsed = self._parse_response(raw)
            for h in parsed:
                if h["index"] not in seen_indexes:
                    all_headings.append(h)
                    seen_indexes.add(h["index"])

        all_headings.sort(key=lambda h: h["index"])
        return all_headings

    def _chunk_paragraphs(self, paragraphs: list) -> list[list]:
        if len(paragraphs) <= MAX_WINDOW_SIZE:
            return [paragraphs]
        chunks = []
        start = 0
        while start < len(paragraphs):
            end = min(start + MAX_WINDOW_SIZE, len(paragraphs))
            chunks.append(paragraphs[start:end])
            start = end - OVERLAP_SIZE
        return chunks

    def _format_input(self, paragraphs: list) -> str:
        lines = []
        for p in paragraphs:
            text = (p.raw_text or p.text).strip()
            if text:
                lines.append(f"[{p.index}] {text}")
        return "\n".join(lines)

    def _call_llm(self, user_prompt: str, retries: int = 3) -> str:
        api_key = os.environ.get("DEEPSEEK_API_KEY")
        if not api_key:
            return "[]"
        client = OpenAI(api_key=api_key, base_url=self.base_url)
        for attempt in range(retries):
            try:
                resp = client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                    temperature=0.1,
                )
                return resp.choices[0].message.content
            except Exception:
                if attempt == retries - 1:
                    return "[]"
                time.sleep(2 ** attempt)
        return "[]"

    def _parse_response(self, raw: str) -> list[dict]:
        raw = raw.strip()
        match = re.search(r"\[.*\]", raw, re.DOTALL)
        if not match:
            return []
        try:
            data = json.loads(match.group())
        except json.JSONDecodeError:
            return []
        if not isinstance(data, list):
            return []
        results = []
        for item in data:
            if isinstance(item, dict) and "index" in item and "title" in item:
                results.append({"index": item["index"], "title": str(item["title"])})
        return results

    def _validate(self, headings: list[dict], paragraphs: list) -> bool:
        if len(headings) < 3:
            return False
        valid_indexes = {p.index for p in paragraphs}
        for h in headings:
            if h["index"] not in valid_indexes:
                return False
        for i in range(len(headings) - 1):
            if headings[i]["index"] >= headings[i + 1]["index"]:
                return False
        return True

    def _build_result(
        self,
        headings: list[dict],
        paragraphs: list,
        paragraph_order_map: dict[int, int],
    ) -> dict[str, Any]:
        from app.generation.keyword_registry import build_doc_section_map

        doc_section_map = build_doc_section_map()
        heading_indexes = {h["index"] for h in headings}

        template_blocks = []
        template_paragraphs = []
        section_markers = []

        current_block = None
        current_section_id = None
        current_doc_section = None

        for p in paragraphs:
            raw_text = (p.raw_text or p.text).strip()
            if p.index in heading_indexes:
                current_section_id = f"section-{p.index}"
                current_doc_section = self._match_doc_section(raw_text, doc_section_map)
                current_block = {
                    "block_id": current_section_id,
                    "title": raw_text,
                    "block_type": "chapter",
                    "doc_section": current_doc_section or "generic_section",
                    "paragraph_indexes": [],
                    "start_order_index": paragraph_order_map.get(p.index),
                }
                template_blocks.append(current_block)
                section_markers.append({
                    "doc_section": current_doc_section or "generic_section",
                    "block_id": current_section_id,
                    "start_order_index": paragraph_order_map.get(p.index),
                })

            if current_block:
                current_block["paragraph_indexes"].append(p.index)

            template_paragraphs.append({
                "paragraph_index": p.index,
                "order_index": paragraph_order_map.get(p.index),
                "text": p.text,
                "raw_text": raw_text,
                "style": p.style,
                "chapter": p.chapter,
                "block_id": current_section_id or (current_block["block_id"] if current_block else None),
                "block_type": current_block["block_type"] if current_block else None,
                "doc_section": current_doc_section,
            })

        return {
            "template_blocks": template_blocks,
            "template_paragraphs": template_paragraphs,
            "section_markers": section_markers,
        }

    def _match_doc_section(self, text: str, doc_section_map: dict[str, str]) -> str | None:
        best, best_len = None, 0
        for keyword, doc_section in doc_section_map.items():
            if keyword in text and len(keyword) > best_len:
                best, best_len = doc_section, len(keyword)
        return best
