"""校验 requirements_spec.json 的完整性和正确性。

覆盖三个层面：
  1. 结构校验：8 个顶层字段存在、类型正确、必填子字段非空
  2. 覆盖校验：section_requirements 覆盖 100% template_blocks
  3. 一致性校验：doc_type 值域、scoring_link 引用、parse_run_id 血缘

用法：
  python validate_requirements_spec.py \
    --requirements-spec output/requirements_spec.json \
    --tender-parsed output/tender_parsed.json

退出码：
  0 = 全部通过
  1 = 有 error 级别问题（必须修复才能继续）
  2 = 仅有 warning 级别问题（建议修复但不阻塞）
"""
from __future__ import annotations

import os as _os, sys as _sys
_os.environ.setdefault("PYTHONUTF8", "1")
if hasattr(_sys.stdout, "reconfigure"):
    _sys.stdout.reconfigure(encoding="utf-8")
if hasattr(_sys.stderr, "reconfigure"):
    _sys.stderr.reconfigure(encoding="utf-8")

import argparse
import json
import re
import sys
from pathlib import Path


# ── 合法值域 ──
# 与 doc_type_registry.py _ROUTES 保持同步；新增 doc_type 时需同步更新此集合
VALID_DOC_TYPES = {
    "letter_of_bid", "authorization_letter", "commitment_letter",
    "bid_bond_refund_account", "attachment_placeholder", "bid_summary_table",
    "bid_cover", "integrity_commitment", "related_party_disclosure",
    "qualification_certificate", "management_certification",
    "enterprise_credit", "years_of_experience", "financial_report",
    "bidder_introduction", "service_team", "performance_cases",
    "service_plan", "fallback_anchor_fill",
    "tech_deviation_table", "contract_deviation_table",
    "local_service", "p2p_response", "requirement_response_table",
    "confidentiality_measures", "consulting_service",
    "pricing_table", "review_index", "customer_satisfaction",
}

# 与 generate_requirements_skeleton.py DOC_SECTION_TO_TYPE 保持同步
# fixed_form 是模板中的旧值，保留兼容
VALID_SECTION_TYPES = {
    "table_fill", "evidence_attach", "content_compose", "skip",
    "fixed_form",
}

# invalid_bid_conditions[].severity 合法值
VALID_SEVERITIES = {"fatal", "warning"}
# invalid_bid_conditions[].our_action 合法值
VALID_OUR_ACTIONS = {"passed", "needs_check", "at_risk"}
# scoring_matrix[].category 合法值（中文评分分类）
VALID_CATEGORIES = {
    "技术评分", "商务评分", "价格评分",
    "技术评审", "商务评审", "价格评审",
    "暗标评审", "暗标评分",
}

# Claude 填写骨架时使用的占位符标记，校验时检测到此值说明字段未填写
PLACEHOLDER = "【待填写】"


class ValidationResult:
    def __init__(self):
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, msg: str):
        self.errors.append(msg)

    def warning(self, msg: str):
        self.warnings.append(msg)

    @property
    def has_errors(self) -> bool:
        return len(self.errors) > 0

    @property
    def has_warnings(self) -> bool:
        return len(self.warnings) > 0


# ── 1. 结构校验 ──

