from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class ServicePlanBuilder(BaseDocBuilder):
    """通用方案撰写 Builder

    适配各种"方案"类 section：服务方案、技术方案、实施方案、项目管理方案等。
    不硬编码任何 section 标题，通过 block.title 动态识别当前 section 名称。

    数据流：
      Claude 步骤5读取招标要求 → 针对该 section 的评分标准撰写方案
      → 写入 instruction.json.service_plan（统一 key）
      → build_instruction 透传 → template_filler 透传到 context
      → 本 builder 从 context["service_plan"] 读取 → 生成 paragraph_actions

    如果同一份标书有多个方案类 section（如"服务方案"+"增值服务方案"），
    Claude 在 instruction.json.service_plan 中按 block_id 分组提供内容。
    """

    doc_type = "service_plan"
    writer_type = "paragraph_compose"
    required_fields = []
    optional_fields = ["plan_content"]

    # 用于从 block title 中提取核心关键字（去掉序号前缀）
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
        service_plan_data = context.get("service_plan", {})
        basic_info = context.get("basic_info", {})
        company_name = self.get_value(mapped_fields, "company_name")

        block_id = block.get("block_id", "")
        block_title = block.get("title", "")
        # 提取标题核心词（去掉 "二十六、" 这类序号前缀）
        title_keyword = self._TITLE_PREFIX_RE.sub("", block_title).strip()
        # field_name 动态生成，如 "服务方案_content"、"技术方案_content"
        content_field = f"{title_keyword}_content" if title_keyword else "plan_content"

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
        # 通用判断：段落中有提示行表明此处需要供应商填写内容
        has_content_hint = any(
            (
                (p.get("raw_text") or "").strip().startswith("注")
                and ("方案" in (p.get("raw_text") or "") or "内容" in (p.get("raw_text") or ""))
            )
            or "由供应商自行编制" in (p.get("raw_text") or "")
            or "供应商自行编写" in (p.get("raw_text") or "")
            or (
                (p.get("raw_text") or "").strip().startswith("提示")
                and (
                    "编制" in (p.get("raw_text") or "")
                    or "方案" in (p.get("raw_text") or "")
                    or "供应商" in (p.get("raw_text") or "")
                )
            )
            for p in paragraphs
        )
        is_content_block = has_signoff or has_content_hint

        # ── 2. 签章行处理（所有 block 都处理） ──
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

        # ── 3. 非正文区直接返回（只处理了签章行） ──
        if not is_content_block:
            covered_fields = list({a["field_name"] for a in paragraph_actions})
            return self.make_result(
                render_plan={
                    "paragraph_actions": paragraph_actions,
                    "image_insertions": image_insertions,
                    "covered_fields": covered_fields,
                },
                covered_fields=covered_fields,
                metadata={
                    "block_id": block_id,
                    "title": block_title,
                    "mode": "toc_skip",
                },
            )

        # ── 4. 找标题段落作为内容插入锚点（用 block title 动态匹配） ──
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
                metadata={
                    "block_id": block_id,
                    "title": block_title,
                    "mode": "no_anchor",
                },
            )

        # ── 5. 解析内容：优先按 block_id 查找，再用全局内容 ──
        plan_payload = self._resolve_plan_payload(service_plan_data, block_id)

        # ── 6. 优先使用 docx 合并模式（保留图片和排版） ──
        mode = "empty"
        docx_path = plan_payload.get("source_docx", "")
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
                    "block_type": "plan_body",
                    "render_mode": "docx_merge",
                    "routes": [f"p-{title_paragraph['paragraph_index']}"],
                    "field_route_count": 1,
                },
            })
            mode = "docx_merge"
        else:
            # ── 7. 文本模式 ──
            content_lines = self._resolve_content(plan_payload)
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
                        "block_type": "plan_body",
                        "render_mode": "fill_empty_region",
                        "region_start": paragraphs[empty_start]["paragraph_index"],
                        "region_end": paragraphs[empty_end]["paragraph_index"],
                        "routes": [f"p-{paragraphs[empty_start]['paragraph_index']}"],
                        "field_route_count": 1,
                    },
                })
                mode = "text"
            elif content_lines and title_paragraph:
                # No empty region — use last paragraph (hint line) as anchor
                last_para = paragraphs[-1] if paragraphs else title_paragraph
                paragraph_actions.append({
                    "anchor_id": f"p-{last_para['paragraph_index']}",
                    "field_name": content_field,
                    "value": "\n".join(content_lines),
                    "anchor_text": last_para.get("raw_text", ""),
                    "target_type": "paragraph",
                    "status": "ready",
                    "reason": None,
                    "metadata": {
                        "paragraph_index": last_para["paragraph_index"],
                        "block_type": "plan_body",
                        "render_mode": "fill_empty_region",
                        "clear_existing": True,
                        "region_start": last_para["paragraph_index"],
                        "region_end": last_para["paragraph_index"],
                        "routes": [f"p-{last_para['paragraph_index']}"],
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
            metadata={
                "block_id": block_id,
                "title": block_title,
                "title_keyword": title_keyword,
                "mode": mode,
            },
        )

    # ────────────────── helpers ──────────────────

    def _resolve_plan_payload(
        self, service_plan_data: dict, block_id: str
    ) -> dict:
        """解析方案数据，支持两种结构：

        结构 A（单方案，直接存内容）：
          {"paragraphs": [...], "content": "...", "source_docx": "..."}

        结构 B（多方案，按 block_id 分组）：
          {"sections": {"section-1162": {"paragraphs": [...]},
                        "section-1200": {"paragraphs": [...]}}}
        """
        # 结构 B：按 block_id 查找
        sections = service_plan_data.get("sections", {})
        if block_id and block_id in sections:
            return sections[block_id]

        # 结构 A：整个 service_plan_data 就是内容
        if "paragraphs" in service_plan_data or "content" in service_plan_data or "source_docx" in service_plan_data:
            return service_plan_data

        return {}

    def _resolve_content(self, plan_payload: dict) -> list[str]:
        """从方案数据中解析出内容行列表。

        支持两种输入格式：
        - paragraphs: 字符串列表（每项一个段落）
        - content: 单个字符串（用换行符分隔）
        """
        # 优先使用 paragraphs 列表
        paragraphs = plan_payload.get("paragraphs")
        if paragraphs and isinstance(paragraphs, list):
            return [line for line in paragraphs if line and str(line).strip()]

        # 其次使用 content 字符串
        content = plan_payload.get("content", "")
        if content:
            return [
                line.strip()
                for line in content.splitlines()
                if line.strip()
            ]
        return []

    def _find_title_paragraph(
        self, paragraphs: list[dict], title_keyword: str
    ) -> dict | None:
        """用 block title 的核心关键字动态匹配标题段落。

        例如 block.title="二十六、服务方案" → keyword="服务方案"
             block.title="十五、技术方案" → keyword="技术方案"
        """
        if title_keyword:
            for p in paragraphs:
                raw = (p.get("raw_text") or "").strip()
                if title_keyword in raw and len(raw) < 50:
                    return p
        # fallback: 第一个非空段落
        for p in paragraphs:
            if (p.get("raw_text") or "").strip():
                return p
        return paragraphs[0] if paragraphs else None

    def _find_empty_region(
        self, paragraphs: list[dict]
    ) -> tuple[int | None, int | None]:
        """找到连续空段落的起止索引（用于填入正文）。

        遇到签章行时停止搜索。
        """
        start = None
        end = None
        for i, p in enumerate(paragraphs):
            raw = (p.get("raw_text") or "").strip()
            if not raw:
                if start is None:
                    start = i
                end = i
            elif start is not None:
                if raw.startswith("投标人电子印章") or raw.startswith(
                    "投标人（电子印章"
                ):
                    break
                if raw.startswith("日期：") or raw.startswith("日期:"):
                    break
                # 不是落款 → 重置搜索
                start = None
                end = None
        return start, end

    def _paragraph_action(
        self, paragraph: dict, *, field_name: str, value: str
    ) -> dict:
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
