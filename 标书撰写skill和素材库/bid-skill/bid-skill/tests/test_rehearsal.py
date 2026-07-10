"""fill_actions 预演引擎单元测试。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.quality.rehearsal import FillActionRehearsal, RehearsalReport


def _make_tender_parsed(num_paragraphs=300, tables=None):
    paragraphs = []
    for i in range(num_paragraphs):
        text = ""
        if i == 0:
            text = "目录"
        elif i == 1:
            text = "第一章 投标函......1"
        elif i == 2:
            text = "第二章 技术方案......5"
        elif i == 100:
            text = "服务团队"
        elif i == 200:
            text = "技术要求与服务内容"
        paragraphs.append({"paragraph_index": i, "raw_text": text, "text": text})

    if tables is None:
        tables = [
            {"table_index": 5, "rows": [[""] * 6 for _ in range(4)]},
            {"table_index": 10, "rows": [[""] * 3 for _ in range(3)]},
        ]

    return {
        "template_paragraphs": paragraphs,
        "template_tables": tables,
    }


class TestTargetExists:
    def test_valid_paragraph_target_passes(self):
        parsed = _make_tender_parsed()
        rehearsal = FillActionRehearsal(tender_parsed=parsed)
        actions = [
            {"anchor_id": "p-100", "field_name": "title", "value": "服务团队",
             "target_type": "paragraph", "metadata": {"paragraph_index": 100}}
        ]
        report = rehearsal.rehearse(actions)
        errors = [i for i in report.issues if i.severity == "error" and i.issue_type == "target_missing"]
        assert len(errors) == 0

    def test_missing_paragraph_target_fails(self):
        parsed = _make_tender_parsed(num_paragraphs=50)
        rehearsal = FillActionRehearsal(tender_parsed=parsed)
        actions = [
            {"anchor_id": "p-999", "field_name": "title", "value": "内容",
             "target_type": "paragraph", "metadata": {"paragraph_index": 999}}
        ]
        report = rehearsal.rehearse(actions)
        errors = [i for i in report.issues if i.severity == "error"]
        assert len(errors) > 0

    def test_valid_table_target_passes(self):
        parsed = _make_tender_parsed()
        rehearsal = FillActionRehearsal(tender_parsed=parsed)
        actions = [
            {"anchor_id": "t-5-1-0", "field_name": "cell", "value": "张三",
             "target_type": "table_cell", "metadata": {"table_index": 5, "row_index": 1, "col_index": 0}}
        ]
        report = rehearsal.rehearse(actions)
        errors = [i for i in report.issues if i.severity == "error"]
        assert len(errors) == 0

    def test_missing_table_target_fails(self):
        parsed = _make_tender_parsed()
        rehearsal = FillActionRehearsal(tender_parsed=parsed)
        actions = [
            {"anchor_id": "t-99-0-0", "field_name": "cell", "value": "内容",
             "target_type": "table_cell", "metadata": {"table_index": 99, "row_index": 0, "col_index": 0}}
        ]
        report = rehearsal.rehearse(actions)
        errors = [i for i in report.issues if i.severity == "error"]
        assert len(errors) > 0


class TestTableOOB:
    def test_row_out_of_bounds(self):
        parsed = _make_tender_parsed()
        rehearsal = FillActionRehearsal(tender_parsed=parsed)
        actions = [
            {"anchor_id": "t-5-10-0", "field_name": "cell", "value": "内容",
             "target_type": "table_cell", "metadata": {"table_index": 5, "row_index": 10, "col_index": 0}}
        ]
        report = rehearsal.rehearse(actions)
        errors = [i for i in report.issues if i.severity == "error"]
        assert len(errors) > 0

    def test_col_out_of_bounds(self):
        parsed = _make_tender_parsed()
        rehearsal = FillActionRehearsal(tender_parsed=parsed)
        actions = [
            {"anchor_id": "t-5-0-20", "field_name": "cell", "value": "内容",
             "target_type": "table_cell", "metadata": {"table_index": 5, "row_index": 0, "col_index": 20}}
        ]
        report = rehearsal.rehearse(actions)
        errors = [i for i in report.issues if i.severity == "error"]
        assert len(errors) > 0


class TestContextMismatch:
    def test_action_targeting_toc_warns(self):
        parsed = _make_tender_parsed()
        rehearsal = FillActionRehearsal(tender_parsed=parsed)
        actions = [
            {"anchor_id": "p-0", "field_name": "content", "value": "公司简介内容",
             "target_type": "paragraph", "metadata": {"paragraph_index": 0}}
        ]
        report = rehearsal.rehearse(actions)
        warnings = [i for i in report.issues if i.issue_type == "context_mismatch"]
        assert len(warnings) > 0

    def test_action_targeting_normal_paragraph_passes(self):
        parsed = _make_tender_parsed()
        rehearsal = FillActionRehearsal(tender_parsed=parsed)
        actions = [
            {"anchor_id": "p-100", "field_name": "content", "value": "服务团队介绍",
             "target_type": "paragraph", "metadata": {"paragraph_index": 100}}
        ]
        report = rehearsal.rehearse(actions)
        mismatches = [i for i in report.issues if i.issue_type == "context_mismatch"]
        assert len(mismatches) == 0


class TestImageOverload:
    def test_many_images_same_anchor_warns(self):
        parsed = _make_tender_parsed()
        rehearsal = FillActionRehearsal(tender_parsed=parsed)
        actions = [
            {"anchor_id": "p-100", "field_name": f"img_{i}", "value": f"img_{i}.png",
             "target_type": "image_insertion", "metadata": {"paragraph_index": 100}}
            for i in range(25)
        ]
        report = rehearsal.rehearse(actions)
        overloads = [i for i in report.issues if i.issue_type == "image_overload"]
        assert len(overloads) > 0