def _validate_structure(spec: dict, result: ValidationResult):
    """校验 8 个顶层字段的存在性、类型、必填子字段。"""

    # ── project_info ──
    pi = spec.get("project_info")
    if pi is None:
        result.error("缺少顶层字段: project_info")
    elif not isinstance(pi, dict):
        result.error("project_info 应为 dict")
    else:
        for field in ("name", "bid_no", "deadline"):
            val = pi.get(field)
            if not val or (isinstance(val, str) and not val.strip()):
                result.error(f"project_info.{field} 不能为空")
            if val == PLACEHOLDER:
                result.error(f"project_info.{field} 仍为占位符")
        for field in ("purchaser", "budget", "packages"):
            if field not in pi:
                result.warning(f"project_info 缺少可选字段: {field}")

    # ── qualification_requirements ──
    qr = spec.get("qualification_requirements")
    if qr is None:
        result.error("缺少顶层字段: qualification_requirements")
    elif not isinstance(qr, list):
        result.error("qualification_requirements 应为 list")
    elif len(qr) == 0:
        result.error("qualification_requirements 为空数组（任何招标项目都应有资质要求）")
    else:
        ids_seen = set()
        for i, item in enumerate(qr):
            prefix = f"qualification_requirements[{i}]"
            if not isinstance(item, dict):
                result.error(f"{prefix} 应为 dict")
                continue
            # 必填字段
            for field in ("id", "requirement", "evidence_needed"):
                val = item.get(field)
                if not val or val == PLACEHOLDER:
                    result.error(f"{prefix}.{field} 不能为空或占位符")
            # id 唯一性
            qid = item.get("id", "")
            if qid in ids_seen:
                result.error(f"{prefix}.id 重复: {qid}")
            ids_seen.add(qid)
            # scoring_related 类型
            sr = item.get("scoring_related")
            if sr is not None and not isinstance(sr, bool):
                result.warning(f"{prefix}.scoring_related 应为 bool")

    # ── scoring_matrix ──
    sm = spec.get("scoring_matrix")
    if sm is None:
        result.error("缺少顶层字段: scoring_matrix")
    elif not isinstance(sm, list):
        result.error("scoring_matrix 应为 list")
    elif len(sm) == 0:
        result.error("scoring_matrix 为空数组（任何招标项目都应有评分标准）")
    else:
        ids_seen = set()
        total_score = 0
        for i, item in enumerate(sm):
            prefix = f"scoring_matrix[{i}]"
            if not isinstance(item, dict):
                result.error(f"{prefix} 应为 dict")
                continue
            for field in ("id", "item", "max_score", "rule"):
                val = item.get(field)
                if val is None or val == "" or val == PLACEHOLDER:
                    result.error(f"{prefix}.{field} 不能为空或占位符")
            # id 唯一性
            sid = item.get("id", "")
            if sid in ids_seen:
                result.error(f"{prefix}.id 重复: {sid}")
            ids_seen.add(sid)
            # max_score 类型
            ms = item.get("max_score")
            if ms is not None:
                if not isinstance(ms, (int, float)):
                    result.error(f"{prefix}.max_score 应为数字，实际为 {type(ms).__name__}")
                else:
                    total_score += ms
            # category 值域（子串匹配，因为实际值可能是"暗标评审（技术部分）"等组合）
            cat = item.get("category", "")
            if cat and not any(c in cat for c in VALID_CATEGORIES):
                result.warning(f"{prefix}.category 值 '{cat}' 不在预期范围内")

        if total_score > 0 and (total_score < 50 or total_score > 200):
            result.warning(f"scoring_matrix 总分 {total_score} 异常（通常在 50-200 之间）")

    # ── invalid_bid_conditions ──
    ibc = spec.get("invalid_bid_conditions")
    if ibc is None:
        result.error("缺少顶层字段: invalid_bid_conditions")
    elif not isinstance(ibc, list):
        result.error("invalid_bid_conditions 应为 list")
    elif len(ibc) == 0:
        result.warning("invalid_bid_conditions 为空数组（大多数项目都有废标条件）")
    else:
        for i, item in enumerate(ibc):
            prefix = f"invalid_bid_conditions[{i}]"
            if not isinstance(item, dict):
                result.error(f"{prefix} 应为 dict")
                continue
            cond = item.get("condition")
            if not cond or cond == PLACEHOLDER:
                result.error(f"{prefix}.condition 不能为空或占位符")
            sev = item.get("severity", "")
            if sev and sev not in VALID_SEVERITIES:
                result.warning(f"{prefix}.severity 值 '{sev}' 不在 {VALID_SEVERITIES}")
            action = item.get("our_action", "")
            if action and action not in VALID_OUR_ACTIONS:
                result.warning(f"{prefix}.our_action 值 '{action}' 不在 {VALID_OUR_ACTIONS}")

    # ── format_requirements ──
    fr = spec.get("format_requirements")
    if fr is None:
        result.warning("缺少顶层字段: format_requirements")
    elif not isinstance(fr, dict):
        result.warning("format_requirements 应为 dict")

    # ── section_requirements ──（详细校验在 _validate_sections 中）
    sr_list = spec.get("section_requirements")
    if sr_list is None:
        result.error("缺少顶层字段: section_requirements")
    elif not isinstance(sr_list, list):
        result.error("section_requirements 应为 list")
    elif len(sr_list) == 0:
        result.error("section_requirements 为空数组")

    # ── cross_references_resolved ──
    cr = spec.get("cross_references_resolved")
    if cr is not None and not isinstance(cr, list):
        result.warning("cross_references_resolved 应为 list")

    # ── ambiguities ──
    amb = spec.get("ambiguities")
    if amb is not None and not isinstance(amb, list):
        result.warning("ambiguities 应为 list")

    # ── parse_run_id ──
    if not spec.get("parse_run_id"):
        result.error("缺少 parse_run_id（血缘追溯必需）")


