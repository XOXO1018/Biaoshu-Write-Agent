from __future__ import annotations

import re

from app.agents.base import AgentContext, BaseAgent
from app.agents.helpers import ExtractionHelpers, SectionWindow
from app.contracts.document_ir import DocumentIR, StyleSignature
from app.generation.keyword_registry import build_doc_section_map


class TemplateAgent(BaseAgent):
    name = "template-agent"

    _TEMPLATE_KEYWORDS = ("投标文件格式", "响应文件格式")

    def run(self, context: AgentContext) -> dict:
        document_ir = context.payload["document_ir"]
        template_window = self._find_template_window(document_ir)
        template_chapters = [template_window.chapter.title] if template_window.chapter else []
        paragraph_order_map = {
            node.paragraph_index: node.order_index
            for node in document_ir.body_nodes
            if node.node_type == "paragraph" and node.paragraph_index is not None
        }
        style_map: dict[int, StyleSignature] = {
            s.paragraph_index: s for s in document_ir.styles
        }
        # 计算正文字号（出现频率最高的字号），用于标题判断
        size_counts: dict[float, int] = {}
        for s in document_ir.styles:
            if s.font_size and s.paragraph_index in {p.index for p in template_window.paragraphs}:
                size_counts[s.font_size] = size_counts.get(s.font_size, 0) + 1
        self._body_font_size = max(size_counts, key=size_counts.get) if size_counts else None
        # 跳过目录区域：找到第一个 heading 第二次出现的位置作为正文起始
        content_start_index = self._find_content_start(template_window.paragraphs)
        template_paragraph_indexes = {
            paragraph.index for paragraph in template_window.paragraphs
            if content_start_index is None or paragraph.index >= content_start_index
        }
        # 构建格式特征 profile
        content_paragraphs = [
            p for p in template_window.paragraphs
            if content_start_index is None or p.index >= content_start_index
        ]
        format_profiles = self._build_format_profiles(content_paragraphs, style_map)
        section_markers = []
        anchor_candidates = []
        template_paragraphs = []
        template_blocks = []
        current_block = None
        current_section_id = None
        current_doc_section = None

        for paragraph in template_window.paragraphs:
            if content_start_index is not None and paragraph.index < content_start_index:
                continue  # 跳过目录区域

            raw_text = paragraph.raw_text or paragraph.text
            is_heading = self._is_section_heading(raw_text.strip(), style_map.get(paragraph.index))
            doc_section = self._infer_doc_section(raw_text) if is_heading else None
            block_type = self._infer_block_type(raw_text)
            if is_heading:
                current_section_id = f"section-{paragraph.index}"
                current_doc_section = doc_section or "generic_section"
                current_block = {
                    "block_id": current_section_id,
                    "title": raw_text,
                    "block_type": block_type or "chapter",
                    "doc_section": current_doc_section,
                    "paragraph_indexes": [],
                    "start_order_index": paragraph_order_map.get(paragraph.index),
                }
                template_blocks.append(current_block)
                section_markers.append(
                    {
                        "doc_section": current_doc_section,
                        "block_id": current_section_id,
                        "start_order_index": paragraph_order_map.get(paragraph.index),
                    }
                )
            elif block_type:
                current_block = {
                    "block_id": f"block-{paragraph.index}",
                    "title": raw_text,
                    "block_type": block_type,
                    "doc_section": current_doc_section,
                    "paragraph_indexes": [],
                    "start_order_index": paragraph_order_map.get(paragraph.index),
                    "section_id": current_section_id,
                }
                template_blocks.append(current_block)
            if current_block:
                current_block["paragraph_indexes"].append(paragraph.index)
            template_paragraphs.append(
                {
                    "paragraph_index": paragraph.index,
                    "order_index": paragraph_order_map.get(paragraph.index),
                    "text": paragraph.text,
                    "raw_text": raw_text,
                    "style": paragraph.style,
                    "chapter": paragraph.chapter,
                    "block_id": current_section_id or (current_block["block_id"] if current_block else None),
                    "block_type": current_block["block_type"] if current_block else None,
                    "doc_section": current_doc_section,
                    "format_profile": format_profiles.get(paragraph.index),
                }
            )
            # 锚点候选判断：含冒号/下划线/括号，或含常见填写字段关键词
            # 这些段落在 ContentFiller 中会被尝试匹配字段值
            if "：" in raw_text or "_" in raw_text or "（" in paragraph.text or any(keyword in raw_text for keyword in ("日期", "税率", "金额", "报价", "单价", "总价")):
                anchor_candidates.append(
                    {
                        "anchor_id": f"p-{paragraph.index}",
                        "text": raw_text,
                        "paragraph_index": paragraph.index,
                        "chapter": paragraph.chapter,
                        "anchor_type": "underline" if "_" in raw_text else "paragraph",
                        "block_id": current_section_id or (current_block["block_id"] if current_block else None),
                        "block_type": current_block["block_type"] if current_block else None,
                        "doc_section": current_doc_section,
                    }
                )

        # 质量门禁：正则拆分失败时触发 AI 辅助拆分
        splitting_method = "regex"
        if len(template_blocks) < 3 and len(template_paragraphs) > 30:
            from app.agents.ai_block_splitter import AIBlockSplitter
            splitter = AIBlockSplitter()
            ai_result = splitter.split(
                paragraphs=template_window.paragraphs,
                paragraph_order_map=paragraph_order_map,
                content_start_index=content_start_index,
            )
            if ai_result is not None:
                template_blocks = ai_result["template_blocks"]
                template_paragraphs = ai_result["template_paragraphs"]
                section_markers = ai_result["section_markers"]
                template_paragraph_indexes = {
                    p["paragraph_index"] for p in template_paragraphs
                }
                splitting_method = "ai"

        template_tables = []
        table_anchor_candidates = []
        ordered_template_nodes = []
        for node in document_ir.body_nodes:
            if node.node_type == "paragraph" and node.paragraph_index in template_paragraph_indexes:
                para_marker = self._resolve_section_marker(node.order_index, section_markers)
                ordered_template_nodes.append(
                    {
                        "node_type": "paragraph",
                        "order_index": node.order_index,
                        "paragraph_index": node.paragraph_index,
                        "block_id": para_marker.get("block_id") if para_marker else None,
                    }
                )
            elif node.node_type == "table" and node.chapter == (template_window.chapter.title if template_window.chapter else None):
                table = next((item for item in document_ir.tables if item.index == node.table_index), None)
                if not table:
                    continue
                rows = [[cell.text for cell in row] for row in table.rows]
                table_block = self._infer_table_block(rows)
                table_marker = self._resolve_section_marker(node.order_index, section_markers)
                table_section = table_marker.get("doc_section") if table_marker else None
                template_tables.append(
                    {
                        "table_index": table.index,
                        "rows": rows,
                        "chapter": table.chapter,
                        "block_type": table_block,
                        "block_id": table_marker.get("block_id") if table_marker else None,
                        "doc_section": table_section,
                        "order_index": node.order_index,
                    }
                )
                ordered_template_nodes.append(
                    {
                        "node_type": "table",
                        "order_index": node.order_index,
                        "table_index": table.index,
                        "block_id": table_marker.get("block_id") if table_marker else None,
                    }
                )
                for row_index, row in enumerate(rows):
                    for col_index, cell_text in enumerate(row):
                        # 表格单元格锚点：含常见表头关键词的单元格会被识别为可填充位置
                        if cell_text and any(keyword in cell_text for keyword in ("项目名称", "招标编号", "投标人", "法定代表人", "授权代表", "日期", "税率", "金额", "报价", "单价", "总价", "大写", "年", "月", "日")):
                            table_anchor_candidates.append(
                                {
                                    "anchor_id": f"t-{table.index}-{row_index}-{col_index}",
                                    "text": cell_text,
                                    "table_index": table.index,
                                    "row_index": row_index,
                                    "col_index": col_index,
                                    "chapter": table.chapter,
                                    "anchor_type": "table_cell",
                                    "block_id": table_marker.get("block_id") if table_marker else None,
                                    "block_type": table_block,
                                    "doc_section": table_section,
                                }
                            )

        ordered_template_nodes.sort(key=lambda item: item["order_index"])
        return {
            "template_outline": template_chapters,
            "template_blocks": template_blocks,
            "anchor_candidates": (anchor_candidates + table_anchor_candidates)[:500],
            "template_paragraphs": template_paragraphs,
            "template_tables": template_tables,
            "table_anchor_candidates": table_anchor_candidates,
            "ordered_template_nodes": ordered_template_nodes,
            "splitting_method": splitting_method,
        }

    def _resolve_section_marker(self, order_index: int, section_markers: list[dict]) -> dict | None:
        candidate = None
        for marker in section_markers:
            start_order_index = marker.get("start_order_index")
            if start_order_index is None or start_order_index > order_index:
                continue
            if candidate is None or start_order_index >= candidate.get("start_order_index", -1):
                candidate = marker
        return candidate

    _DOC_SECTION_MAP: dict[str, str] | None = None

    @classmethod
    def _get_doc_section_map(cls) -> dict[str, str]:
        if cls._DOC_SECTION_MAP is None:
            cls._DOC_SECTION_MAP = build_doc_section_map()
        return cls._DOC_SECTION_MAP

    def _infer_doc_section(self, text: str) -> str | None:
        normalized = (text or "").strip()
        if not normalized:
            return None
        if not self._is_section_heading(normalized):
            return None
        best, best_len = None, 0
        for keyword, doc_section in self._get_doc_section_map().items():
            if keyword in normalized and len(keyword) > best_len:
                best, best_len = doc_section, len(keyword)
        return best

    _NOISE_PATTERNS = (
        re.compile(r"签字|签章|盖章|印鉴"),
        re.compile(r"^特此(承诺|声明)"),
        re.compile(r"^法定代表人.*(签|盖|印)"),
        re.compile(r"^承诺(人|方)："),
    )

    def _is_section_heading(self, text: str, style_sig: StyleSignature | None = None) -> bool:
        if any(p.search(text) for p in self._NOISE_PATTERNS):
            return False
        # Word 内置 Heading 样式直接判定
        if style_sig and style_sig.style_name and "heading" in style_sig.style_name.lower():
            return True
        # 字号明显大于正文且加粗 → 标题
        body_size = getattr(self, "_body_font_size", None)
        if style_sig and style_sig.font_size and body_size:
            if style_sig.font_size > body_size and style_sig.bold:
                return True
        heading_patterns = (
            r"^[一二三四五六七八九十百零]+、",
            r"^第[一二三四五六七八九十百零\d]+[章节部分篇]",
            r"^[一二三四五六七八九十][一二三四五六七八九十]、",  # 匹配"二十一、"等两字数字
            r"^\d+[、.]",                              # 阿拉伯数字 1、 2.
            r"^（[一二三四五六七八九十\d]+）",            # 全角括号（一）（1）
            r"^\([一二三四五六七八九十\d]+\)",            # 半角括号(一)(1)
            r"^附件\s*\d+[：:]",                        # 附件1：《xxx》
        )
        plain_titles = {
            # 原有
            "投标函", "开标一览表", "投标保证金缴纳凭证",
            "投标保证金退款账户信息", "投标保证金退款账户信息表",
            "承诺书", "廉洁承诺书", "商务响应文件",
            "企业法人营业执照副本", "工商变更登记文件",
            "法定代表人授权书", "投标文件封面", "投标函封面", "封面",
            "投标人关联关系", "关联关系披露", "关联企业披露表",
            "业绩案例", "业绩案例列表", "服务团队",
            # P1 新增：响应文件体系
            "响应函", "磋商响应函", "竞争性磋商响应函",
            "报价表", "报价一览表", "报价承诺函",
            "响应保证金", "磋商保证金缴纳凭证",
            "信誉承诺函", "磋商响应声明函",
            "响应文件封面",
            "法定代表人身份证明", "法定代表人授权委托书", "授权委托书",
            "代理服务费承诺书",
            "技术响应文件",
            # P1 新增：通用同义词
            "类似业绩", "类似项目业绩", "团队人员一览表",
            "供应商简介", "评估资质证书",
            "评审索引表", "客户满意度评价",
            "近年财务状况",
            "供应商控股及管理关系情况申报表",
        }
        if text in plain_titles:
            return True
        if any(re.match(pattern, text) for pattern in heading_patterns):
            # 阿拉伯数字和括号编号仅在短文本时视为标题，避免误匹配正文列表项
            if re.match(r"^(\d+[、.]|（|[\(])", text) and len(text) > 30:
                # 样式加权：即使超过30字，如果加粗且较短则仍视为标题
                if style_sig and style_sig.bold and len(text) <= 50:
                    return True
                return False
            return True
        # 样式兜底：加粗短文本（<20字）且不含标点/冒号，可能是无编号标题
        if style_sig and style_sig.bold and len(text) <= 20 and "：" not in text and "，" not in text:
            if text in plain_titles or any(kw in text for kw in ("封面", "投标", "响应", "报价", "资质", "业绩", "承诺", "授权", "声明")):
                return True
        return False

    _TEMPLATE_FEATURE_KEYWORDS = ("封面", "投标函", "响应函", "授权委托书", "报价", "开标一览表")
    _MIN_TEMPLATE_PARAGRAPHS = 10

    def _find_template_window(self, document_ir: DocumentIR) -> SectionWindow:
        """多策略定位投标文件格式章节。

        策略1：关键词匹配所有候选章节，用模板特征验证选最佳
        策略2：兜底——扫描所有章节，找包含封面/投标函特征的章节
        """
        for keyword in self._TEMPLATE_KEYWORDS:
            candidates = [ch for ch in document_ir.chapters if keyword in ch.title]
            if not candidates:
                continue
            best = self._pick_best_template_chapter(candidates, document_ir)
            if best:
                return best
        return self._fallback_template_window(document_ir)

    def _pick_best_template_chapter(self, candidates, document_ir: DocumentIR) -> SectionWindow | None:
        scored = []
        for ch in candidates:
            window = ExtractionHelpers.chapter_window_by_chapter(document_ir, ch)
            heading_count = sum(
                1 for p in window.paragraphs
                if self._is_section_heading((p.raw_text or p.text).strip())
            )
            feature_hits = sum(
                1 for p in window.paragraphs
                if any(kw in (p.raw_text or p.text) for kw in self._TEMPLATE_FEATURE_KEYWORDS)
            )
            para_count = len(window.paragraphs)
            is_valid = para_count >= self._MIN_TEMPLATE_PARAGRAPHS and heading_count >= 3
            scored.append((is_valid, feature_hits, heading_count, para_count, window))
        scored.sort(key=lambda x: (x[0], x[1], x[2], x[3]), reverse=True)
        best = scored[0]
        if best[0]:
            return best[4]
        return None

    def _fallback_template_window(self, document_ir: DocumentIR) -> SectionWindow:
        """兜底：扫描所有章节，找包含封面/投标函模板特征的章节。"""
        for ch in reversed(document_ir.chapters):
            window = ExtractionHelpers.chapter_window_by_chapter(document_ir, ch)
            if len(window.paragraphs) < self._MIN_TEMPLATE_PARAGRAPHS:
                continue
            feature_hits = sum(
                1 for p in window.paragraphs
                if any(kw in (p.raw_text or p.text) for kw in self._TEMPLATE_FEATURE_KEYWORDS)
            )
            if feature_hits >= 2:
                return window
        return SectionWindow(chapter=None, paragraphs=document_ir.paragraphs)

    def _find_content_start(self, paragraphs: list) -> int | None:
        """找到正文起始段落索引：第一个 heading 文本第二次出现的位置。

        目录和正文的第一个标题一定重复，第二次出现即为正文开始。
        如果没有重复，说明没有目录，返回 None（不跳过任何段落）。
        """
        first_heading_text = None
        for p in paragraphs:
            raw = (p.raw_text or p.text).strip()
            if self._is_section_heading(raw):
                if first_heading_text is None:
                    first_heading_text = raw
                elif raw == first_heading_text:
                    return p.index
        return None

    def _infer_block_type(self, text: str) -> str | None:
        # 段落级别的粗粒度分类，仅用于 template_blocks 的 block_type 字段
        # 与 doc_type_classifier.py 的 block_types 集合对应
        mapping = {
            "封面": "cover",
            "投标函": "bid_letter",
            "授权委托书": "authorization",
            "法定代表人": "legal_rep",
            "资格审查": "qualification",
            "报价": "pricing",
            "承诺": "commitment",
        }
        for keyword, block_type in mapping.items():
            if keyword in text:
                return block_type
        return None

    def _infer_table_block(self, rows: list[list[str]]) -> str | None:
        joined = " ".join(cell for row in rows for cell in row)
        if "报价" in joined:
            return "pricing"
        if "法定代表人" in joined or "授权代表" in joined:
            return "authorization"
        if "项目名称" in joined or "招标编号" in joined:
            return "cover"
        if "资格" in joined or "资质" in joined:
            return "qualification"
        return None

    def _build_format_profiles(
        self, paragraphs, style_map: dict[int, StyleSignature]
    ) -> dict[int, dict]:
        """基于格式特征聚类，推断每个段落的角色。"""
        profiles: dict[int, dict] = {}
        size_counts: dict[float, int] = {}

        for p in paragraphs:
            idx = p.index
            sig = style_map.get(idx)
            text = (p.raw_text or p.text or "").strip()

            profile = {
                "font_name": sig.font_name if sig else None,
                "font_size": sig.font_size if sig else None,
                "bold": sig.bold if sig else None,
                "italic": getattr(sig, "italic", None) if sig else None,
                "inferred_role": None,
            }

            if not text:
                profile["inferred_role"] = "empty"
            elif sig and sig.font_size:
                size_counts[sig.font_size] = size_counts.get(sig.font_size, 0) + 1

            profiles[idx] = profile

        body_size = max(size_counts, key=size_counts.get) if size_counts else None

        for p in paragraphs:
            idx = p.index
            profile = profiles[idx]
            if profile["inferred_role"]:
                continue
            text = (p.raw_text or p.text or "").strip()
            size = profile["font_size"]
            bold = profile["bold"]

            if text.startswith("注") and (len(text) < 3 or text[1] in "：:："):
                profile["inferred_role"] = "note"
            elif any(text.startswith(k) for k in ("投标人电子印章", "投标人（电子印章")):
                profile["inferred_role"] = "signoff"
            elif text.startswith("日期") and len(text) <= 15:
                profile["inferred_role"] = "signoff"
            elif body_size and size and size >= body_size + 4:
                profile["inferred_role"] = "heading"
            elif body_size and size and size > body_size and bold:
                profile["inferred_role"] = "heading"
            elif bold and len(text) <= 30:
                profile["inferred_role"] = "heading"
            else:
                profile["inferred_role"] = "body"

        return profiles
