from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

from docx import Document
from docx.oxml import OxmlElement
from docx.shared import Inches
from docx.text.paragraph import Paragraph

from app.generation.content_filler import FillAction
from app.generation.date_segment_writer import DateSegmentWriter

# blip embed 属性的完整命名空间 key
_R_EMBED = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed'
_IMAGE_RELTYPE = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/image'


class MinimalDocxEditor:
    def __init__(self) -> None:
        self.date_writer = DateSegmentWriter()

    def render_from_source(
        self,
        source_doc_path: str | Path,
        output_path: str | Path,
        ordered_template_nodes: list[dict],
        actions: list[FillAction],
    ) -> str:
        source_doc = Document(str(source_doc_path))
        # 以源文档为模板（保留所有样式、页面设置、主题），只清空正文
        target_doc = Document(str(source_doc_path))
        self._clear_body_keep_sectpr(target_doc)

        source_children = list(source_doc.element.body.iterchildren())
        para_map: dict[int, int] = {}
        table_map: dict[int, int] = {}
        para_pos = 0
        table_pos = 0

        source_part = source_doc.part
        target_part = target_doc.part
        template_rid_map: dict[str, str] = {}

        is_first_node = True
        for node in sorted(ordered_template_nodes, key=lambda item: item["order_index"]):
            child = source_children[node["order_index"]]
            cloned = deepcopy(child)
            if not is_first_node:
                self._strip_page_break_before(cloned)
            is_first_node = False
            self._remap_image_rels(cloned, source_part, target_part, template_rid_map)
            self._append_body_child(target_doc, cloned)
            if node["node_type"] == "paragraph":
                para_map[node["paragraph_index"]] = para_pos
                para_pos += 1
            elif node["node_type"] == "table":
                table_map[node["table_index"]] = table_pos
                table_pos += 1

        # 建立 paragraph_index → Paragraph 对象的直接引用
        # 对象引用不受后续插入新段落的影响，避免索引偏移问题
        para_ref: dict[int, Paragraph] = {}
        for pidx, pos in para_map.items():
            para_ref[pidx] = target_doc.paragraphs[pos]

        # row_insert 优先处理 — 扩容表格，让后续 table_cell 能找到新增行
        for action in actions:
            if not self._should_apply_action(action):
                continue
            if getattr(action, "target_type", None) == "table_row_insert":
                self._apply_table_row_insert(target_doc, action, table_map)

        # 普通 actions（修改已有段落/表格，不插入新元素）
        region_fill_actions = []
        for action in actions:
            if not self._should_apply_action(action):
                continue
            if getattr(action, "target_type", None) == "table_row_insert":
                continue  # 已在前置阶段处理
            if action.metadata.get("render_mode") == "fill_empty_region":
                region_fill_actions.append(action)
            elif action.metadata.get("render_mode") == "docx_merge":
                continue  # docx_merge 在后续阶段单独处理
            elif action.target_type == "table_cell":
                self._apply_table_action(target_doc, action, table_map)
            else:
                self._apply_paragraph_action(target_doc, action, para_map)

        # 图片插入（通过对象引用定位，不受索引偏移影响）
        # reverse=True：paragraph_index 大的先处理（从文档末尾往前插，避免偏移）。
        # 同一 paragraph_index 下，_sort_key 大的先处理 → insert_after 先插在锚点后 →
        # 后续 _sort_key 小的再 insert_after 会跑到它前面 → 最终 _sort_key 小的在上面（正序）。
        image_paragraph_cache: dict[tuple[int, str], Any] = {}
        self._current_table_map = table_map
        for insertion in sorted(
            (item for item in actions if getattr(item, 'target_type', None) == 'image_insertion'),
            key=lambda item: (item.metadata.get('paragraph_index', 10**9), item.metadata.get('_sort_key', 0)),
            reverse=True,
        ):
            self._apply_image_insertion_by_ref(target_doc, insertion, para_ref, image_paragraph_cache)

        # fill_empty_region 最后执行（通过对象引用定位）
        for action in region_fill_actions:
            self._apply_fill_empty_region_by_ref(target_doc, action, para_ref)

        # docx_merge: 将外部 docx 文件的全部内容合并到指定锚点之后
        for action in actions:
            if action.metadata.get("render_mode") == "docx_merge":
                self._apply_docx_merge(target_doc, action, para_ref)

        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        target_doc.save(path)
        return str(path)

    def _copy_default_styles(self, source_doc: Document, target_doc: Document) -> None:
        """复制源文档的 docDefaults 到目标文档，确保默认字体一致。"""
        ns = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        source_styles_elem = source_doc.part._element.find(f'.//{ns}styles')
        if source_styles_elem is None:
            # 尝试从 styles part 获取
            try:
                source_styles_elem = source_doc.styles._element
            except Exception:
                return
        if source_styles_elem is None:
            return
        target_styles_elem = target_doc.styles._element
        source_defaults = source_styles_elem.find(f'{ns}docDefaults')
        if source_defaults is not None:
            target_defaults = target_styles_elem.find(f'{ns}docDefaults')
            if target_defaults is not None:
                target_styles_elem.replace(target_defaults, deepcopy(source_defaults))
            else:
                target_styles_elem.insert(0, deepcopy(source_defaults))

    def _clear_body_keep_sectpr(self, document: Document) -> None:
        body = document.element.body
        for child in list(body.iterchildren()):
            if child.tag.endswith("sectPr"):
                continue
            body.remove(child)

    def _copy_section_properties(self, source_doc: Document, target_doc: Document) -> None:
        source_sectpr = None
        for child in source_doc.element.body.iterchildren():
            if child.tag.endswith("sectPr"):
                source_sectpr = child
                break
        if source_sectpr is None:
            return
        target_body = target_doc.element.body
        target_sectpr = None
        for child in target_body.iterchildren():
            if child.tag.endswith("sectPr"):
                target_sectpr = child
                break
        cloned_sectpr = deepcopy(source_sectpr)
        if target_sectpr is not None:
            target_body.replace(target_sectpr, cloned_sectpr)
        else:
            target_body.append(cloned_sectpr)

    def _copy_styles(self, source_doc: Document, target_doc: Document) -> None:
        """将源文档的自定义样式合并到目标文档。"""
        try:
            # 直接替换 styles.xml part 的内容
            source_styles_xml = source_doc.part.package.part_related_by(
                source_doc.part.rels['http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles'].target_ref
            ).blob
            target_styles_part = target_doc.part.package.part_related_by(
                target_doc.part.rels['http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles'].target_ref
            )
            # 用源文档的样式替换目标文档的默认样式
            from lxml import etree
            source_tree = etree.fromstring(source_styles_xml)
            target_tree = etree.fromstring(target_styles_part.blob)
            # 将源文档的自定义 style 节点复制到目标
            nsmap = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
            for style in source_tree.findall('.//w:style', nsmap):
                style_id = style.get('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}styleId')
                if style_id is None:
                    continue
                existing = target_tree.findall(f'.//w:style[@w:styleId=\"{style_id}\"]', nsmap)
                for ex in existing:
                    ex.getparent().remove(ex)
                target_tree.append(deepcopy(style))
            target_styles_part._blob = etree.tostring(target_tree, xml_declaration=True, encoding='UTF-8', standalone=True)
        except Exception:
            pass  # 样式合并非关键路径，失败时保持默认样式

    def _append_body_child(self, document: Document, child) -> None:
        body = document.element.body
        sectpr = None
        for item in body.iterchildren():
            if item.tag.endswith("sectPr"):
                sectpr = item
                break
        if sectpr is not None:
            body.insert(body.index(sectpr), child)
        else:
            body.append(child)

    _W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

    def _strip_page_break_before(self, element) -> None:
        """移除段落级 pageBreakBefore，防止源模板分页符被克隆到目标文档。"""
        ns = self._W_NS
        # 段落元素自身
        if element.tag == f"{{{ns}}}p":
            self._remove_page_break_from_ppr(element, ns)
        # 递归处理子段落（表格单元格内的段落等）
        for p in element.findall(f".//{{{ns}}}p"):
            self._remove_page_break_from_ppr(p, ns)

    @staticmethod
    def _remove_page_break_from_ppr(p_element, ns: str) -> None:
        for pPr in p_element.findall(f"{{{ns}}}pPr"):
            for pb in pPr.findall(f"{{{ns}}}pageBreakBefore"):
                pPr.remove(pb)

    def _apply_paragraph_action(self, document: Document, action: FillAction, para_map: dict[int, int]) -> None:
        source_index = action.metadata.get("paragraph_index")
        if source_index is None or source_index not in para_map:
            return

        # 多段落填充模式：将多行内容写入连续空段落区域
        if action.metadata.get("render_mode") == "fill_empty_region":
            self._apply_fill_empty_region(document, action, para_map)
            return

        paragraph = document.paragraphs[para_map[source_index]]
        self._replace_paragraph_runs(paragraph, action)

    def _apply_table_row_insert(self, document: Document, action: FillAction, table_map: dict[int, int]) -> None:
        """复制模板行扩容表格。使用 deepcopy 保留单元格格式、字体、对齐、边框。"""
        meta = action.metadata
        table_index = meta.get("table_index")
        template_row_index = meta.get("template_row_index")
        insert_count = meta.get("insert_count", 0)

        if table_index is None or template_row_index is None or insert_count <= 0:
            return
        if table_index not in table_map:
            return

        table = document.tables[table_map[table_index]]
        if template_row_index >= len(table.rows) or template_row_index < 0:
            return

        template_tr = table.rows[template_row_index]._tr
        for _ in range(insert_count):
            new_tr = deepcopy(template_tr)
            table._tbl.append(new_tr)

            new_row = table.rows[-1]
            for cell in new_row.cells:
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        run.text = ""
                if not cell.paragraphs:
                    cell.text = ""

    def _apply_table_action(self, document: Document, action: FillAction, table_map: dict[int, int]) -> None:
        table_index = action.metadata.get("table_index")
        row_index = action.metadata.get("row_index")
        col_index = action.metadata.get("col_index")
        if table_index is None or row_index is None or col_index is None:
            return
        if table_index not in table_map:
            return
        table = document.tables[table_map[table_index]]
        if row_index >= len(table.rows) or col_index >= len(table.rows[row_index].cells):
            return
        cell = table.cell(row_index, col_index)
        cell_text = cell.text
        new_text = self._render_table_text(cell_text, action)
        for paragraph in cell.paragraphs:
            if paragraph.text == cell_text or paragraph.text.strip() == cell_text.strip():
                self._replace_runs_preserving_first(paragraph, new_text)
                return
        if cell.paragraphs:
            self._replace_runs_preserving_first(cell.paragraphs[0], new_text)
        else:
            cell.text = new_text

    def _replace_paragraph_runs(self, paragraph, action: FillAction) -> None:
        raw_text = paragraph.text
        if not paragraph.runs:
            paragraph.add_run(self._render_anchor_text(raw_text, action))
            return
        new_text = self._render_anchor_text(raw_text, action)
        if action.metadata.get("render_mode") in {"replace_full", "replace_placeholders"}:
            self._replace_runs_preserving_first(paragraph, new_text)
            return
        if action.target_type == "underline" and "_" in raw_text:
            self._replace_underline_runs(paragraph, new_text)
            return
        if "：" in raw_text:
            prefix = raw_text.split("：", 1)[0]
            self._replace_after_colon(paragraph, prefix, action.value)
            return
        self._replace_runs_preserving_first(paragraph, new_text)

    def _replace_underline_runs(self, paragraph, new_text: str) -> None:
        original = paragraph.text
        replaced = False
        for run in paragraph.runs:
            if "_" in run.text and not replaced:
                run.text = new_text.replace(original.split("_", 1)[0], "", 1).strip() if original != run.text else new_text
                replaced = True
            elif replaced:
                run.text = ""
        if not replaced:
            self._replace_runs_preserving_first(paragraph, new_text)

    def _replace_after_colon(self, paragraph, prefix: str, value: str) -> None:
        target_text = f"{prefix}：{value}"
        self._replace_runs_preserving_first(paragraph, target_text)

    def _replace_runs_preserving_first(self, paragraph, new_text: str) -> None:
        if not paragraph.runs:
            paragraph.add_run(new_text)
        else:
            paragraph.runs[0].text = new_text
            for run in paragraph.runs[1:]:
                run.text = ""
        for hyperlink in paragraph._p.xpath('.//w:hyperlink'):
            for text_node in hyperlink.xpath('.//w:t'):
                text_node.text = ""

    def _apply_image_insertion(self, document: Document, action: FillAction, para_map: dict[int, int], image_paragraph_cache: dict[tuple[int, str], Any]) -> None:
        source_index = action.metadata.get("paragraph_index")
        image_path = action.value
        if source_index is None or source_index not in para_map or not image_path:
            return
        insert_after = action.metadata.get("insert_after_paragraph", False)
        group = action.metadata.get("insertion_group", action.field_name)
        if insert_after:
            cache_key = (source_index, group)
            if cache_key in image_paragraph_cache:
                paragraph = image_paragraph_cache[cache_key]
            else:
                source_paragraph = document.paragraphs[para_map[source_index]]
                paragraph = self._insert_paragraph_after(source_paragraph)
                image_paragraph_cache[cache_key] = paragraph
        else:
            paragraph = document.paragraphs[para_map[source_index]]
        append_image = action.metadata.get("append_image", False)
        if not append_image or not self._paragraph_has_drawing(paragraph):
            self._replace_runs_preserving_first(paragraph, "")
            run = paragraph.runs[0] if paragraph.runs else paragraph.add_run()
        else:
            run = paragraph.add_run()
        width_inches = action.metadata.get("image_width_inches", 4.8)
        run.add_picture(image_path, width=Inches(width_inches))

    def _apply_image_insertion_by_ref(self, document: Document, action: FillAction, para_ref: dict[int, Paragraph], image_paragraph_cache: dict[tuple[int, str], Any]) -> None:
        """基于对象引用的图片插入，不受索引偏移影响。"""
        cell_target = action.metadata.get("cell_target")
        if cell_target:
            self._apply_image_to_cell(document, action, cell_target)
            return
        source_index = action.metadata.get("paragraph_index")
        image_path = action.value
        if source_index is None or source_index not in para_ref or not image_path:
            return
        insert_after = action.metadata.get("insert_after_paragraph", False)
        group = action.metadata.get("insertion_group", action.field_name)
        if insert_after:
            cache_key = (source_index, group)
            if cache_key in image_paragraph_cache:
                prev_paragraph = image_paragraph_cache[cache_key]
                label_text = action.metadata.get("label_text")
                if label_text:
                    label_para = self._insert_paragraph_after(prev_paragraph, copy_format=False)
                    label_para.add_run(label_text).bold = True
                    prev_paragraph = label_para
                paragraph = self._insert_paragraph_after(prev_paragraph, copy_format=False)
                image_paragraph_cache[cache_key] = paragraph
            else:
                source_paragraph = para_ref[source_index]
                label_text = action.metadata.get("label_text")
                if label_text:
                    label_para = self._insert_paragraph_after(source_paragraph, copy_format=False)
                    label_para.add_run(label_text).bold = True
                    source_paragraph = label_para
                paragraph = self._insert_paragraph_after(source_paragraph, copy_format=False)
                image_paragraph_cache[cache_key] = paragraph
        else:
            paragraph = para_ref[source_index]
        append_image = action.metadata.get("append_image", False)
        if not append_image or not self._paragraph_has_drawing(paragraph):
            self._replace_runs_preserving_first(paragraph, "")
            run = paragraph.runs[0] if paragraph.runs else paragraph.add_run()
        else:
            run = paragraph.add_run()
        width_inches = action.metadata.get("image_width_inches", 4.8)
        run.add_picture(image_path, width=Inches(width_inches))

    def _apply_image_to_cell(self, document: Document, action: FillAction, cell_target: dict) -> None:
        """把图片插入到指定 table cell 的第一个 paragraph 里。

        静默跳过：table 不存在 / 行列越界 / 图片不存在 / cell 已含 drawing。
        """
        table_index = cell_target.get("table_index")
        row_index = cell_target.get("row_index")
        col_index = cell_target.get("col_index")
        image_path = action.value
        if table_index is None or row_index is None or col_index is None or not image_path:
            return
        if not Path(image_path).exists():
            return
        table_map = getattr(self, "_current_table_map", {})
        pos = table_map.get(table_index)
        if pos is None or pos >= len(document.tables):
            return
        target_table = document.tables[pos]
        if row_index >= len(target_table.rows) or col_index >= len(target_table.rows[row_index].cells):
            return
        cell = target_table.cell(row_index, col_index)

        if any(p._p.xpath('.//w:drawing') for p in cell.paragraphs):
            return

        paragraph = cell.paragraphs[0] if cell.paragraphs else cell.add_paragraph()
        self._replace_runs_preserving_first(paragraph, "")
        run = paragraph.runs[0] if paragraph.runs else paragraph.add_run()
        width_inches = action.metadata.get("image_width_inches", 2.6)
        run.add_picture(image_path, width=Inches(width_inches))

    def _insert_paragraph_after(self, paragraph, copy_format: bool = True) -> Paragraph:
        new_p = OxmlElement("w:p")
        if copy_format:
            pPr = paragraph._p.find('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}pPr')
            if pPr is not None:
                new_p.append(deepcopy(pPr))
        paragraph._p.addnext(new_p)
        return Paragraph(new_p, paragraph._parent)

    def _paragraph_has_drawing(self, paragraph) -> bool:
        return any(run._r.xpath('.//w:drawing') for run in paragraph.runs)

    def _apply_fill_empty_region(self, document: Document, action: FillAction, para_map: dict[int, int]) -> None:
        """旧版基于索引的实现，保留兼容。"""
        para_ref = {pidx: document.paragraphs[pos] for pidx, pos in para_map.items()}
        self._apply_fill_empty_region_by_ref(document, action, para_ref)

    def _apply_fill_empty_region_by_ref(self, document: Document, action: FillAction, para_ref: dict[int, Paragraph]) -> None:
        """将多行文本填入段落区域。使用对象引用，不受索引偏移影响。

        默认只填空段落（保留已有文字）。当 metadata.clear_existing=True 时，
        先清除区域内所有段落文本再填充（用于模板区域含占位文字的场景）。
        """
        lines = action.value.split("\n")
        region_start = action.metadata.get("region_start")
        region_end = action.metadata.get("region_end")
        if region_start is None or region_end is None:
            return

        clear_existing = action.metadata.get("clear_existing", False)

        region_paras: list[Paragraph] = []
        for pidx in range(region_start, region_end + 1):
            if pidx in para_ref:
                para = para_ref[pidx]
                if clear_existing or not para.text.strip():
                    region_paras.append(para)

        # 若 region 内无空段落，但 anchor 段落存在，则全部追加在 anchor 段落之后
        if not region_paras:
            anchor_idx = action.metadata.get("paragraph_index")
            if anchor_idx is not None and anchor_idx in para_ref:
                anchor_para = para_ref[anchor_idx]
                ref_rPr = None
                if anchor_para.runs:
                    rPr_elem = anchor_para.runs[0]._r.find(
                        '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}rPr'
                    )
                    if rPr_elem is not None:
                        ref_rPr = rPr_elem
                last_para = anchor_para
                for line in lines:
                    new_para = self._insert_paragraph_after(last_para)
                    run = new_para.add_run(line)
                    if ref_rPr is not None:
                        run._r.insert(0, deepcopy(ref_rPr))
                    last_para = new_para
            return

        if clear_existing:
            for para in region_paras:
                self._replace_runs_preserving_first(para, "")

        # 逐一填入
        line_idx = 0
        for para in region_paras:
            if line_idx >= len(lines):
                break
            self._replace_runs_preserving_first(para, lines[line_idx])
            line_idx += 1

        # 剩余内容追加在最后一个已填段落之后
        if line_idx < len(lines):
            last_para = region_paras[-1]
            # 获取参考 run 的字体属性
            ref_rPr = None
            for rp in region_paras:
                if rp.runs:
                    rPr_elem = rp.runs[0]._r.find('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}rPr')
                    if rPr_elem is not None:
                        ref_rPr = rPr_elem
                    break
            for remaining_line in lines[line_idx:]:
                new_para = self._insert_paragraph_after(last_para)
                run = new_para.add_run(remaining_line)
                if ref_rPr is not None:
                    run._r.insert(0, deepcopy(ref_rPr))
                last_para = new_para

    def _render_anchor_text(self, raw_text: str, action: FillAction) -> str:
        if action.metadata.get("render_mode") == "replace_full":
            return action.value
        if action.metadata.get("render_mode") == "replace_placeholders":
            rendered = raw_text
            for replacement in action.metadata.get("replacements", []):
                rendered = rendered.replace(replacement.get("old", ""), replacement.get("new", ""))
            return rendered
        if action.field_name == "service_date" and any(token in raw_text for token in ("年", "月", "日")):
            segments = self.date_writer.split(action.value)
            rendered = raw_text
            if segments.year:
                rendered = rendered.replace("年", f"{segments.year}年", 1) if "年" in rendered else rendered
            if segments.month:
                rendered = rendered.replace("月", f"{segments.month}月", 1) if "月" in rendered else rendered
            if segments.day:
                rendered = rendered.replace("日", f"{segments.day}日", 1) if "日" in rendered else rendered
            return rendered
        if action.target_type == "underline" and "_" in raw_text:
            return raw_text.replace("_" * max(raw_text.count("_"), 1), action.value, 1)
        if "：" in raw_text:
            prefix = raw_text.split("：", 1)[0]
            return f"{prefix}：{action.value}"
        return action.value

    def _should_apply_action(self, action: FillAction) -> bool:
        if action.target_type == "image_insertion":
            return False
        if action.status == "ready":
            return True
        return action.status in {"missing", "blocked"} and action.value not in {"", None}

    def _render_table_text(self, cell_text: str, action: FillAction) -> str:
        if action.field_name == "service_date" and cell_text.strip() in {"年", "月", "日"}:
            segments = self.date_writer.split(action.value)
            mapping = {"年": segments.year, "月": segments.month, "日": segments.day}
            return mapping.get(cell_text.strip()) or cell_text
        if action.field_name in {"amount", "tax_rate", "amount_upper"} and cell_text.strip() in {"金额", "报价", "总价", "单价", "税率", "税", "大写"}:
            return f"{cell_text}：{action.value}"
        if "：" in cell_text:
            prefix = cell_text.split("：", 1)[0]
            return f"{prefix}：{action.value}"
        if cell_text.strip() in {"项目名称", "招标编号", "投标人", "法定代表人", "授权代表", "日期"}:
            return f"{cell_text}：{action.value}"
        return action.value

    def _apply_docx_merge(self, target_doc: Document, action: FillAction, para_ref: dict[int, Paragraph]) -> None:
        """将外部 docx 文件的全部 body 内容合并到目标文档的锚点段落之后。

        action.value = 源 docx 文件路径
        action.metadata["paragraph_index"] = 锚点段落 index（内容插入在它之后）
        """
        source_path = action.value
        anchor_index = action.metadata.get("paragraph_index")
        if not source_path or not Path(source_path).exists() or anchor_index not in para_ref:
            return

        source_doc = Document(source_path)
        source_part = source_doc.part
        target_part = target_doc.part

        # 建立源 rId → 目标 rId 的映射（复制图片 relationship）
        rid_map: dict[str, str] = {}

        # 收集源文档 body 的所有子元素（段落和表格），反向插入以保持顺序
        source_children = list(source_doc.element.body.iterchildren())
        # 过滤掉 sectPr
        merge_children = [c for c in source_children if not c.tag.endswith("sectPr")]

        anchor_p = para_ref[anchor_index]._p

        # 反向遍历：每个元素都 addnext 到锚点后面，这样最终顺序正确
        for child in reversed(merge_children):
            cloned = deepcopy(child)
            # 修复图片引用：找到所有 blip embed，复制图片到目标文档
            self._remap_image_rels(cloned, source_part, target_part, rid_map)
            anchor_p.addnext(cloned)

    def _remap_image_rels(self, element, source_part, target_part, rid_map: dict[str, str]) -> None:
        """递归查找 element 中所有 blip 的 r:embed，复制图片关系到目标文档。

        关键：必须给每张图片分配唯一的 partname，否则和目标文档已有图片同名会互相覆盖。
        """
        from docx.opc.part import Part as OpcPart
        from docx.opc.packuri import PackURI

        blips = element.findall('.//' + '{http://schemas.openxmlformats.org/drawingml/2006/main}blip')
        for blip in blips:
            old_rid = blip.get(_R_EMBED)
            if not old_rid:
                continue
            if old_rid in rid_map:
                blip.set(_R_EMBED, rid_map[old_rid])
                continue
            try:
                source_rel = source_part.rels[old_rid]
                image_part = source_rel.target_part
                # 用递增计数器生成唯一文件名，避免和目标文档已有图片重名
                self._merge_img_seq = getattr(self, '_merge_img_seq', 0) + 1
                ext = Path(source_rel.target_ref).suffix  # .png / .jpeg
                unique_name = PackURI(f'/word/media/intro_{self._merge_img_seq}{ext}')
                new_part = OpcPart(unique_name, image_part.content_type, image_part.blob, target_part.package)
                new_rid = target_part.relate_to(new_part, _IMAGE_RELTYPE)
                rid_map[old_rid] = new_rid
                blip.set(_R_EMBED, new_rid)
            except (KeyError, AttributeError):
                pass