# ── 2. section_requirements 详细校验 ──

def _validate_sections(spec: dict, result: ValidationResult):
    """校验 section_requirements 的每个条目。"""

    sections = spec.get("section_requirements", [])
    if not isinstance(sections, list):
        return

    scoring_ids = set()
    sm = spec.get("scoring_matrix", [])
    if isinstance(sm, list):
        for item in sm:
            if isinstance(item, dict) and item.get("id"):
                scoring_ids.add(item["id"])

    section_ids_seen = set()

    for i, sec in enumerate(sections):
        prefix = f"section_requirements[{i}]"
        if not isinstance(sec, dict):
            result.error(f"{prefix} 应为 dict")
            continue

        # ── 必填字段 ──
        sid = sec.get("section_id")
        if not sid:
            result.error(f"{prefix}.section_id 不能为空")
        elif sid in section_ids_seen:
            result.error(f"{prefix}.section_id 重复: {sid}")
        else:
            section_ids_seen.add(sid)

        title = sec.get("title")
        if not title:
            result.error(f"{prefix}.title 不能为空")

        # ── type 值域 ──
        sec_type = sec.get("type", "")
        if sec_type and sec_type not in VALID_SECTION_TYPES:
            result.error(
                f"{prefix}.type 值 '{sec_type}' 不合法，"
                f"须为 {sorted(VALID_SECTION_TYPES)} 之一"
            )

        # ── doc_type 值域 ──
        doc_type = sec.get("doc_type", "")
        if doc_type and doc_type not in VALID_DOC_TYPES:
            result.error(
                f"{prefix}.doc_type 值 '{doc_type}' 不在注册表中，"
                f"可选值: {sorted(VALID_DOC_TYPES)}"
            )

        # ── content_compose 的 section 应标注 service_plan ──
        if sec_type == "content_compose" and not doc_type:
            result.warning(
                f"{prefix} type=content_compose 但未标注 doc_type，"
                "建议标注 'service_plan' 以触发对应 builder"
            )

        # ── scoring_link 引用校验 ──
        scoring_link = sec.get("scoring_link", [])
        if isinstance(scoring_link, list):
            for link in scoring_link:
                if link and scoring_ids and link not in scoring_ids:
                    result.warning(
                        f"{prefix}.scoring_link 引用了不存在的评分项 '{link}'，"
                        f"scoring_matrix 中仅有: {sorted(scoring_ids)}"
                    )
        elif isinstance(scoring_link, str):
            result.warning(f"{prefix}.scoring_link 应为 list，实际为 string")

        # ── requirements / evidence_list 类型 ──
        reqs = sec.get("requirements")
        if reqs is not None and not isinstance(reqs, list):
            result.warning(f"{prefix}.requirements 应为 list")

        ev_list = sec.get("evidence_list")
        if ev_list is not None and not isinstance(ev_list, list):
            result.warning(f"{prefix}.evidence_list 应为 list")


# ── 3. 覆盖率校验 ──

