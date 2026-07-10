from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class FillAction:
    anchor_id: str                    # 锚点标识，格式 "p-{段落索引}" 或 "t-{表格}-{行}-{列}"
    field_name: str                   # 字段名（如 project_name, company_name）
    value: str                        # 要填入的值
    preserve_underline: bool = True   # 是否保留原始下划线格式
    anchor_text: str | None = None    # 锚点原始文本（用于定位和调试）
    target_type: str = "paragraph"    # "paragraph" | "underline" | "table_cell" | "image_insertion"
    status: str = "pending"           # "ready" | "missing" | "overflow" | "unresolved" | "blocked"
    reason: str | None = None         # status 非 ready 时的原因说明
    metadata: dict[str, Any] = field(default_factory=dict)  # 渲染器需要的定位信息


@dataclass(slots=True)
class FillValidationResult:
    total_actions: int       # FillAction 总数
    ready_actions: int       # 可直接渲染的 action 数
    missing_actions: int     # 字段值为空的 action 数
    overflow_actions: int    # 值超出下划线区域的 action 数
    unresolved_actions: int  # 未找到锚点的 action 数
    blocked_actions: int     # 关键字段未确认被阻断的 action 数
    routed_field_count: int  # 成功路由到锚点的字段数


class ContentFiller:
    def build_actions(
        self,
        mapped_fields: dict[str, str],
        anchor_candidates: list[dict[str, Any]] | None = None,
        field_packs: dict[str, dict[str, Any]] | None = None,
    ) -> list[FillAction]:
        anchor_candidates = anchor_candidates or []
        field_packs = field_packs or {}
        actions: list[FillAction] = []
        field_route = self._build_field_route(mapped_fields, anchor_candidates, field_packs)
        for name, value in mapped_fields.items():
            anchors = field_route.get(name, [])
            if not anchors:
                actions.append(
                    FillAction(
                        anchor_id=f"anchor::{name}",
                        field_name=name,
                        value=str(value),
                        preserve_underline=True,
                        status="unresolved" if value else "missing",
                        reason="未找到锚点" if value else "字段缺失",
                        metadata={"routes": [], "field_route_count": 0},
                    )
                )
                continue
            for anchor in anchors:
                status = "ready"
                reason = None
                if not value:
                    status = "missing"
                    reason = "字段缺失"
                elif self._is_blocked_field(name, value):
                    status = "blocked"
                    reason = "关键字段未确认，阻断原位填充"
                elif anchor.get("anchor_type") == "underline" and self._underline_overflow(value, anchor.get("text", "")):
                    status = "overflow"
                    reason = "下划线区域可能不足，需人工确认"
                actions.append(
                    FillAction(
                        anchor_id=anchor["anchor_id"],
                        field_name=name,
                        value=str(value),
                        preserve_underline=True,
                        anchor_text=anchor.get("text"),
                        target_type=anchor.get("anchor_type", "paragraph"),
                        status=status,
                        reason=reason,
                        metadata={
                            "paragraph_index": anchor.get("paragraph_index"),
                            "table_index": anchor.get("table_index"),
                            "row_index": anchor.get("row_index"),
                            "col_index": anchor.get("col_index"),
                            "block_type": anchor.get("block_type"),
                            "routes": [item.get("anchor_id") for item in anchors],
                            "field_route_count": len(anchors),
                        },
                    )
                )
        return actions

    def validate_actions(self, actions: list[FillAction]) -> FillValidationResult:
        route_fields = {action.field_name for action in actions if action.metadata.get("field_route_count", 0) > 0}
        return FillValidationResult(
            total_actions=len(actions),
            ready_actions=sum(1 for action in actions if action.status == "ready"),
            missing_actions=sum(1 for action in actions if action.status == "missing"),
            overflow_actions=sum(1 for action in actions if action.status == "overflow"),
            unresolved_actions=sum(1 for action in actions if action.status == "unresolved"),
            blocked_actions=sum(1 for action in actions if action.status == "blocked"),
            routed_field_count=len(route_fields),
        )

    def _build_field_route(
        self,
        mapped_fields: dict[str, str],
        anchor_candidates: list[dict[str, Any]],
        field_packs: dict[str, dict[str, Any]],
    ) -> dict[str, list[dict[str, Any]]]:
        return {
            field_name: self._match_anchors(field_name, anchor_candidates, field_packs)
            for field_name in mapped_fields
        }

    def _match_anchors(
        self,
        field_name: str,
        anchor_candidates: list[dict[str, Any]],
        field_packs: dict[str, dict[str, Any]],
    ) -> list[dict[str, Any]]:
        lowered = field_name.lower()
        # 字段名 → 中文关键词别名，用于在锚点文本中匹配
        # 锚点文本含任一关键词即视为该字段的候选填充位置
        aliases = {
            "project_name": ("项目名称",),
            "bid_no": ("招标编号", "编号"),
            "company_name": ("投标人", "供应商", "投标单位"),
            "legal_representative": ("法定代表人", "负责人", "授权代表"),
            "service_date": ("日期", "服务日期", "年", "月", "日"),
            "tax_rate": ("税率", "税"),
            "amount": ("金额", "报价", "总价", "单价"),
            "amount_upper": ("大写",),
        }
        # 字段名 → 优先匹配的 block_type 集合
        # 同一字段可能在多个 block 中出现（如 project_name 在封面和报价表都有），
        # 优先选择语义最相关的 block，避免误填到其他位置
        preferred_blocks = {
            "project_name": {"cover", "pricing"},
            "bid_no": {"cover", "pricing"},
            "company_name": {"cover", "authorization", "qualification"},
            "legal_representative": {"authorization", "legal_rep"},
            "unified_social_credit_code": {"qualification"},
            "service_date": {"pricing", "cover", "commitment", "bid_summary"},
            "tax_rate": {"pricing"},
            "amount": {"pricing"},
            "amount_upper": {"pricing"},
        }
        keywords = aliases.get(lowered, tuple())
        matched = []
        for anchor in anchor_candidates:
            text = anchor.get("text", "")
            if any(keyword in text for keyword in keywords):
                if lowered in {"amount", "tax_rate", "amount_upper"}:
                    if anchor.get("doc_section") != "bid_summary_table":
                        continue
                    if anchor.get("anchor_type") != "table_cell":
                        continue
                    if anchor.get("col_index") in {None, 0}:
                        continue
                matched.append(anchor)
        preferred = [anchor for anchor in matched if anchor.get("block_type") in preferred_blocks.get(lowered, set())]
        if field_packs:
            preferred = [
                anchor for anchor in preferred
                if anchor.get("block_type") in preferred_blocks.get(lowered, set())
            ] or preferred
        return preferred or matched

    def _is_blocked_field(self, field_name: str, value: str) -> bool:
        # 关键字段（公司名、法人）如果值仍是占位符，阻断填充防止错误内容写入标书
        critical_fields = {"company_name", "legal_representative"}
        return field_name in critical_fields and value == "【待人工确认】"

    def _underline_overflow(self, value: str, anchor_text: str) -> bool:
        underscore_count = anchor_text.count("_")
        if underscore_count <= 0:
            return False
        compact_value = value.replace(" ", "")
        return len(compact_value) > underscore_count + 4
