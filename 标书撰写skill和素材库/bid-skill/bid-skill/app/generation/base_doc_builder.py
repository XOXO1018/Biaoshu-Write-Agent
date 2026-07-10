from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class DocBuildResult:
    doc_type: str                          # 对应 doc_type_registry.py 中的路由键
    writer_type: str                       # 决定使用哪个 writer（paragraph_compose / table_form / attachment_compose）
    required_fields: list[str] = field(default_factory=list)   # builder 必须有值的字段，缺失时报警告
    optional_fields: list[str] = field(default_factory=list)   # 可选字段，缺失时静默跳过
    covered_fields: list[str] = field(default_factory=list)    # 本次 build 实际填充的字段列表（用于覆盖率统计）
    render_plan: dict[str, Any] = field(default_factory=dict)  # 传给 writer 的渲染指令（paragraph_actions/table_actions/image_insertions）
    metadata: dict[str, Any] = field(default_factory=dict)     # 调试信息，不影响渲染


class BaseDocBuilder:
    doc_type = "fallback_anchor_fill"
    writer_type = "content_filler_fallback"
    required_fields: list[str] = []
    optional_fields: list[str] = []

    def validate_context(self, context: dict[str, Any]) -> list[str]:
        """校验输入 context 结构，返回错误列表。空列表=通过。子类 override 添加具体规则。"""
        return []

    def build(self, *, block: dict[str, Any], mapped_fields: dict[str, str], field_packs: dict[str, dict[str, Any]], context: dict[str, Any]) -> DocBuildResult:
        raise NotImplementedError

    def make_result(
        self,
        *,
        render_plan: dict[str, Any],
        covered_fields: list[str],
        metadata: dict[str, Any] | None = None,
        required_fields: list[str] | None = None,
        optional_fields: list[str] | None = None,
    ) -> DocBuildResult:
        return DocBuildResult(
            doc_type=self.doc_type,
            writer_type=self.writer_type,
            required_fields=required_fields or list(self.required_fields),
            optional_fields=optional_fields or list(self.optional_fields),
            covered_fields=sorted(set(covered_fields)),
            render_plan=render_plan,
            metadata=metadata or {},
        )

    def get_value(self, payload: dict[str, Any], *candidates: str, default: str = "【待人工确认】") -> str:
        for candidate in candidates:
            if not candidate:
                continue
            value = self._dig(payload, candidate)
            if value not in (None, ""):
                return str(value)
        return default

    def _dig(self, payload: dict[str, Any], dotted_path: str) -> Any:
        current: Any = payload
        for part in dotted_path.split("."):
            if isinstance(current, dict):
                current = current.get(part)
            else:
                current = getattr(current, part, None)
            if current is None:
                return None
        return current

    def _image_insertion(
        self,
        paragraph: dict[str, Any],
        field_name: str,
        image_path: str,
        insert_after: bool = False,
        image_width_inches: float = 5.0,
        sort_key: int = 0,
    ) -> dict[str, Any]:
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}::image::{field_name}",
            "field_name": field_name,
            "value": image_path,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "image_insertion",
            "status": "ready",
            "reason": None,
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "image_width_inches": image_width_inches,
                "append_image": False,
                "insert_after_paragraph": insert_after,
                "insertion_group": field_name,
                "_sort_key": sort_key,
            },
        }

    def _label_value_action(
        self,
        paragraph: dict[str, Any],
        *,
        field_name: str,
        value: str,
    ) -> dict[str, Any]:
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": "ready",
            "reason": None,
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

    def _find_empty_region(
        self, paragraphs: list[dict[str, Any]]
    ) -> tuple[int | None, int | None]:
        """找到连续空段落的起止索引（用于填入正文）。

        优先使用 format_profile.inferred_role 判断，回退到文本检测。
        """
        start = None
        end = None
        for i, p in enumerate(paragraphs):
            role = (p.get("format_profile") or {}).get("inferred_role")
            raw = (p.get("raw_text") or "").strip()

            if role == "signoff":
                break
            if role == "empty" or (not raw and role != "heading"):
                if start is None:
                    start = i
                end = i
            elif role == "note":
                continue
            elif not role:
                # 回退：无 format_profile 时用文本检测
                if not raw:
                    if start is None:
                        start = i
                    end = i
                elif start is not None:
                    if raw.startswith("投标人电子印章") or raw.startswith("投标人（电子印章"):
                        break
                    if raw.startswith("日期：") or raw.startswith("日期:"):
                        break
                    start = None
                    end = None
            elif start is not None:
                start = None
                end = None
        return start, end
