"""Pre-pipeline check refactored to use SchemaLoader."""
import json
import sys
from pathlib import Path

import pytest

# Make scripts/ importable
SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))


def _write(tmp: Path, name: str, data) -> Path:
    p = tmp / name
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return p


def test_run_checks_rejects_dict_search_config(tmp_path):
    """search_config.section_material_mapping must be list, not dict."""
    _write(tmp_path, "search_config.json", {
        "parse_run_id": "abc",
        "section_material_mapping": {"section-1": {"material_field": "company_license"}},
    })
    _write(tmp_path, "materials.json", {"parse_run_id": "abc", "attachments": {"company_license": "/abs/path.png"}})
    _write(tmp_path, "content_overrides.json", [])
    _write(tmp_path, "basic_info.json", {"project_name": "x", "bid_no": "y"})
    _write(tmp_path, "requirements_spec.json", {
        "parse_run_id": "abc",
        "project_info": {"name": "x", "bid_no": "y"},
        "section_requirements": [],
    })
    _write(tmp_path, "tender_parsed.json", {"parse_run_id": "abc"})
    _write(tmp_path, "section_ranges.json", {"sections": []})

    from pre_pipeline_check import run_checks
    result = run_checks(tmp_path)
    assert result.exit_code != 0
    assert any("section_material_mapping" in e or "search_config" in e for e in result.errors)


def test_run_checks_rejects_dict_content_overrides(tmp_path):
    """content_overrides must be list at top level, not dict."""
    _write(tmp_path, "search_config.json", {"parse_run_id": "abc", "section_material_mapping": []})
    _write(tmp_path, "materials.json", {"parse_run_id": "abc", "attachments": {"company_license": "/abs/path.png"}})
    _write(tmp_path, "content_overrides.json", {"overrides": []})  # wrong shape
    _write(tmp_path, "basic_info.json", {"project_name": "x", "bid_no": "y"})
    _write(tmp_path, "requirements_spec.json", {
        "parse_run_id": "abc",
        "project_info": {"name": "x", "bid_no": "y"},
        "section_requirements": [],
    })
    _write(tmp_path, "tender_parsed.json", {"parse_run_id": "abc"})

    from pre_pipeline_check import run_checks
    result = run_checks(tmp_path)
    assert result.exit_code != 0
    assert any("content_overrides" in e for e in result.errors)


def test_run_checks_detects_parse_run_id_mismatch(tmp_path):
    """parse_run_id must be consistent across files."""
    _write(tmp_path, "search_config.json", {"parse_run_id": "abc", "section_material_mapping": []})
    _write(tmp_path, "materials.json", {"parse_run_id": "WRONG", "attachments": {"company_license": "/abs/path.png"}})
    _write(tmp_path, "content_overrides.json", [])
    _write(tmp_path, "basic_info.json", {"project_name": "x", "bid_no": "y"})
    _write(tmp_path, "requirements_spec.json", {
        "parse_run_id": "abc",
        "project_info": {"name": "x", "bid_no": "y"},
        "section_requirements": [],
    })
    _write(tmp_path, "tender_parsed.json", {"parse_run_id": "abc"})

    from pre_pipeline_check import run_checks
    result = run_checks(tmp_path)
    assert result.exit_code != 0
    assert any("parse_run_id" in e for e in result.errors)


@pytest.mark.parametrize("project_name", [
    "农行上海分公司招标文件正文",
    "20230908 中国进出口银行深圳分行采购2023年度资产类押品外部评估服务 竞争性磋商文件（出售稿）(1)",
    "【竞争性磋商文件】中国银行股份有限公司江西省分行外部评估合作机构选型入围项目",
    "技术交流文件发售稿-国家开发银行天津市分行2026年抵债资产价值评估项目",
])
def test_run_checks_accepts_real_project(project_name):
    """All 4 historical projects must pass pre-checks."""
    src = Path(__file__).resolve().parents[2] / "output" / project_name
    if not src.exists():
        pytest.skip(f"project missing: {project_name}")
    from pre_pipeline_check import run_checks
    result = run_checks(src)

    # 已知数据质量问题：该项目的 tender_parsed.json 与下游文件的 parse_run_id 不一致，
    # 是历史数据中真实的跨文件不一致（不是 check 误报）。check 的行为正确。
    if project_name.startswith("技术交流文件发售稿"):
        assert any("parse_run_id" in e for e in result.errors), (
            "Expected parse_run_id mismatch error for this project"
        )
        return

    assert result.exit_code == 0, f"{project_name} failed:\n" + "\n".join(result.errors)
