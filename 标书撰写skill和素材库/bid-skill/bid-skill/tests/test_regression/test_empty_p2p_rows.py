"""回归测试: P2P 表格空行检测。

场景: P2PResponseBuilder 生成的 table_actions 中 row_index 超出实际表格行数，
导致 MinimalDocxEditor 静默跳过，最终表格出现空行。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.generation.builder_assertions import BuilderAssertionRunner


def test_p2p_row_oob_detected():
    """table_actions 中 row_index 超出表格实际行数时应报 error。"""
    runner = BuilderAssertionRunner()

    block = {
        "block_id": "p2p_response",
        "paragraph_start": 50,
        "paragraph_end": 80,
        "tables": [
            {"table_index": 3, "rows": [[""] * 5 for _ in range(4)]}
        ],
    }

    render_plan = {
        "paragraph_actions": [],
        "table_actions": [
            {
                "anchor_id": "t-3-10-0",
                "table_index": 3,
                "row_index": 10,
                "col_index": 0,
                "value": "响应内容",
                "status": "ready",
            }
        ],
        "image_insertions": [],
    }

    context = {"required_fields": [], "covered_fields": []}
    result = runner.check(render_plan=render_plan, block=block, context=context)
    errors = [v for v in result.violations if v.severity == "error"]
    assert len(errors) >= 1, f"Expected at least 1 error for OOB row, got {errors}"


def test_p2p_valid_row_passes():
    """row_index 在合法范围内不应报 error。"""
    runner = BuilderAssertionRunner()

    block = {
        "block_id": "p2p_response",
        "paragraph_start": 50,
        "paragraph_end": 80,
        "tables": [
            {"table_index": 3, "rows": [[""] * 5 for _ in range(4)]}
        ],
    }

    render_plan = {
        "paragraph_actions": [],
        "table_actions": [
            {
                "anchor_id": "t-3-2-1",
                "table_index": 3,
                "row_index": 2,
                "col_index": 1,
                "value": "满足",
                "status": "ready",
            }
        ],
        "image_insertions": [],
    }

    context = {"required_fields": [], "covered_fields": []}
    result = runner.check(render_plan=render_plan, block=block, context=context)
    errors = [v for v in result.violations if v.severity == "error"]
    assert len(errors) == 0, f"Unexpected errors: {errors}"
