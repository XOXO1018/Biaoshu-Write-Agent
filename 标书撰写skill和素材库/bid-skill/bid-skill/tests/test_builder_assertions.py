"""断言规则单元测试。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.generation.builder_assertions import BuilderAssertionRunner, AssertionResult


class TestAnchorValidity:
    def test_valid_paragraph_index_passes(self):
        runner = BuilderAssertionRunner()
        block = {"metadata": {"paragraphs": [{"paragraph_index": 100}, {"paragraph_index": 101}]}}
        render_plan = {
            "paragraph_actions": [
                {"anchor_id": "p-100", "field_name": "stamp", "value": "公司名", "metadata": {"paragraph_index": 100}}
            ],
            "table_actions": [],
            "image_insertions": [],
        }
        result = runner.check(render_plan=render_plan, block=block, context={}, doc_type="test")
        assert not result.has_errors

    def test_invalid_paragraph_index_fails(self):
        runner = BuilderAssertionRunner()
        block = {"metadata": {"paragraphs": [{"paragraph_index": 100}]}}
        render_plan = {
            "paragraph_actions": [
                {"anchor_id": "p-999", "field_name": "stamp", "value": "公司名", "metadata": {"paragraph_index": 999}}
            ],
            "table_actions": [],
            "image_insertions": [],
        }
        result = runner.check(render_plan=render_plan, block=block, context={}, doc_type="test")
        assert result.has_errors


class TestTableBounds:
    def test_valid_table_cell_passes(self):
        runner = BuilderAssertionRunner()
        block = {"metadata": {"paragraphs": [], "tables": [{"table_index": 5, "rows": [["", ""], ["", ""]]}]}}
        render_plan = {
            "paragraph_actions": [],
            "table_actions": [
                {"anchor_id": "t-5-1-0", "field_name": "cell", "value": "val", "metadata": {"table_index": 5, "row_index": 1, "col_index": 0}}
            ],
            "image_insertions": [],
        }
        result = runner.check(render_plan=render_plan, block=block, context={}, doc_type="test")
        assert not result.has_errors

    def test_row_out_of_bounds_fails(self):
        runner = BuilderAssertionRunner()
        block = {"metadata": {"paragraphs": [], "tables": [{"table_index": 5, "rows": [["", ""]]}]}}
        render_plan = {
            "paragraph_actions": [],
            "table_actions": [
                {"anchor_id": "t-5-5-0", "field_name": "cell", "value": "val", "metadata": {"table_index": 5, "row_index": 5, "col_index": 0}}
            ],
            "image_insertions": [],
        }
        result = runner.check(render_plan=render_plan, block=block, context={}, doc_type="test")
        assert result.has_errors


class TestValueNotPath:
    def test_path_in_paragraph_fails(self):
        runner = BuilderAssertionRunner()
        block = {"metadata": {"paragraphs": [], "tables": []}}
        render_plan = {
            "paragraph_actions": [
                {"anchor_id": "p-100", "field_name": "cert", "value": r"D:\素材库\07_资质证书\ISO9001.png", "target_type": "paragraph", "metadata": {"paragraph_index": 100}}
            ],
            "table_actions": [],
            "image_insertions": [],
        }
        result = runner.check(render_plan=render_plan, block=block, context={}, doc_type="test")
        assert result.has_errors

    def test_normal_text_passes(self):
        runner = BuilderAssertionRunner()
        block = {"metadata": {"paragraphs": [], "tables": []}}
        render_plan = {
            "paragraph_actions": [
                {"anchor_id": "p-100", "field_name": "name", "value": "XX评估公司", "target_type": "paragraph", "metadata": {"paragraph_index": 100}}
            ],
            "table_actions": [],
            "image_insertions": [],
        }
        result = runner.check(render_plan=render_plan, block=block, context={}, doc_type="test")
        assert not result.has_errors


class TestStatusConsistency:
    def test_ready_with_empty_value_fails(self):
        runner = BuilderAssertionRunner()
        block = {"metadata": {"paragraphs": [], "tables": []}}
        render_plan = {
            "paragraph_actions": [
                {"anchor_id": "p-100", "field_name": "name", "value": "", "status": "ready", "metadata": {"paragraph_index": 100}}
            ],
            "table_actions": [],
            "image_insertions": [],
        }
        result = runner.check(render_plan=render_plan, block=block, context={}, doc_type="test")
        assert result.has_errors

    def test_ready_with_placeholder_warns(self):
        runner = BuilderAssertionRunner()
        block = {"metadata": {"paragraphs": [], "tables": []}}
        render_plan = {
            "paragraph_actions": [
                {"anchor_id": "p-100", "field_name": "name", "value": "【待人工确认】", "status": "ready", "metadata": {"paragraph_index": 100}}
            ],
            "table_actions": [],
            "image_insertions": [],
        }
        result = runner.check(render_plan=render_plan, block=block, context={}, doc_type="test")
        assert result.has_warnings
