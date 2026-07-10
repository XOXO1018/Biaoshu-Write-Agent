"""统一加载和应用 JSON Schema 的入口。"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, ValidationError

SCHEMA_DIR = Path(__file__).parent / "schemas"


class SchemaValidationFailed(Exception):
    """schema 校验失败，包含全部错误信息。"""

    def __init__(self, schema_name: str, errors: list[str]):
        self.schema_name = schema_name
        self.errors = errors
        super().__init__(
            f"Schema '{schema_name}' validation failed with {len(errors)} error(s):\n"
            + "\n".join(f"  - {e}" for e in errors)
        )


@lru_cache(maxsize=32)
def _load_schema(name: str) -> dict[str, Any]:
    """模块级缓存：所有 SchemaLoader 实例共享同一份 schema 字典。"""
    path = SCHEMA_DIR / f"{name}.schema.json"
    if not path.exists():
        raise KeyError(f"Unknown schema: {name} (looked at {path})")
    return json.loads(path.read_text(encoding="utf-8"))


class SchemaLoader:
    def list_schemas(self) -> list[str]:
        return sorted(p.stem.replace(".schema", "") for p in SCHEMA_DIR.glob("*.schema.json"))

    def validate(self, data: Any, schema_name: str) -> list[str]:
        """返回错误描述列表。空列表 = 通过。"""
        schema = _load_schema(schema_name)
        validator = Draft202012Validator(schema)
        errors = list(validator.iter_errors(data))
        return [self._format_error(e) for e in errors]

    def validate_or_raise(self, data: Any, schema_name: str) -> None:
        errors = self.validate(data, schema_name)
        if errors:
            raise SchemaValidationFailed(schema_name, errors)

    @staticmethod
    def _format_error(err: ValidationError) -> str:
        path = "/".join(str(p) for p in err.absolute_path) or "<root>"
        return f"at {path}: {err.message}"
