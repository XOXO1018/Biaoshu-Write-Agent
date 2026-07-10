"""素材库 skill 检索适配器

封装 image_registry.jsonl / evidence_groups.jsonl 的检索能力，
供 MaterialLibraryProfileLoader 直接调用，替代硬编码 glob。

评分逻辑复用自 素材库/图片素材库skill/scripts/search_image_registry.py。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class SkillSearchAdapter:
    def __init__(self, library_root: str | Path, indexes_root: str | Path | None = None) -> None:
        self.library_root = Path(library_root)
        if indexes_root:
            self.indexes_root = Path(indexes_root)
        else:
            self.indexes_root = self.library_root / "图片素材库数据" / "indexes"
        self._registry: list[dict] | None = None
        self._groups: list[dict] | None = None

    @property
    def registry(self) -> list[dict]:
        if self._registry is None:
            self._registry = self._load_jsonl(self.indexes_root / "image_registry.jsonl")
        return self._registry

    @property
    def groups(self) -> list[dict]:
        if self._groups is None:
            self._groups = self._load_jsonl(self.indexes_root / "evidence_groups.jsonl")
        return self._groups

    # ------------------------------------------------------------------
    # 公开检索接口
    # ------------------------------------------------------------------

    def search_images(self, query: str, limit: int = 10) -> list[dict]:
        """按关键词检索图片，返回按评分排序的结果列表。

        每个结果包含 resolved_path（绝对路径）。
        """
        terms = [t.strip().lower() for t in query.split() if t.strip()]
        ranked = []
        for r in self.registry:
            s = self._score_record(r, terms)
            if s > 0:
                ranked.append((s, r))
        ranked.sort(key=lambda x: -x[0])
        results = []
        for s, r in ranked[:limit]:
            results.append({
                **r,
                "score": s,
                "resolved_path": self._resolve_path(r),
            })
        return results

    def search_groups(self, query: str, limit: int = 5) -> list[dict]:
        """按关键词检索 evidence_groups，返回分组列表。"""
        terms = [t.strip().lower() for t in query.split() if t.strip()]
        ranked = []
        for g in self.groups:
            s = self._score_group(g, terms)
            if s > 0:
                ranked.append((s, g))
        ranked.sort(key=lambda x: -x[0])
        results = []
        for s, g in ranked[:limit]:
            items = []
            for item in g.get("items", []):
                items.append({**item, "resolved_path": self._resolve_path(item)})
            results.append({
                **g,
                "score": s,
                "items": items,
            })
        return results

    def find_by_category(self, category: str, name_contains: str | list[str] = "",
                         sub_category: str = "", exclude: str = "") -> list[str]:
        """按 category 精确匹配 + 文件名关键词筛选，返回绝对路径列表。

        name_contains: 文件名必须包含的关键词（字符串或列表，列表时任一匹配即可）
        sub_category: sub_category 必须包含的关键词
        exclude: 排除包含此关键词的文件
        """
        if isinstance(name_contains, str):
            name_keywords = [name_contains] if name_contains else []
        else:
            name_keywords = name_contains

        results = []
        for r in self.registry:
            if r.get("category", "") != category:
                continue
            if sub_category and sub_category not in (r.get("sub_category", "") or ""):
                continue
            name = r.get("image_name", "")
            if name_keywords and not any(kw in name for kw in name_keywords):
                continue
            if exclude and exclude in name:
                continue
            path = self._resolve_path(r)
            if path and Path(path).exists():
                results.append(path)
        return sorted(results)

    def find_first(self, query: str) -> str:
        """检索并返回评分最高的第一张图片的路径，找不到返回空字符串。"""
        results = self.search_images(query, limit=1)
        if results:
            path = results[0]["resolved_path"]
            if path and Path(path).exists():
                return path
        return ""

    # ------------------------------------------------------------------
    # 评分逻辑（复用自 search_image_registry.py）
    # ------------------------------------------------------------------

    def _score_record(self, record: dict, terms: list[str]) -> float:
        # 收集 structured_fields 中的值用于检索
        sf_values = []
        for field_obj in (record.get("structured_fields") or {}).values():
            if isinstance(field_obj, dict):
                val = field_obj.get("value", "")
                if val and val not in {"", "待补充", "待确认", "待人工确认", "—"}:
                    sf_values.append(str(val))

        hay = " ".join([
            record.get("image_name", ""),
            record.get("content", ""),
            record.get("doc_type", ""),
            record.get("category", ""),
            record.get("sub_category", ""),
            record.get("subject_type", ""),
            record.get("subject_name", ""),
            record.get("usage_type", ""),
            record.get("reference_doc", ""),
            record.get("reference_section", ""),
            record.get("library_relative_path", ""),
            record.get("relative_path", ""),
            " ".join(record.get("keywords", [])),
            " ".join(sf_values),
        ]).lower()
        s = 0.0
        for term in terms:
            if term in hay:
                s += 1.0          # 每个关键词命中 +1 分
        if record.get("recommended"):
            s += 0.8              # 推荐素材加权
        if record.get("status") == "active":
            s += 0.4              # 有效状态加权
        if record.get("content_source") == "reference_linked":
            s += 0.3              # 有关联参考文档加权
        return s

    def _score_group(self, group: dict, terms: list[str]) -> float:
        hay = " ".join([
            group.get("evidence_group_id", ""),
            group.get("group_type", ""),
            group.get("group_name", ""),
            group.get("subject_type", ""),
            group.get("subject_name", ""),
            group.get("usage_scene", ""),
            " ".join(item.get("image_name", "") for item in group.get("items", [])),
        ]).lower()
        s = 0.0
        for term in terms:
            if term in hay:
                s += 1.0
        if group.get("recommended"):
            s += 1.0
        if group.get("status") == "active":
            s += 0.5
        return s

    # ------------------------------------------------------------------
    # 工具方法
    # ------------------------------------------------------------------

    def _resolve_path(self, record: dict) -> str:
        rel = record.get("library_relative_path") or record.get("relative_path") or ""
        if rel:
            return str(self.library_root / Path(rel.replace("\\", "/")))
        return record.get("path") or record.get("path_snapshot") or ""

    def _load_jsonl(self, path: Path) -> list[dict]:
        if not path.exists():
            return []
        records = []
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return records
