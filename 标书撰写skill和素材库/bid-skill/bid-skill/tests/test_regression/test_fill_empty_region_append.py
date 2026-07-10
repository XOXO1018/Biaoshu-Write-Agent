"""回归测试: fill_empty_region 在 region 内无空段落时应追加到 anchor 之后。

历史 bug（2026-05-24 中信银行押品评估项目）：
- 模板每个 service_plan 子章节（如"四、售后服务方案"）只有 1 个标题段落
- ServicePlanBuilder toc_skip 不产 action；content_overrides 用 content_compose mode
- _apply_fill_empty_region_by_ref 寻找空段落区域，但 region 中段落都非空（标题）
- 旧实现直接 `return`，导致 service_plan 三章节文字完全没插入
- 修复后：region_paras 为空时改为在 anchor 段落之后追加新段落
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from docx import Document

from app.generation.minimal_docx_editor import MinimalDocxEditor


@dataclass
class _FakeAction:
    """简化的 FillAction，仅含 fill_empty_region 必需字段。"""
    value: str
    metadata: dict[str, Any]
    target_type: str = "paragraph"
    status: str = "ready"
    field_name: str = "test_field"
    anchor_id: str = "p-0"
    anchor_text: str = ""
    preserve_underline: bool = False
    reason: str | None = None


def _build_doc_with_non_empty_anchor() -> tuple[Document, dict]:
    """模拟单标题段落 block：anchor 段非空，region 内无空段。"""
    doc = Document()
    # para 0 = 标题（非空，作为 anchor）
    anchor_para = doc.add_paragraph("四、售后服务方案")
    # para 1 = 下一章节标题（非空），但仍在 region 内
    doc.add_paragraph("五、增值服务方案")
    para_ref = {0: anchor_para, 1: doc.paragraphs[1]}
    return doc, para_ref


def test_append_when_no_empty_region():
    """region 内无空段落时，编辑器应在 anchor 之后追加内容段落。"""
    doc, para_ref = _build_doc_with_non_empty_anchor()
    editor = MinimalDocxEditor()

    action = _FakeAction(
        value="一、售后服务总体原则\n本方案围绕押品评估服务全生命周期设计\n",
        metadata={
            "paragraph_index": 0,
            "render_mode": "fill_empty_region",
            "region_start": 0,
            "region_end": 1,
        },
    )
    editor._apply_fill_empty_region_by_ref(doc, action, para_ref)

    texts = [p.text for p in doc.paragraphs]
    assert "一、售后服务总体原则" in texts, (
        f"Expected appended content paragraph, got texts={texts}"
    )
    # 标题段必须保持不变
    assert texts[0] == "四、售后服务方案"
    # 追加的段落应在标题之后、下一章节之前
    idx_title = texts.index("四、售后服务方案")
    idx_appended = texts.index("一、售后服务总体原则")
    idx_next = texts.index("五、增值服务方案")
    assert idx_title < idx_appended < idx_next, (
        f"Append order wrong: title={idx_title}, appended={idx_appended}, next={idx_next}"
    )


def test_fill_empty_region_with_empty_para_still_works():
    """region 有空段落时仍走原有路径（填空段落而非追加）。"""
    doc = Document()
    doc.add_paragraph("四、售后服务方案")
    empty_para = doc.add_paragraph("")  # 空段落
    para_ref = {0: doc.paragraphs[0], 1: empty_para}

    editor = MinimalDocxEditor()
    action = _FakeAction(
        value="售后方案内容",
        metadata={
            "paragraph_index": 0,
            "render_mode": "fill_empty_region",
            "region_start": 0,
            "region_end": 1,
        },
    )
    editor._apply_fill_empty_region_by_ref(doc, action, para_ref)

    texts = [p.text for p in doc.paragraphs]
    # 空段被填，无新增段落
    assert "售后方案内容" in texts
    assert "四、售后服务方案" in texts
    assert len(texts) == 2, f"Expected 2 paragraphs (filled, not appended), got {len(texts)}: {texts}"
