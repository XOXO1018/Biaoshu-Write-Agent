from __future__ import annotations

import json
from pathlib import Path

_SPEC_PATH = Path(__file__).resolve().parents[3] / "configs" / "attachment_spec.json"

_spec_cache: dict | None = None


def _load_spec() -> dict:
    global _spec_cache
    if _spec_cache is None:
        if _SPEC_PATH.exists():
            _spec_cache = json.loads(_SPEC_PATH.read_text(encoding="utf-8"))
        else:
            _spec_cache = {}
    return _spec_cache


def get_title_attachment_map() -> dict[str, list[str]]:
    return _load_spec().get("title_attachment_map", {})


def get_attachment_labels() -> dict[str, str]:
    return _load_spec().get("attachment_labels", {})


def get_image_width(attachment_key: str) -> float:
    rules = _load_spec().get("image_width_rules", {})
    default = rules.get("default_inches", 5.0)
    for keyword, width in rules.get("keyword_overrides", {}).items():
        if keyword in attachment_key:
            return width
    return default


def resolve_attachment_keys(title: str) -> list[str]:
    for keyword, attachment_keys in get_title_attachment_map().items():
        if keyword in title:
            return attachment_keys
    return []


def existing_attachment_image(image_path: str | None) -> bool:
    return bool(image_path and Path(image_path).exists())
