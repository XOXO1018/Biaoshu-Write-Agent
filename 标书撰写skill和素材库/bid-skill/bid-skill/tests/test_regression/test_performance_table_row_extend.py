"""回归守护：2026-05-25 中行项目 — 业绩表 5 行只容纳 4 条 case，第 5 条「中信」被静默截断。

修复：performance_cases_builder 检测扩容需求，发出 table_row_insert action。
"""
from app.generation.builders.performance_cases_builder import PerformanceCasesBuilder
from app.quality.rehearsal import FillActionRehearsal


def _make_block_with_table(table_index: int, header: list, data_rows: list) -> dict:
    table = {
        "table_index": table_index,
        "rows": [header] + data_rows,
    }
    return {
        "block_id": "blk-67",
        "title": "附件6-7 被邀请谈判人业绩案例",
        "metadata": {
            "paragraphs": [],
            "tables": [table],
        },
    }


def test_regression_中行项目_5条业绩入表_第5条不被截断():
    builder = PerformanceCasesBuilder()
    block = _make_block_with_table(
        24,
        ["序号", "时间", "项目", "客户"],
        [["1", "", "", ""], ["2", "", "", ""], ["3", "", "", ""], ["…", "", "", ""]],
    )
    context = {
        "performance_cases": {
            "cat1": [
                {"sign_time": "2025-09", "contract_title": "中行合同", "client": "中行"},
                {"sign_time": "2025-08", "contract_title": "渤海合同", "client": "渤海"},
                {"sign_time": "2025-07", "contract_title": "交行合同", "client": "交行"},
                {"sign_time": "2025-06", "contract_title": "民生合同", "client": "民生"},
                {"sign_time": "2025-05", "contract_title": "中信合同", "client": "中信"},
            ],
            "cat2": [],
            "case_table_config": {
                "cat1_table_index": 24,
                "column_mapping": {
                    "1": {"field": "sign_time"},
                    "2": {"field": "contract_name"},
                    "3": {"field": "client"},
                },
            },
            "field_mapping": {
                "contract_name": "contract_title",
            },
        },
        "basic_info": {},
    }

    result = builder.build(block=block, mapped_fields={"company_name": "我方公司"}, field_packs={}, context=context)
    table_actions = result.render_plan["table_actions"]

    cat1_4 = [a for a in table_actions if a.get("field_name", "").startswith("cat1_4_")]
    assert len(cat1_4) >= 3, f"第 5 case 应有 ≥3 个 actions（含 seq），实际 {len(cat1_4)}"

    client_action = next(a for a in table_actions if a.get("field_name") == "cat1_4_c3")
    assert client_action["value"] == "中信"
    assert client_action["metadata"]["row_index"] == 5

    inserts = [a for a in table_actions if a.get("target_type") == "table_row_insert"]
    assert len(inserts) == 1
    assert inserts[0]["metadata"]["insert_count"] == 1


def test_regression_4条业绩刚好满_不扩容():
    builder = PerformanceCasesBuilder()
    block = _make_block_with_table(
        24,
        ["序号", "时间", "客户"],
        [["1", "", ""], ["2", "", ""], ["3", "", ""], ["…", "", ""]],
    )
    context = {
        "performance_cases": {
            "cat1": [
                {"sign_time": "2025-01", "client": "A"},
                {"sign_time": "2025-02", "client": "B"},
                {"sign_time": "2025-03", "client": "C"},
                {"sign_time": "2025-04", "client": "D"},
            ],
            "cat2": [],
            "case_table_config": {
                "cat1_table_index": 24,
                "column_mapping": {
                    "1": {"field": "sign_time"},
                    "2": {"field": "client"},
                },
            },
        },
        "basic_info": {},
    }

    result = builder.build(block=block, mapped_fields={"company_name": "X"}, field_packs={}, context=context)
    table_actions = result.render_plan["table_actions"]
    inserts = [a for a in table_actions if a.get("target_type") == "table_row_insert"]
    assert inserts == [], f"4 条 case 不应扩容，实际 {inserts}"


def test_regression_扩容action_rehearsal可拦截非法扩容():
    parsed = {
        "template_paragraphs": [],
        "template_tables": [{
            "table_index": 24,
            "rows": [["序号"]] + [["1"]] * 4,
        }],
    }
    engine = FillActionRehearsal(parsed)

    actions = [{
        "target_type": "table_row_insert",
        "anchor_id": "t-24-insert",
        "field_name": "extend",
        "value": "",
        "status": "ready",
        "metadata": {"table_index": 24, "template_row_index": 100, "insert_count": 1},
    }]
    report = engine.rehearse(actions)
    assert report.has_errors
    assert "template_row_index 100" in report.issues[0].message
