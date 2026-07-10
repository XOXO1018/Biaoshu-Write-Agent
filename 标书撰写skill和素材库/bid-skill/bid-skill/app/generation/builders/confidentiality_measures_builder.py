from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class ConfidentialityMeasuresBuilder(BaseDocBuilder):
    """保密措施 Builder

    适配"服务及保密措施"、"保密措施"等章节。

    数据流：
      Claude 步骤5 根据招标要求撰写保密措施内容
      → 写入 instruction.json.confidentiality_measures → build_instruction 透传
      → 本 builder 从 context["confidentiality_measures"] 读取 → 生成 paragraph_actions
    """

    doc_type = "confidentiality_measures"
    writer_type = "paragraph_compose"
    required_fields = []
    optional_fields = ["confidentiality_content", "company_name", "service_date"]

    _TITLE_PREFIX_RE = re.compile(
        r"^[一二三四五六七八九十百千\d]+[、.．]\s*"
    )

    def build(
        self,
        *,
        block: dict[str, Any],
        mapped_fields: dict[str, str],
        field_packs: dict[str, dict[str, Any]],
        context: dict[str, Any],
    ):
        data = context.get("confidentiality_measures", {})
        basic_info = context.get("basic_info", {})
        company_name = self.get_value(mapped_fields, "company_name")

        block_id = block.get("block_id", "")
        block_title = block.get("title", "")
        title_keyword = self._TITLE_PREFIX_RE.sub("", block_title).strip()
        content_field = f"{title_keyword}_content" if title_keyword else "confidentiality_content"

        paragraph_actions: list[dict[str, Any]] = []
        image_insertions: list[dict[str, Any]] = []
        paragraphs = block.get("metadata", {}).get("paragraphs", [])

        # ── 1. 判断是正文区还是目录区 ──
        has_signoff = any(
            (p.get("raw_text") or "").strip().startswith("投标人电子印章")
            or (p.get("raw_text") or "").strip().startswith("投标人（电子印章")
            for p in paragraphs
        )
        has_empty_region = self._find_empty_region(paragraphs)[0] is not None
        has_content_hint = any(
            (p.get("raw_text") or "").strip().startswith("注")
            and ("保密" in (p.get("raw_text") or "") or "内容" in (p.get("raw_text") or ""))
            for p in paragraphs
        )
        is_content_block = has_signoff or has_content_hint

        # ── 2. 签章行处理 ──
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if raw_text.startswith("投标人电子印章") or raw_text.startswith("投标人（电子印章"):
                paragraph_actions.append(
                    self._paragraph_action(
                        paragraph,
                        field_name="company_name",
                        value=f"投标人电子印章：{company_name}",
                    )
                )
            elif raw_text.startswith("日期") and (
                raw_text.endswith("：") or raw_text.endswith(":")
            ):
                service_date = self.get_value(
                    basic_info,
                    "sign_date.display_default",
                    default="【待人工确认】",
                )
                paragraph_actions.append(
                    self._paragraph_action(
                        paragraph,
                        field_name="service_date",
                        value=f"日期：{service_date}",
                    )
                )

        # ── 3. 非正文区直接返回 ──
        if not is_content_block:
            covered_fields = list({a["field_name"] for a in paragraph_actions})
            return self.make_result(
                render_plan={
                    "paragraph_actions": paragraph_actions,
                    "image_insertions": image_insertions,
                    "covered_fields": covered_fields,
                },
                covered_fields=covered_fields,
                metadata={"block_id": block_id, "title": block_title, "mode": "toc_skip"},
            )

        # ── 4. 找标题段落作为内容插入锚点 ──
        title_paragraph = self._find_title_paragraph(paragraphs, title_keyword)
        if not title_paragraph:
            covered_fields = list({a["field_name"] for a in paragraph_actions})
            return self.make_result(
                render_plan={
                    "paragraph_actions": paragraph_actions,
                    "image_insertions": image_insertions,
                    "covered_fields": covered_fields,
                },
                covered_fields=covered_fields,
                metadata={"block_id": block_id, "title": block_title, "mode": "no_anchor"},
            )

        # ── 5. 解析内容 ──
        payload = self._resolve_payload(data, block_id)

        # ── 6. 优先 docx 合并模式 ──
        mode = "empty"
        docx_path = payload.get("source_docx", "")
        if docx_path and Path(docx_path).exists():
            paragraph_actions.append({
                "anchor_id": f"p-{title_paragraph['paragraph_index']}::docx_merge",
                "field_name": content_field,
                "value": docx_path,
                "anchor_text": title_paragraph.get("raw_text"),
                "target_type": "paragraph",
                "status": "ready",
                "reason": None,
                "metadata": {
                    "paragraph_index": title_paragraph["paragraph_index"],
                    "block_type": "confidentiality_body",
                    "render_mode": "docx_merge",
                    "routes": [f"p-{title_paragraph['paragraph_index']}"],
                    "field_route_count": 1,
                },
            })
            mode = "docx_merge"
        else:
            # ── 7. 文本模式 ──
            content_lines = self._resolve_content(payload)
            empty_start, empty_end = self._find_empty_region(paragraphs)
            if content_lines and empty_start is not None:
                paragraph_actions.append({
                    "anchor_id": f"p-{paragraphs[empty_start]['paragraph_index']}",
                    "field_name": content_field,
                    "value": "\n".join(content_lines),
                    "anchor_text": "",
                    "target_type": "paragraph",
                    "status": "ready",
                    "reason": None,
                    "metadata": {
                        "paragraph_index": paragraphs[empty_start]["paragraph_index"],
                        "block_type": "confidentiality_body",
                        "render_mode": "fill_empty_region",
                        "region_start": paragraphs[empty_start]["paragraph_index"],
                        "region_end": paragraphs[empty_end]["paragraph_index"],
                        "routes": [f"p-{paragraphs[empty_start]['paragraph_index']}"],
                        "field_route_count": 1,
                    },
                })
                mode = "text"

        covered_fields = list({a["field_name"] for a in paragraph_actions})
        if content_field not in covered_fields:
            covered_fields.append(content_field)

        return self.make_result(
            render_plan={
                "paragraph_actions": paragraph_actions,
                "image_insertions": image_insertions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={"block_id": block_id, "title": block_title, "title_keyword": title_keyword, "mode": mode},
        )

    # ────────────────── helpers ──────────────────

    def _resolve_payload(self, data: dict, block_id: str) -> dict:
        sections = data.get("sections", {})
        if block_id and block_id in sections:
            return sections[block_id]
        if "paragraphs" in data or "content" in data or "source_docx" in data:
            return data
        return {}

    def _resolve_content(self, payload: dict) -> list[str]:
        paragraphs = payload.get("paragraphs")
        if paragraphs and isinstance(paragraphs, list):
            return [line for line in paragraphs if line and str(line).strip()]
        content = payload.get("content", "")
        if content:
            return [line.strip() for line in content.splitlines() if line.strip()]
        return []

    def _find_title_paragraph(self, paragraphs: list[dict], title_keyword: str) -> dict | None:
        if title_keyword:
            for p in paragraphs:
                raw = (p.get("raw_text") or "").strip()
                if title_keyword in raw and len(raw) < 50:
                    return p
        for p in paragraphs:
            if (p.get("raw_text") or "").strip():
                return p
        return paragraphs[0] if paragraphs else None

    def _find_empty_region(self, paragraphs: list[dict]) -> tuple[int | None, int | None]:
        start = None
        end = None
        for i, p in enumerate(paragraphs):
            raw = (p.get("raw_text") or "").strip()
            if not raw:
                if start is None:
                    start = i
                end = i
            elif start is not None:
                if raw.startswith("投标人电子印章") or raw.startswith("投标人（电子印章"):
                    break
                if raw.startswith("日期：") or raw.startswith("日期:"):
                    break
                start = None
                end = None
        return start, end

    def _paragraph_action(self, paragraph: dict, *, field_name: str, value: str) -> dict:
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": "ready" if value not in {"", None} else "missing",
            "reason": None if value not in {"", None} else "字段缺失",
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }
