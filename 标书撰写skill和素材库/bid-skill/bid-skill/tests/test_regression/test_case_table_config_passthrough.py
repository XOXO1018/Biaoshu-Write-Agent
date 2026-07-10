"""回归测试: batch_search_for_bid.build_materials 必须透传 case_table_config。

历史 bug（2026-05-24 中信银行押品评估项目）：
- material_selection.json 中配置了 performance_cases.case_table_config（cat1_table_index + column_mapping）
- build_materials 旧版只透传 case_proof_anchors + field_mapping，丢失 case_table_config
- 结果 PerformanceCasesBuilder fallback 找不到业绩表，导致业绩表渲染为空
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "scripts"))

from batch_search_for_bid import build_materials


def _make_selection_with_case_config() -> dict:
    return {
        "parse_run_id": "test_run",
        "attachments": {},
        "service_team": {"roster": []},
        "performance_cases": {
            "cat1": [
                {
                    "source_dir": "08_业绩案例/test_case",
                    "client": "测试客户",
                    "contract_title": "测试合同",
                    "contract_date": "2024-01",
                    "bank_level": "总行级",
                    "industry": "房地产评估",
                    "standard_service_type": "房地产评估服务",
                    "contact_name": "",
                    "contact_phone": "",
                }
            ],
            "cat2": [],
            "case_proof_anchors": [661],
            "case_table_config": {
                "cat1_table_index": 7,
                "column_mapping": {
                    "1": {"field": "contract_name"},
                    "2": {"field": "client"},
                    "3": {"field": "service_content"},
                },
            },
            "field_mapping": {
                "contract_name": "contract_title",
                "service_content": "standard_service_type",
            },
        },
    }


def test_case_table_config_passes_to_materials():
    """selection 中的 case_table_config 必须出现在 materials.performance_cases。"""
    selection = _make_selection_with_case_config()
    materials = build_materials(selection, registry=[], contracts=[], library_root="/tmp")
    pc = materials.get("performance_cases", {})

    assert "case_table_config" in pc, "case_table_config missing from materials.performance_cases"
    cfg = pc["case_table_config"]
    assert cfg.get("cat1_table_index") == 7, f"cat1_table_index mismatch: {cfg}"
    cm = cfg.get("column_mapping", {})
    assert cm.get("1", {}).get("field") == "contract_name", f"column_mapping mismatch: {cm}"


def test_case_proof_anchors_and_field_mapping_still_pass():
    """同时确认其他字段未受改动影响。"""
    selection = _make_selection_with_case_config()
    materials = build_materials(selection, registry=[], contracts=[], library_root="/tmp")
    pc = materials["performance_cases"]
    assert pc.get("case_proof_anchors") == [661]
    assert pc.get("field_mapping", {}).get("contract_name") == "contract_title"


def test_no_case_table_config_in_selection_does_not_inject():
    """selection 不传 case_table_config 时 materials 也不应凭空生成该字段。"""
    selection = _make_selection_with_case_config()
    del selection["performance_cases"]["case_table_config"]
    materials = build_materials(selection, registry=[], contracts=[], library_root="/tmp")
    pc = materials["performance_cases"]
    assert "case_table_config" not in pc, (
        f"case_table_config should not be injected when selection omits it; got {pc.get('case_table_config')}"
    )
