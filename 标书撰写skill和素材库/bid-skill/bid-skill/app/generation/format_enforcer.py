from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from docx.text.paragraph import Paragraph

_CONFIGS_DIR = Path(__file__).resolve().parent.parent.parent / "configs"
_DEFAULT_CONFIG_PATH = _CONFIGS_DIR / "format_spec.json"

_SUBSTANTIVE_KEYWORDS = [
    "实质性",
    "不得修改格式",
    "格式不符将被废标",
    "必须使用指定格式",
]

_HEADING_PATTERN = re.compile(
    r"^(?:"
    r"第[一二三四五六七八九十百]+[章节篇部]|"  # 第一章、第二节
    r"[一二三四五六七八九十]+[、.]|"              # 一、 二.
    r"\d+[、.．]|"                                # 1、 2.
    r"[（(]\d+[)）]"                              # (1) （2）
    r")"
)


def has_substantive_format_requirements(requirements_spec: dict) -> bool:
    fmt = requirements_spec.get("format_requirements", {})
    font_req = fmt.get("font", "")
    other_reqs = fmt.get("other", [])
    all_text = font_req + " ".join(other_reqs)
    return any(kw in all_text for kw in _SUBSTANTIVE_KEYWORDS)


def load_format_config(path: str | Path | None = None) -> dict[str, Any]:
    config_path = Path(path) if path else _DEFAULT_CONFIG_PATH
    if not config_path.exists():
        return {}
    return json.loads(config_path.read_text(encoding="utf-8"))


class FormatEnforcer:
    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.config = config or load_format_config()

    def apply_to_file(
        self,
        docx_path: str | Path,
        override_config: dict[str, Any] | None = None,
    ) -> str:
        if override_config and override_config.get("skip"):
            return str(docx_path)
        doc = Document(str(docx_path))
        self.apply_document_format(doc, override_config=override_config)
        doc.save(str(docx_path))
        return str(docx_path)

    def apply_document_format(
        self,
        document: Document,
        override_config: dict[str, Any] | None = None,
    ) -> None:
        cfg = self._merged_config(override_config)
        defaults = cfg.get("defaults", {})
        heading_levels = cfg.get("heading_levels", {})

        self._apply_page_setup(document, defaults)

        for paragraph in document.paragraphs:
            heading_cfg = self._detect_heading(paragraph, heading_levels)
            if heading_cfg:
                self._apply_paragraph_format(paragraph, heading_cfg, defaults)
            else:
                self._apply_body_format(paragraph, defaults)

        for table in document.tables:
            for row in table.rows:
                for cell in row.cells:
                    for paragraph in cell.paragraphs:
                        heading_cfg = self._detect_heading(paragraph, heading_levels)
                        if heading_cfg:
                            self._apply_paragraph_format(paragraph, heading_cfg, defaults)
                        else:
                            self._apply_body_format(paragraph, defaults)

    def _merged_config(self, override: dict[str, Any] | None) -> dict[str, Any]:
        if not override:
            return self.config
        merged = deepcopy(self.config)
        for key, val in override.items():
            if isinstance(val, dict) and key in merged and isinstance(merged[key], dict):
                merged[key].update(val)
            else:
                merged[key] = val
        return merged

    def _apply_page_setup(self, document: Document, defaults: dict) -> None:
        for section in document.sections:
            if "margin_top_cm" in defaults:
                section.top_margin = Cm(defaults["margin_top_cm"])
            if "margin_bottom_cm" in defaults:
                section.bottom_margin = Cm(defaults["margin_bottom_cm"])
            if "margin_left_cm" in defaults:
                section.left_margin = Cm(defaults["margin_left_cm"])
            if "margin_right_cm" in defaults:
                section.right_margin = Cm(defaults["margin_right_cm"])
            if "paper_width_cm" in defaults:
                section.page_width = Cm(defaults["paper_width_cm"])
            if "paper_height_cm" in defaults:
                section.page_height = Cm(defaults["paper_height_cm"])

    def _detect_heading(
        self,
        paragraph: Paragraph,
        heading_levels: dict[str, dict],
    ) -> dict | None:
        style_name = paragraph.style.name or ""
        if "Heading" in style_name or "heading" in style_name:
            for digit in style_name:
                if digit.isdigit() and digit in heading_levels:
                    return heading_levels[digit]
            return heading_levels.get("1")

        text = paragraph.text.strip()
        if not text:
            return None

        if _HEADING_PATTERN.match(text):
            if text.startswith("第") or re.match(r"^[一二三四五六七八九十]+[、.]", text):
                return heading_levels.get("1")
            if re.match(r"^\d+[、.．]", text) or re.match(r"^[（(]\d+[)）]", text):
                return heading_levels.get("2")

        all_bold = paragraph.runs and all(
            run.bold for run in paragraph.runs if run.text.strip()
        )
        if all_bold and len(text) < 50:
            return heading_levels.get("2")

        return None

    def _apply_paragraph_format(
        self,
        paragraph: Paragraph,
        heading_cfg: dict,
        defaults: dict,
    ) -> None:
        font_name = heading_cfg.get("font", defaults.get("heading_font", "黑体"))
        size_pt = heading_cfg.get("size_pt", defaults.get("heading_size_pt", 16))
        bold = heading_cfg.get("bold", True)

        for run in paragraph.runs:
            run.font.name = font_name
            run._element.rPr.rFonts.set(qn("w:eastAsia"), font_name)
            run.font.size = Pt(size_pt)
            run.font.bold = bold

        self._apply_line_spacing(paragraph, defaults)

    def _apply_body_format(self, paragraph: Paragraph, defaults: dict) -> None:
        font_name = defaults.get("body_font", "宋体")
        size_pt = defaults.get("body_size_pt", 14)

        for run in paragraph.runs:
            run.font.name = font_name
            rpr = run._element.get_or_add_rPr()
            rfonts = rpr.find(qn("w:rFonts"))
            if rfonts is None:
                from docx.oxml import OxmlElement
                rfonts = OxmlElement("w:rFonts")
                rpr.insert(0, rfonts)
            rfonts.set(qn("w:eastAsia"), font_name)
            run.font.size = Pt(size_pt)

        self._apply_line_spacing(paragraph, defaults)

    def _apply_line_spacing(self, paragraph: Paragraph, defaults: dict) -> None:
        spacing = defaults.get("line_spacing")
        if spacing is not None:
            paragraph.paragraph_format.line_spacing = spacing