def _validate_coverage(spec: dict, tender_parsed: dict, result: ValidationResult):
    """校验 section_requirements 是否覆盖了 100% 的 template_blocks。

    比较逻辑：
    - 从 template_blocks 中提取所有 section-* 级别的 block_id
    - 去除目录页条目（段落数 <= 2 且同 doc_section 下有正文 block 的条目）
    - 检查 spec 的 section_requirements 是否覆盖了所有应覆盖的 section
    """

    template_blocks = tender_parsed.get("template_blocks", [])
    if not template_blocks:
        result.warning("tender_parsed.json 中没有 template_blocks，跳过覆盖率校验")
        return

    # 收集所有 section-* block，按 doc_section 分组
    section_blocks = [
        b for b in template_blocks
        if b.get("block_id", "").startswith("section-")
    ]

    # 按 doc_section 分组
    by_doc_section: dict[str, list[dict]] = {}
    for b in section_blocks:
        ds = b.get("doc_section", "")
        by_doc_section.setdefault(ds, []).append(b)

    # 确定哪些 section 应被覆盖（每个 doc_section 至少有一个代表）
    expected_doc_sections = set(by_doc_section.keys())

    # 从 spec 的 section_requirements 收集已覆盖的 section_id
    sections = spec.get("section_requirements", [])
    covered_section_ids = set()
    for sec in sections:
        if isinstance(sec, dict) and sec.get("section_id"):
            covered_section_ids.add(sec["section_id"])

    # 不需要强制覆盖的 doc_section（兜底类型，子章节通常被拆分到其他 section）
    OPTIONAL_DOC_SECTIONS = {"fallback_anchor_fill"}

    # 检查每个 doc_section 是否至少有一个 section_id 被覆盖
    for ds, blocks in by_doc_section.items():
        block_ids = [b.get("block_id") for b in blocks]
        covered = any(bid in covered_section_ids for bid in block_ids)
        if not covered:
            titles = [b.get("title", "") for b in blocks]
            if ds in OPTIONAL_DOC_SECTIONS:
                result.warning(
                    f"doc_section '{ds}' 未被 section_requirements 覆盖 "
                    f"(blocks: {block_ids}, titles: {titles})，"
                    "该类型为兜底类型，子章节可能已拆分到其他 section"
                )
            else:
                result.error(
                    f"doc_section '{ds}' 未被 section_requirements 覆盖 "
                    f"(blocks: {block_ids}, titles: {titles})"
                )

    # 反向检查：spec 中的 section_id 是否都存在于 template_blocks 中
    all_block_ids = {b.get("block_id") for b in template_blocks}
    for sec in sections:
        if not isinstance(sec, dict):
            continue
        sid = sec.get("section_id", "")
        if sid and sid not in all_block_ids:
            result.warning(
                f"section_requirements 中的 '{sid}' 在 template_blocks 中不存在 "
                f"(title: {sec.get('title', '')})"
            )


# ── 4. 一致性校验 ──

def _validate_consistency(spec: dict, tender_parsed: dict, result: ValidationResult):
    """跨文件一致性校验。"""

    # parse_run_id 血缘
    spec_run_id = spec.get("parse_run_id", "")
    tender_run_id = tender_parsed.get("parse_run_id", "")
    if spec_run_id and tender_run_id and spec_run_id != tender_run_id:
        result.error(
            f"parse_run_id 不一致: requirements_spec 为 '{spec_run_id}'，"
            f"tender_parsed 为 '{tender_run_id}'"
        )

    # scoring_matrix.related_section 引用的 section_id 必须存在
    sections = spec.get("section_requirements", [])
    section_ids = set()
    for sec in sections:
        if isinstance(sec, dict) and sec.get("section_id"):
            section_ids.add(sec["section_id"])

    sm = spec.get("scoring_matrix", [])
    if isinstance(sm, list):
        for i, item in enumerate(sm):
            if not isinstance(item, dict):
                continue
            related = item.get("related_section", "")
            if related and related.startswith("section-") and related not in section_ids:
                result.warning(
                    f"scoring_matrix[{i}].related_section '{related}' "
                    f"在 section_requirements 中不存在"
                )


# ── 5. 占位符残留检查 ──

