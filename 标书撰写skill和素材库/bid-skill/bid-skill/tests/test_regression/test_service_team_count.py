"""回归测试: 服务团队 Builder 生成的 action 数量与需求不匹配。

场景: ServiceTeamBuilder 应根据岗位数量生成对应行数的 table_actions，
数量不足或严重超出都应被断言捕获。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.generation.builder_assertions import BuilderAssertionRunner


def test_service_team_zero_actions_error():
    """required_fields 非空但 render_plan 无任何 action 时应报 error。"""
    runner = BuilderAssertionRunner()

    block = {
        "block_id": "service_team",
        "paragraph_start": 100,
        "paragraph_end": 130,
        "tables": [
            {"table_index": 8, "rows": [[""] * 4 for _ in range(6)]}
        ],
    }

    render_plan = {
        "paragraph_actions": [],
        "table_actions": [],
        "image_insertions": [],
    }

    context = {
        "required_fields": ["project_manager", "tech_lead", "dev_1", "dev_2"],
        "covered_fields": [],
    }
    result = runner.check(render_plan=render_plan, block=block, context=context)
    errors = [v for v in result.violations if v.severity == "error"]
    assert len(errors) >= 1, f"Expected error for zero actions with required fields, got {result.violations}"


def test_service_team_full_coverage_passes():
    """所有 required_fields 都被覆盖时不应报 field_coverage error。"""
    runner = BuilderAssertionRunner()

    block = {
        "block_id": "service_team",
        "paragraph_start": 100,
        "paragraph_end": 130,
        "tables": [
            {"table_index": 8, "rows": [[""] * 4 for _ in range(6)]}
        ],
    }

    render_plan = {
        "paragraph_actions": [],
        "table_actions": [
            {"anchor_id": f"t-8-{r}-0", "table_index": 8, "row_index": r,
             "col_index": 0, "value": f"成员{r}", "status": "ready"}
            for r in range(1, 5)
        ],
        "image_insertions": [],
    }

    context = {
        "required_fields": ["project_manager", "tech_lead", "dev_1", "dev_2"],
        "covered_fields": ["project_manager", "tech_lead", "dev_1", "dev_2"],
    }
    result = runner.check(render_plan=render_plan, block=block, context=context)
    field_errors = [v for v in result.violations
                    if v.severity == "error" and v.rule_name == "field_coverage"]
    assert len(field_errors) == 0, f"Unexpected field coverage errors: {field_errors}"
