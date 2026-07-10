import json
from pathlib import Path

import pytest

from app.contracts.schema_loader import SchemaLoader


def test_loader_lists_available_schemas():
    loader = SchemaLoader()
    names = loader.list_schemas()
    assert "basic_info" in names


def test_loader_raises_on_unknown_schema():
    loader = SchemaLoader()
    with pytest.raises(KeyError):
        loader.validate({"foo": 1}, "no_such_schema")


REAL_PROJECTS = [
    "农行上海分公司招标文件正文",
    "20230908 中国进出口银行深圳分行采购2023年度资产类押品外部评估服务 竞争性磋商文件（出售稿）(1)",
    "【竞争性磋商文件】中国银行股份有限公司江西省分行外部评估合作机构选型入围项目",
    "技术交流文件发售稿-国家开发银行天津市分行2026年抵债资产价值评估项目",
]
OUTPUT_ROOT = Path(__file__).resolve().parents[2] / "output"


@pytest.mark.parametrize("project", REAL_PROJECTS)
@pytest.mark.parametrize("schema_name,filename", [
    ("requirements_spec", "requirements_spec.json"),
    ("materials", "materials.json"),
    ("search_config", "search_config.json"),
    ("content_overrides", "content_overrides.json"),
    ("basic_info", "basic_info.json"),
])
def test_real_project_passes_schema(project, schema_name, filename):
    file_path = OUTPUT_ROOT / project / filename
    if not file_path.exists():
        pytest.skip(f"missing {file_path}")
    data = json.loads(file_path.read_text(encoding="utf-8"))
    loader = SchemaLoader()
    errors = loader.validate(data, schema_name)
    assert not errors, f"{project}/{filename} should pass {schema_name} schema:\n" + "\n".join(errors)


@pytest.mark.parametrize("project", REAL_PROJECTS)
def test_real_project_material_selection(project):
    file_path = OUTPUT_ROOT / project / "material_selection.json"
    if not file_path.exists():
        pytest.skip(f"missing {file_path}")
    data = json.loads(file_path.read_text(encoding="utf-8"))
    loader = SchemaLoader()
    errors = loader.validate(data, "material_selection")
    assert not errors, f"{project}/material_selection.json should pass material_selection schema:\n" + "\n".join(errors)