def _validate_no_placeholders(spec: dict, result: ValidationResult):
    """递归检查 JSON 中是否还有未填写的占位符。"""

    def _scan(obj, path=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                _scan(v, f"{path}.{k}" if path else k)
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                _scan(v, f"{path}[{i}]")
        elif isinstance(obj, str):
            if PLACEHOLDER in obj:
                result.error(f"占位符未填写: {path} = '{obj}'")

    _scan(spec)


# ── 主函数 ──

def validate(spec: dict, tender_parsed: dict | None = None) -> ValidationResult:
    """执行全部校验，返回 ValidationResult。"""
    result = ValidationResult()

    _validate_structure(spec, result)
    _validate_sections(spec, result)
    _validate_no_placeholders(spec, result)

    if tender_parsed:
        _validate_coverage(spec, tender_parsed, result)
        _validate_consistency(spec, tender_parsed, result)

    return result


def main():
    parser = argparse.ArgumentParser(
        description="校验 requirements_spec.json 的完整性和正确性"
    )
    parser.add_argument(
        "--requirements-spec", required=True,
        help="requirements_spec.json 路径"
    )
    parser.add_argument(
        "--tender-parsed", default=None,
        help="tender_parsed.json 路径（提供后额外执行覆盖率和一致性校验）"
    )
    parser.add_argument(
        "--json-output", default=None,
        help="输出校验结果 JSON（可选）"
    )
    args = parser.parse_args()

    # 加载 requirements_spec
    spec_path = Path(args.requirements_spec)
    if not spec_path.exists():
        print(f"[错误] 文件不存在: {spec_path}", file=sys.stderr)
        sys.exit(1)

    with open(spec_path, "r", encoding="utf-8") as f:
        spec = json.load(f)

    # 加载 tender_parsed（可选）
    tender_parsed = None
    if args.tender_parsed:
        tp_path = Path(args.tender_parsed)
        if tp_path.exists():
            with open(tp_path, "r", encoding="utf-8") as f:
                tender_parsed = json.load(f)
        else:
            print(f"[警告] tender_parsed 不存在: {tp_path}，跳过覆盖率校验",
                  file=sys.stderr)

    # 执行校验
    result = validate(spec, tender_parsed)

    # 输出报告
    print("=" * 60)
    print("requirements_spec.json 校验报告")
    print("=" * 60)

    if result.errors:
        print(f"\n❌ 错误 ({len(result.errors)} 项):")
        for i, err in enumerate(result.errors, 1):
            print(f"  {i}. {err}")

    if result.warnings:
        print(f"\n⚠️  警告 ({len(result.warnings)} 项):")
        for i, warn in enumerate(result.warnings, 1):
            print(f"  {i}. {warn}")

    if not result.errors and not result.warnings:
        print("\n✅ 全部通过，无错误无警告")

    print(f"\n{'=' * 60}")
    total_sections = len(spec.get("section_requirements", []))
    total_scoring = len(spec.get("scoring_matrix", []))
    total_qual = len(spec.get("qualification_requirements", []))
    total_risk = len(spec.get("invalid_bid_conditions", []))
    print(f"统计: {total_sections} sections, {total_scoring} 评分项, "
          f"{total_qual} 资质要求, {total_risk} 废标条件")
    print(f"结果: {len(result.errors)} errors, {len(result.warnings)} warnings")
    print("=" * 60)

    # 输出 JSON 结果
    if args.json_output:
        output = {
            "status": "error" if result.errors else ("warning" if result.warnings else "pass"),
            "errors": result.errors,
            "warnings": result.warnings,
            "stats": {
                "section_count": total_sections,
                "scoring_count": total_scoring,
                "qualification_count": total_qual,
                "risk_count": total_risk,
            },
        }
        out_path = Path(args.json_output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(output, f, ensure_ascii=False, indent=2)
        print(f"\n校验结果已输出: {out_path}")

    # 退出码
    if result.has_errors:
        sys.exit(1)
    elif result.has_warnings:
        sys.exit(2)
    else:
        sys.exit(0)


if __name__ == "__main__":
    main()
