"""fill_actions 预演引擎 — 在渲染前模拟执行，检测会被静默跳过的 action。

核心原理：MinimalDocxEditor 对无效目标静默跳过（不报错），导致内容消失。
预演引擎复制相同的目标解析逻辑，但把"跳过"变成"报错"。

用法：
    from app.quality.rehearsal import FillActionRehearsal
    engine = FillActionRehearsal(tender_parsed, section_ranges)
    report = engine.rehearse(actions)
    if report.has_errors:
        print(report.summary())
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class RehearsalIssue:
    action_index: int
    anchor_id: str
    field_name: str
    issue_type: str  # target_missing | target_oob | context_mismatch | boundary_violation | image_missing | image_overload
    severity: str  # error | warning
    message: str
    surrounding_text: str = ""


@dataclass(slots=True)
class RehearsalReport:
    total_actions: int
    rehearsed: int
    issues: list[RehearsalIssue] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return any(i.severity == "error" for i in self.issues)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "warning")

    def summary(self) -> str:
        lines = [f"预演结果: {self.rehearsed}/{self.total_actions} actions 已检查, {self.error_count} errors, {self.warning_count} warnings"]
        for issue in self.issues:
            prefix = "x" if issue.severity == "error" else "!"
            lines.append(f"  [{prefix}] #{issue.action_index} {issue.field_name}: {issue.message}")
            if issue.surrounding_text:
                lines.append(f"       上下文: {issue.surrounding_text[:80]}")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_actions": self.total_actions,
            "rehearsed": self.rehearsed,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "issues": [
                {
                    "action_index": i.action_index,
                    "anchor_id": i.anchor_id,
                    "field_name": i.field_name,
                    "issue_type": i.issue_type,
                    "severity": i.severity,
                    "message": i.message,
                }
                for i in self.issues
            ],
        }


TOC_KEYWORDS = ("目录", "页码", "page", "contents")
HEADER_KEYWORDS = ("页眉", "header")


class FillActionRehearsal:
    """模拟 MinimalDocxEditor 的目标解析逻辑，检测会被静默跳过的 action。"""

    def __init__(self, tender_parsed: dict[str, Any], section_ranges: dict[str, Any] | None = None):
        self._parsed = tender_parsed
        self._section_ranges = section_ranges
        self._para_map = self._build_para_map()
        self._table_map = self._build_table_map()
        self._para_texts = self._build_para_texts()
        self._section_bounds = self._build_section_bounds()

    def _build_para_map(self) -> set[int]:
        paragraphs = self._parsed.get("template_paragraphs", [])
        return {p["paragraph_index"] for p in paragraphs if "paragraph_index" in p}

    def _build_table_map(self) -> dict[int, tuple[int, int]]:
        tables = self._parsed.get("template_tables", [])
        result: dict[int, tuple[int, int]] = {}
        for t in tables:
            tidx = t.get("table_index")
            if tidx is None:
                continue
            rows = t.get("rows", [])
            max_cols = max((len(r) for r in rows), default=0) if rows else 0
            result[tidx] = (len(rows), max_cols)
        return result

    def _build_para_texts(self) -> dict[int, str]:
        paragraphs = self._parsed.get("template_paragraphs", [])
        return {
            p["paragraph_index"]: (p.get("raw_text") or p.get("text") or "").strip()
            for p in paragraphs
            if "paragraph_index" in p
        }

    def _build_section_bounds(self) -> list[dict[str, Any]]:
        if self._section_ranges:
            sections = self._section_ranges.get("sections", [])
            return [
                {"section_id": s["section_id"], "start": s["start_paragraph_index"], "end": s["end_paragraph_index"]}
                for s in sections
                if s.get("section_id") and s.get("start_paragraph_index") is not None
            ]
        return []

    def rehearse(self, actions: list[dict[str, Any]]) -> RehearsalReport:
        issues: list[RehearsalIssue] = []
        image_anchor_counts: dict[int, int] = {}
        rehearsed = 0

        # 先扫一遍，建"扩容后总行数"虚拟表，供 _check_table 用
        row_extensions: dict[int, int] = {}
        for action in actions:
            if action.get("status", "") in ("missing", "blocked", "overflow", "unresolved"):
                continue
            if action.get("target_type") == "table_row_insert":
                meta = action.get("metadata", {})
                tidx = meta.get("table_index")
                count = meta.get("insert_count", 0)
                if tidx is not None and isinstance(count, int) and count > 0:
                    row_extensions[tidx] = row_extensions.get(tidx, 0) + count
        self._row_extensions = row_extensions

        for idx, action in enumerate(actions):
            status = action.get("status", "")
            if status in ("missing", "blocked", "overflow", "unresolved"):
                continue
            rehearsed += 1
            target_type = action.get("target_type", "paragraph")

            if target_type == "table_cell":
                issues.extend(self._check_table(action, idx))
            elif target_type == "table_row_insert":
                issues.extend(self._check_row_insert(action, idx))
            elif target_type == "image_insertion":
                issues.extend(self._check_image(action, idx))
                issues.extend(self._check_context_mismatch(action, idx))
                pidx = action.get("metadata", {}).get("paragraph_index")
                if pidx is not None:
                    image_anchor_counts[pidx] = image_anchor_counts.get(pidx, 0) + 1
            else:
                issues.extend(self._check_paragraph(action, idx))
                issues.extend(self._check_context_mismatch(action, idx))

        for pidx, count in image_anchor_counts.items():
            if count > 20:
                issues.append(RehearsalIssue(
                    action_index=-1,
                    anchor_id=f"p-{pidx}",
                    field_name="(multiple)",
                    issue_type="image_overload",
                    severity="warning",
                    message=f"锚点 paragraph_index={pidx} 插入了 {count} 张图片，可能是 source_dir 误用",
                ))

        return RehearsalReport(total_actions=len(actions), rehearsed=rehearsed, issues=issues)

    def _check_paragraph(self, action: dict, idx: int) -> list[RehearsalIssue]:
        issues: list[RehearsalIssue] = []
        meta = action.get("metadata", {})
        pidx = meta.get("paragraph_index")
        render_mode = meta.get("render_mode", "")

        if pidx is None:
            issues.append(RehearsalIssue(
                action_index=idx, anchor_id=action.get("anchor_id", ""),
                field_name=action.get("field_name", ""),
                issue_type="target_missing", severity="error",
                message="metadata 中缺少 paragraph_index",
            ))
            return issues

        if pidx not in self._para_map:
            issues.append(RehearsalIssue(
                action_index=idx, anchor_id=action.get("anchor_id", ""),
                field_name=action.get("field_name", ""),
                issue_type="target_missing", severity="error",
                message=f"paragraph_index {pidx} 不存在于模板中（渲染时会被静默跳过）",
                surrounding_text=self._get_surrounding(pidx),
            ))

        if render_mode == "fill_empty_region":
            region_start = meta.get("region_start")
            region_end = meta.get("region_end")
            if region_start is not None and region_start not in self._para_map:
                issues.append(RehearsalIssue(
                    action_index=idx, anchor_id=action.get("anchor_id", ""),
                    field_name=action.get("field_name", ""),
                    issue_type="target_missing", severity="error",
                    message=f"region_start {region_start} 不存在于模板中",
                ))
            if region_end is not None and region_end not in self._para_map:
                issues.append(RehearsalIssue(
                    action_index=idx, anchor_id=action.get("anchor_id", ""),
                    field_name=action.get("field_name", ""),
                    issue_type="target_missing", severity="warning",
                    message=f"region_end {region_end} 不存在于模板中",
                ))

        return issues

    def _check_table(self, action: dict, idx: int) -> list[RehearsalIssue]:
        issues: list[RehearsalIssue] = []
        meta = action.get("metadata", {})
        tidx = meta.get("table_index")
        ridx = meta.get("row_index")
        cidx = meta.get("col_index")

        if tidx is None:
            issues.append(RehearsalIssue(
                action_index=idx, anchor_id=action.get("anchor_id", ""),
                field_name=action.get("field_name", ""),
                issue_type="target_missing", severity="error",
                message="metadata 中缺少 table_index",
            ))
            return issues

        if self._table_map and tidx not in self._table_map:
            issues.append(RehearsalIssue(
                action_index=idx, anchor_id=action.get("anchor_id", ""),
                field_name=action.get("field_name", ""),
                issue_type="target_missing", severity="error",
                message=f"table_index {tidx} 不存在于模板中（渲染时会被静默跳过）",
            ))
            return issues

        if tidx in self._table_map:
            max_rows, max_cols = self._table_map[tidx]
            extended = getattr(self, "_row_extensions", {}).get(tidx, 0)
            effective_max_rows = max_rows + extended
            if ridx is not None and ridx >= effective_max_rows:
                detail = f"含 {extended} 扩容行" if extended else ""
                msg = f"row_index {ridx} >= 表格行数 {effective_max_rows} (table {tidx}"
                if detail:
                    msg += f", {detail}"
                msg += ")"
                issues.append(RehearsalIssue(
                    action_index=idx, anchor_id=action.get("anchor_id", ""),
                    field_name=action.get("field_name", ""),
                    issue_type="target_oob", severity="error",
                    message=msg,
                ))
            if cidx is not None and cidx >= max_cols:
                issues.append(RehearsalIssue(
                    action_index=idx, anchor_id=action.get("anchor_id", ""),
                    field_name=action.get("field_name", ""),
                    issue_type="target_oob", severity="error",
                    message=f"col_index {cidx} >= 表格列数 {max_cols} (table {tidx})",
                ))

        return issues

    def _check_row_insert(self, action: dict, idx: int) -> list[RehearsalIssue]:
        issues: list[RehearsalIssue] = []
        meta = action.get("metadata", {})
        tidx = meta.get("table_index")
        tmpl_ri = meta.get("template_row_index")
        count = meta.get("insert_count", 0)

        if tidx is None:
            issues.append(RehearsalIssue(
                action_index=idx, anchor_id=action.get("anchor_id", ""),
                field_name=action.get("field_name", ""),
                issue_type="target_missing", severity="error",
                message="row_insert metadata 缺少 table_index",
            ))
            return issues

        if self._table_map and tidx not in self._table_map:
            issues.append(RehearsalIssue(
                action_index=idx, anchor_id=action.get("anchor_id", ""),
                field_name=action.get("field_name", ""),
                issue_type="target_missing", severity="error",
                message=f"row_insert 指向不存在的 table_index {tidx}",
            ))
            return issues

        if not isinstance(count, int) or count <= 0:
            issues.append(RehearsalIssue(
                action_index=idx, anchor_id=action.get("anchor_id", ""),
                field_name=action.get("field_name", ""),
                issue_type="target_oob", severity="error",
                message=f"row_insert insert_count 必须为正整数，实际 {count!r}",
            ))

        if tidx in self._table_map and tmpl_ri is not None:
            max_rows, _ = self._table_map[tidx]
            if tmpl_ri < 0 or tmpl_ri >= max_rows:
                issues.append(RehearsalIssue(
                    action_index=idx, anchor_id=action.get("anchor_id", ""),
                    field_name=action.get("field_name", ""),
                    issue_type="target_oob", severity="error",
                    message=f"row_insert template_row_index {tmpl_ri} 越界（表 {tidx} 共 {max_rows} 行）",
                ))

        return issues

    def _check_image(self, action: dict, idx: int) -> list[RehearsalIssue]:
        issues: list[RehearsalIssue] = []
        meta = action.get("metadata", {})
        cell_target = meta.get("cell_target")

        if cell_target:
            tidx = cell_target.get("table_index")
            ridx = cell_target.get("row_index")
            cidx = cell_target.get("col_index")
            if tidx is None or ridx is None or cidx is None:
                issues.append(RehearsalIssue(
                    action_index=idx, anchor_id=action.get("anchor_id", ""),
                    field_name=action.get("field_name", ""),
                    issue_type="target_missing", severity="error",
                    message="cell_target 缺少 table_index/row_index/col_index",
                ))
                return issues
            if self._table_map and tidx not in self._table_map:
                issues.append(RehearsalIssue(
                    action_index=idx, anchor_id=action.get("anchor_id", ""),
                    field_name=action.get("field_name", ""),
                    issue_type="target_missing", severity="error",
                    message=f"image cell_target 指向不存在的 table_index {tidx}",
                ))
            elif tidx in self._table_map:
                max_rows, max_cols = self._table_map[tidx]
                if ridx >= max_rows:
                    issues.append(RehearsalIssue(
                        action_index=idx, anchor_id=action.get("anchor_id", ""),
                        field_name=action.get("field_name", ""),
                        issue_type="target_oob", severity="error",
                        message=f"image cell_target row_index {ridx} >= 表格行数 {max_rows} (table {tidx})",
                    ))
                if cidx >= max_cols:
                    issues.append(RehearsalIssue(
                        action_index=idx, anchor_id=action.get("anchor_id", ""),
                        field_name=action.get("field_name", ""),
                        issue_type="target_oob", severity="error",
                        message=f"image cell_target col_index {cidx} >= 表格列数 {max_cols} (table {tidx})",
                    ))
        else:
            pidx = meta.get("paragraph_index")
            if pidx is not None and pidx not in self._para_map:
                issues.append(RehearsalIssue(
                    action_index=idx, anchor_id=action.get("anchor_id", ""),
                    field_name=action.get("field_name", ""),
                    issue_type="target_missing", severity="error",
                    message=f"图片锚点 paragraph_index {pidx} 不存在于模板中",
                ))

        img_path = action.get("value", "")
        if img_path and not Path(img_path).exists():
            issues.append(RehearsalIssue(
                action_index=idx, anchor_id=action.get("anchor_id", ""),
                field_name=action.get("field_name", ""),
                issue_type="image_missing", severity="error",
                message=f"图片文件不存在: {img_path}",
            ))

        return issues

    def _check_context_mismatch(self, action: dict, idx: int) -> list[RehearsalIssue]:
        issues: list[RehearsalIssue] = []
        meta = action.get("metadata", {})
        pidx = meta.get("paragraph_index")
        if pidx is None:
            return issues

        text = self._para_texts.get(pidx, "")
        if any(kw in text for kw in TOC_KEYWORDS):
            issues.append(RehearsalIssue(
                action_index=idx, anchor_id=action.get("anchor_id", ""),
                field_name=action.get("field_name", ""),
                issue_type="context_mismatch", severity="error",
                message=f"内容将插入到目录区域 (paragraph_index={pidx}, text='{text[:40]}')",
                surrounding_text=text,
            ))
        if any(kw in text for kw in HEADER_KEYWORDS):
            issues.append(RehearsalIssue(
                action_index=idx, anchor_id=action.get("anchor_id", ""),
                field_name=action.get("field_name", ""),
                issue_type="context_mismatch", severity="warning",
                message=f"内容可能插入到页眉区域 (paragraph_index={pidx})",
                surrounding_text=text,
            ))

        return issues

    def _get_surrounding(self, pidx: int) -> str:
        texts = []
        for offset in (-1, 0, 1):
            t = self._para_texts.get(pidx + offset, "")
            if t:
                texts.append(f"[{pidx + offset}] {t[:30]}")
        return " | ".join(texts)
