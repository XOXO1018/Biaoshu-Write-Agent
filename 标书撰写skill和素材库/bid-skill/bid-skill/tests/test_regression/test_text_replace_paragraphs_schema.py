"""回归测试: content_overrides text_replace schema 接受 paragraphs+anchor 形式。

历史 bug（2026-05-24 中信银行押品评估项目）：
- _apply_section_overrides 实现读 `paragraphs` 字段，按 anchor_idx + offset 替换段落
- schema 旧版要求 `find` + `replace` 字段，与实现不一致
- 结果按段落 paragraph_index 替换文字的 override 会被 schema 拒绝
- 修复后：schema 用 anyOf 同时接受 (find+replace) 和 (paragraphs+anchor_paragraph_index) 两种形式
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.contracts.pipeline_schemas import validate_content_overrides


def test_text_replace_with_paragraphs_anchor_passes():
    """text_replace 使用 paragraphs + anchor_paragraph_index 应通过 schema。"""
    data = [
        {
            "section_id": "section-451-p452",
            "mode": "text_replace",
            "anchor_paragraph_index": 452,
            "paragraphs": ["致：中信银行股份有限公司深圳分行"],
            "paragraph_range_start": 452,
            "paragraph_range_end": 452,
        }
    ]
    errors = validate_content_overrides(data)
    assert not errors, f"Expected no errors for paragraphs+anchor form, got: {errors}"


def test_text_replace_with_find_replace_passes():
    """text_replace 用旧的 find+replace 形式仍应通过（向后兼容）。"""
    data = [
        {
            "section_id": "any",
            "mode": "text_replace",
            "find": "（招标人名称）",
            "replace": "中信银行股份有限公司深圳分行",
        }
    ]
    errors = validate_content_overrides(data)
    assert not errors, f"Expected find+replace form still valid, got: {errors}"


def test_text_replace_missing_both_forms_fails():
    """text_replace 既无 paragraphs+anchor 也无 find+replace 时应被 schema 拒绝。"""
    data = [
        {
            "section_id": "broken",
            "mode": "text_replace",
            # 故意只给 paragraphs 不给 anchor_paragraph_index
            "paragraphs": ["xxx"],
        }
    ]
    errors = validate_content_overrides(data)
    assert errors, "Expected schema to reject text_replace lacking required fields"


def test_content_compose_unaffected():
    """content_compose 模式仍要求 paragraphs（与本次 schema 修改无关，确认不受牵连）。"""
    data = [
        {
            "section_id": "section-498",
            "mode": "content_compose",
            "paragraphs": ["售后服务方案内容"],
            "anchor_paragraph_index": 498,
        }
    ]
    errors = validate_content_overrides(data)
    assert not errors, f"content_compose with paragraphs should pass, got: {errors}"
