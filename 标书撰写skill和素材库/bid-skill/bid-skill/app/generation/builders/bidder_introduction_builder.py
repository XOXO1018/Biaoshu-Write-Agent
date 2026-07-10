from __future__ import annotations

from pathlib import Path
from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class BidderIntroductionBuilder(BaseDocBuilder):
    """投标人情况介绍生成器

    优先将素材库中的 company_introduction.docx（含图片、表格、排版）
    整体合并到标书中；如果没有 docx 文件则 fallback 到纯文本模式。
    """

    doc_type = "bidder_introduction"
    writer_type = "paragraph_compose"
    required_fields = []
    optional_fields = ["introduction_content"]

    def build(
        self,
        *,
        block: dict[str, Any],
        mapped_fields: dict[str, str],
        field_packs: dict[str, dict[str, Any]],
        context: dict[str, Any],
    ):
        enterprise_profile = context.get("enterprise_profile", {})
        basic_info = context.get("basic_info", {})
        company_name = self.get_value(mapped_fields, "company_name")
        paragraph_actions = []
        image_insertions = []

        paragraphs = block.get("metadata", {}).get("paragraphs", [])

        # 1. 检查是否是正文区 block
        #    正文区特征：有签章行、有空段落区域、或有"主要内容"提示
        #    目录区特征：只有标题一行，后面紧跟下一个 section 标题
        has_signoff = any(
            (p.get("raw_text") or "").strip().startswith("投标人电子印章")
            or (p.get("raw_text") or "").strip().startswith("投标人（电子印章")
            for p in paragraphs
        )
        has_empty_region = self._find_empty_region(paragraphs)[0] is not None
        has_content_hint = any(
            "主要内容" in (p.get("raw_text") or "")
            for p in paragraphs
        )
        is_content_block = has_signoff or has_content_hint

        # 2. 签章行处理
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if raw_text.startswith("投标人电子印章") or raw_text.startswith("投标人（电子印章"):
                paragraph_actions.append(
                    self._paragraph_action(paragraph, field_name="company_name", value=f"投标人电子印章：{company_name}")
                )
            elif raw_text.startswith("日期") and raw_text.endswith("："):
                service_date = self.get_value(basic_info, "sign_date.display_default", default="【待人工确认】")
                paragraph_actions.append(
                    self._paragraph_action(paragraph, field_name="service_date", value=f"日期：{service_date}")
                )

        # 3. 找标题段落作为内容插入锚点（只在正文区 block 中执行，跳过目录区）
        if not is_content_block:
            covered_fields = list({a["field_name"] for a in paragraph_actions})
            return self.make_result(
                render_plan={
                    "paragraph_actions": paragraph_actions,
                    "image_insertions": image_insertions,
                    "covered_fields": covered_fields,
                },
                covered_fields=covered_fields,
                metadata={"block_id": block.get("block_id"), "title": block.get("title"), "mode": "no_signoff_skip"},
            )

        title_paragraph = self._find_title_paragraph(paragraphs)
        if not title_paragraph:
            # 没有标题段落，无法插入内容
            covered_fields = list({a["field_name"] for a in paragraph_actions})
            return self.make_result(
                render_plan={
                    "paragraph_actions": paragraph_actions,
                    "image_insertions": image_insertions,
                    "covered_fields": covered_fields,
                },
                covered_fields=covered_fields,
                metadata={"block_id": block.get("block_id"), "title": block.get("title"), "mode": "no_anchor"},
            )

        # 4. 优先使用 docx 合并模式（保留图片和排版）
        docx_path = enterprise_profile.get("company_introduction_docx", "")
        if docx_path and Path(docx_path).exists():
            paragraph_actions.append({
                "anchor_id": f"p-{title_paragraph['paragraph_index']}::docx_merge",
                "field_name": "introduction_content",
                "value": docx_path,
                "anchor_text": title_paragraph.get("raw_text"),
                "target_type": "paragraph",
                "status": "ready",
                "reason": None,
                "metadata": {
                    "paragraph_index": title_paragraph["paragraph_index"],
                    "block_type": "introduction_body",
                    "render_mode": "docx_merge",
                    "routes": [f"p-{title_paragraph['paragraph_index']}"],
                    "field_route_count": 1,
                },
            })
            # 清空模板中的提示段落（"主要内容：""1.投标人公司简介..."等）
            # 这些段落在 docx_merge 后仍会残留，必须显式清空
            hint_prefixes = ("主要内容", "1.", "2.", "3.", "4.", "5.")
            for paragraph in paragraphs:
                raw_text = (paragraph.get("raw_text") or "").strip()
                if raw_text and any(raw_text.startswith(p) for p in hint_prefixes):
                    paragraph_actions.append({
                        "anchor_id": f"p-{paragraph['paragraph_index']}",
                        "field_name": "hint_cleanup",
                        "value": "",
                        "anchor_text": raw_text,
                        "target_type": "paragraph",
                        "status": "ready",
                        "reason": None,
                        "metadata": {
                            "paragraph_index": paragraph.get("paragraph_index"),
                            "block_type": "introduction_hint",
                            "render_mode": "replace_full",
                            "routes": [f"p-{paragraph['paragraph_index']}"],
                            "field_route_count": 1,
                        },
                    })
            mode = "docx_merge"
        else:
            # 5. Fallback: 纯文本模式
            intro_text = enterprise_profile.get("company_introduction_text", "")
            intro_lines = self._parse_introduction_lines(intro_text)
            empty_start, empty_end = self._find_empty_region(paragraphs)
            if intro_lines and empty_start is not None:
                paragraph_actions.append({
                    "anchor_id": f"p-{paragraphs[empty_start]['paragraph_index']}",
                    "field_name": "introduction_content",
                    "value": "\n".join(intro_lines),
                    "anchor_text": "",
                    "target_type": "paragraph",
                    "status": "ready",
                    "reason": None,
                    "metadata": {
                        "paragraph_index": paragraphs[empty_start]["paragraph_index"],
                        "block_type": "introduction_body",
                        "render_mode": "fill_empty_region",
                        "region_start": paragraphs[empty_start]["paragraph_index"],
                        "region_end": paragraphs[empty_end]["paragraph_index"],
                        "routes": [f"p-{paragraphs[empty_start]['paragraph_index']}"],
                        "field_route_count": 1,
                    },
                })
            mode = "text_fallback"

        covered_fields = list({a["field_name"] for a in paragraph_actions})
        if "introduction_content" not in covered_fields:
            covered_fields.append("introduction_content")

        return self.make_result(
            render_plan={
                "paragraph_actions": paragraph_actions,
                "image_insertions": image_insertions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={
                "block_id": block.get("block_id"),
                "title": block.get("title"),
                "mode": mode,
            },
        )

    def _find_title_paragraph(self, paragraphs: list[dict]) -> dict | None:
        """找到"投标人情况介绍"标题段落。"""
        for p in paragraphs:
            raw = (p.get("raw_text") or "").strip()
            if "投标人情况介绍" in raw:
                return p
        # fallback: 第一个非空段落
        for p in paragraphs:
            if (p.get("raw_text") or "").strip():
                return p
        return paragraphs[0] if paragraphs else None

    def _parse_introduction_lines(self, text: str) -> list[str]:
        """将公司介绍文本解析为非空段落行列表。"""
        if not text:
            return []
        lines = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if stripped == "投标人情况介绍（文字索引）":
                continue
            if stripped.startswith("本文件为") and "纯文字索引" in stripped:
                continue
            if stripped.startswith("完整原件") and "请直接使用" in stripped:
                continue
            if stripped.startswith("|"):
                continue
            lines.append(stripped)
        return lines

    def _find_empty_region(self, paragraphs: list[dict]) -> tuple[int | None, int | None]:
        """找到连续空段落的起止索引。"""
        start = None
        end = None
        for i, p in enumerate(paragraphs):
            raw = (p.get("raw_text") or "").strip()
            if not raw:
                if start is None:
                    start = i
                end = i
            elif start is not None:
                if raw.startswith("投标人电子印章") or raw.startswith("日期：") or raw.startswith("日期:"):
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

