"""回归测试: 图片插入到目录区域检测。

场景: Builder 将 image_insertion 指向目录段落，
导致目录页出现异物图片。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.quality.rehearsal import FillActionRehearsal


def _make_tender_with_toc():
    paragraphs = []
    for i in range(100):
        if i < 5:
            text = ["目录", "第一章......1", "第二章......5", "第三章......10", "第四章......15"][i]
        else:
            text = f"正文段落 {i}"
        paragraphs.append({"paragraph_index": i, "raw_text": text, "text": text})
    return {
        "template_paragraphs": paragraphs,
        "template_tables": [],
    }


def test_image_in_toc_detected():
    """image_insertion 指向目录段落时应触发 context_mismatch 警告。"""
    parsed = _make_tender_with_toc()
    rehearsal = FillActionRehearsal(tender_parsed=parsed)
    actions = [
        {
            "anchor_id": "p-0",
            "field_name": "company_logo",
            "value": "logo.png",
            "target_type": "image_insertion",
            "metadata": {"paragraph_index": 0},
        }
    ]
    report = rehearsal.rehearse(actions)
    mismatches = [i for i in report.issues if i.issue_type == "context_mismatch"]
    assert len(mismatches) > 0, "Should detect image insertion in TOC area"


def test_image_in_body_passes():
    """image_insertion 指向正文段落时不应触发 context_mismatch。"""
    parsed = _make_tender_with_toc()
    rehearsal = FillActionRehearsal(tender_parsed=parsed)
    actions = [
        {
            "anchor_id": "p-50",
            "field_name": "team_photo",
            "value": "team.png",
            "target_type": "image_insertion",
            "metadata": {"paragraph_index": 50},
        }
    ]
    report = rehearsal.rehearse(actions)
    mismatches = [i for i in report.issues if i.issue_type == "context_mismatch"]
    assert len(mismatches) == 0
