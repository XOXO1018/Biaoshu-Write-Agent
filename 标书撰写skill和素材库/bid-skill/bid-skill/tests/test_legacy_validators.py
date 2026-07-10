"""Verify pipeline_schemas.py exports still work after schema migration."""
import sys
from pathlib import Path

import pytest

BID_SKILL_ROOT = Path(__file__).resolve().parents[1]
if str(BID_SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(BID_SKILL_ROOT))


def test_validate_pipeline_inputs_still_importable():
    """run_bid_pipeline.py depends on this function name and signature."""
    from app.contracts.pipeline_schemas import validate_pipeline_inputs
    assert callable(validate_pipeline_inputs)


def test_attachment_standard_keys_still_exported():
    """Multiple modules import this constant."""
    from app.contracts.pipeline_schemas import ATTACHMENT_STANDARD_KEYS
    assert isinstance(ATTACHMENT_STANDARD_KEYS, frozenset)
    assert "company_license" in ATTACHMENT_STANDARD_KEYS
    assert "team_cert_pages" in ATTACHMENT_STANDARD_KEYS
    assert len(ATTACHMENT_STANDARD_KEYS) >= 27


def test_content_override_modes_still_exported():
    from app.contracts.pipeline_schemas import CONTENT_OVERRIDE_MODES
    assert isinstance(CONTENT_OVERRIDE_MODES, frozenset)
    assert "content_compose" in CONTENT_OVERRIDE_MODES
    assert "skip" in CONTENT_OVERRIDE_MODES


def test_validate_basic_info_delegates_to_schema():
    from app.contracts.pipeline_schemas import validate_basic_info
    assert validate_basic_info({"project_name": "x", "bid_no": "y"}) == []
    errors = validate_basic_info({"project_name": "x"})  # missing bid_no
    assert errors
    assert any("bid_no" in e for e in errors)


def test_validate_search_config_delegates_to_schema():
    from app.contracts.pipeline_schemas import validate_search_config
    # Valid empty mapping
    assert validate_search_config({
        "parse_run_id": "abc",
        "section_material_mapping": [],
    }) == []
    # Invalid: section_material_mapping as dict instead of list
    errors = validate_search_config({
        "parse_run_id": "abc",
        "section_material_mapping": {"section-1": {}},
    })
    assert errors


def test_validate_materials_delegates_to_schema():
    from app.contracts.pipeline_schemas import validate_materials
    assert validate_materials({"parse_run_id": "abc", "attachments": {}}) == []
    errors = validate_materials({"attachments": {}})  # missing parse_run_id
    assert errors


def test_validate_content_overrides_delegates_to_schema():
    from app.contracts.pipeline_schemas import validate_content_overrides
    # Top-level must be list
    assert validate_content_overrides([]) == []
    errors = validate_content_overrides({"overrides": []})  # wrong shape
    assert errors


def test_validate_pipeline_inputs_aggregates():
    from app.contracts.pipeline_schemas import validate_pipeline_inputs
    errors = validate_pipeline_inputs(
        basic_info={"project_name": "x", "bid_no": "y"},
        requirements_spec={
            "parse_run_id": "abc",
            "project_info": {"name": "x", "bid_no": "y"},
            "section_requirements": [],
        },
        search_config={"parse_run_id": "abc", "section_material_mapping": []},
        materials={"parse_run_id": "abc", "attachments": {}},
        content_overrides=[],
    )
    assert errors == []


def test_pre_pipeline_check_imports_from_pipeline_schemas():
    """ATTACHMENT_STANDARD_KEYS should NOT be redefined in pre_pipeline_check.py."""
    import importlib
    import sys as _sys
    # Add scripts/ to path
    scripts_dir = BID_SKILL_ROOT / "scripts"
    if str(scripts_dir) not in _sys.path:
        _sys.path.insert(0, str(scripts_dir))
    import pre_pipeline_check  # noqa: F401
    # Verify the constant comes from the single source of truth
    from app.contracts.pipeline_schemas import ATTACHMENT_STANDARD_KEYS as SSOT_KEYS
    assert pre_pipeline_check.ATTACHMENT_STANDARD_KEYS is SSOT_KEYS, (
        "pre_pipeline_check.ATTACHMENT_STANDARD_KEYS must be the SAME object as the one in pipeline_schemas "
        "(use `from app.contracts.pipeline_schemas import ATTACHMENT_STANDARD_KEYS`)"
    )
