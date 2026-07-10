from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "configs"
DEFAULT_CONFIG_PATH = CONFIG_DIR / "project.json"
LOCAL_CONFIG_PATH = CONFIG_DIR / "local_paths.json"


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _pick(config: dict[str, Any], key: str, default: str | None = None) -> str | None:
    env_key = f"BID_{key.upper()}"
    if os.getenv(env_key):
        return os.getenv(env_key)
    value = config.get(key)
    if value not in {None, ""}:
        return str(value)
    return default


class ProjectSettings:
    def __init__(self) -> None:
        base = _load_json(DEFAULT_CONFIG_PATH)
        local = _load_json(LOCAL_CONFIG_PATH)
        merged = {**base, **local}

        workspace_root = PROJECT_ROOT.parent
        self.project_root = PROJECT_ROOT
        self.output_dir = Path(_pick(merged, "output_dir", str(PROJECT_ROOT / "output")))
        self.tender_sample_path = Path(_pick(merged, "tender_sample_path", str(workspace_root / "samples" / "招标文件正文.docx")))
        self.material_library_root = Path(_pick(merged, "material_library_root", str(workspace_root / "素材库")))
        self.enterprise_profile_sample_path = Path(_pick(merged, "enterprise_profile_sample_path", str(PROJECT_ROOT / "data" / "samples" / "enterprise_profile.json")))
        self.disclosure_mode = _pick(merged, "disclosure_mode", "conservative_none")
        self.skip_shareholder_expansion = (_pick(merged, "skip_shareholder_expansion", "true") or "true").lower() == "true"
        self.experience_type = _pick(merged, "experience_type", "房产土地")
        self.financial_report_version = _pick(merged, "financial_report_version", "已调整")


settings = ProjectSettings()
