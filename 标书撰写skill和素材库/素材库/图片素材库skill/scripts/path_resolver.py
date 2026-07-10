#!/usr/bin/env python3
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
SCAFFOLD_ROOT = SCRIPT_DIR.parent
CONFIG_DIR = SCAFFOLD_ROOT / "config"
DEFAULTS_PATH = CONFIG_DIR / "defaults.json"

ENV_MANIFEST = "IMAGE_MATERIAL_MANIFEST"
ENV_LIBRARY_ROOT = "IMAGE_MATERIAL_LIBRARY_ROOT"
ENV_DATA_ROOT = "IMAGE_MATERIAL_DATA_ROOT"
ENV_CORE_INFO_ROOT = "IMAGE_MATERIAL_CORE_INFO_ROOT"
ENV_STYLE_ROOT = "IMAGE_MATERIAL_STYLE_ROOT"


@dataclass
class ResolvedPaths:
    scaffold_root: Path
    library_root: Path
    core_info_root: Path
    style_root: Path
    data_root: Path
    indexes_root: Path
    runs_root: Path
    reports_root: Path
    cache_root: Path
    manifest_path: Optional[Path]
    defaults_path: Path


def _load_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _norm_path(value: Optional[str], *, base: Optional[Path] = None) -> Optional[Path]:
    if not value:
        return None
    path = Path(value)
    if not path.is_absolute() and base is not None:
        path = (base / path).resolve()
    return path


def load_defaults(defaults_path: Optional[Path] = None) -> Dict[str, Any]:
    path = defaults_path or DEFAULTS_PATH
    defaults = _load_json(path)
    return defaults or {
        "dir_names": {
            "core_info": "00_公司核心信息",
            "style": "14_投标保证金及银行材料",
            "data": "图片素材库数据",
            "indexes": "indexes",
            "runs": "llm_review_runs",
            "reports": "reports",
            "cache": "cache"
        }
    }


def _extract_asset_library_config(manifest: Dict[str, Any]) -> Dict[str, Any]:
    if "asset_library" in manifest and isinstance(manifest["asset_library"], dict):
        return manifest["asset_library"]
    return manifest


def resolve_paths(
    manifest_path: Optional[str] = None,
    library_root: Optional[str] = None,
    data_root: Optional[str] = None,
    core_info_root: Optional[str] = None,
    style_root: Optional[str] = None,
    defaults_path: Optional[str] = None,
) -> ResolvedPaths:
    defaults_file = Path(defaults_path).resolve() if defaults_path else DEFAULTS_PATH
    defaults = load_defaults(defaults_file)
    dir_names = defaults.get("dir_names", {})

    manifest_env = os.environ.get(ENV_MANIFEST)
    manifest_file = Path(manifest_path or manifest_env).resolve() if (manifest_path or manifest_env) else None
    manifest: Dict[str, Any] = {}
    manifest_base: Optional[Path] = None
    if manifest_file and manifest_file.exists():
        manifest = _extract_asset_library_config(_load_json(manifest_file))
        manifest_base = manifest_file.parent

    env_library_root = os.environ.get(ENV_LIBRARY_ROOT)
    env_data_root = os.environ.get(ENV_DATA_ROOT)
    env_core_info_root = os.environ.get(ENV_CORE_INFO_ROOT)
    env_style_root = os.environ.get(ENV_STYLE_ROOT)

    resolved_library_root = (
        _norm_path(library_root)
        or _norm_path(env_library_root)
        or _norm_path(manifest.get("library_root"), base=manifest_base)
        or (manifest_base.parent if manifest_base is not None else None)
    )
    if resolved_library_root is None:
        raise FileNotFoundError("未能解析素材库根目录，请通过 manifest、环境变量或 --root 显式提供 library_root")

    resolved_data_root = (
        _norm_path(data_root)
        or _norm_path(env_data_root)
        or _norm_path(manifest.get("data_root"), base=manifest_base)
        or (resolved_library_root / dir_names.get("data", "图片素材库数据"))
    )

    resolved_core_info_root = (
        _norm_path(core_info_root)
        or _norm_path(env_core_info_root)
        or _norm_path(manifest.get("core_info_root"), base=manifest_base)
        or (resolved_library_root / dir_names.get("core_info", "00_公司核心信息"))
    )

    resolved_style_root = (
        _norm_path(style_root)
        or _norm_path(env_style_root)
        or _norm_path(manifest.get("style_root"), base=manifest_base)
        or (resolved_library_root / dir_names.get("style", "14_投标保证金及银行材料"))
    )

    indexes_root = resolved_data_root / dir_names.get("indexes", "indexes")
    runs_root = indexes_root / dir_names.get("runs", "llm_review_runs")
    reports_root = resolved_data_root / dir_names.get("reports", "reports")
    cache_root = resolved_data_root / dir_names.get("cache", "cache")

    return ResolvedPaths(
        scaffold_root=SCAFFOLD_ROOT,
        library_root=resolved_library_root,
        core_info_root=resolved_core_info_root,
        style_root=resolved_style_root,
        data_root=resolved_data_root,
        indexes_root=indexes_root,
        runs_root=runs_root,
        reports_root=reports_root,
        cache_root=cache_root,
        manifest_path=manifest_file,
        defaults_path=defaults_file,
    )


def build_manifest_template() -> Dict[str, Any]:
    return {
        "manifest_version": "1.0",
        "asset_library": {
            "library_root": "..",
            "core_info_root": "../00_公司核心信息",
            "style_root": "../14_投标保证金及银行材料",
            "data_root": "../图片素材库数据"
        }
    }
