
"""标书自动审核。

用法：
  python bid_reviewer.py \
    --requirements-spec <requirements_spec.json> \
    --fill-actions <fill_actions.json> \
    [--instruction <instruction.json>] \
    [--materials <materials.json>] \
    [--output <review_checklist.json>]

四类自动检查（确定性，不使用 LLM）：
  1. 完整性检查 — requirements_spec 中每个 section 是否都有对应 fill_action
  2. 一致性检查 — 公司名称、日期、金额在所有 section 中是否一致
  3. 素材有效性检查 — 证书有效期、图片文件是否存在
  4. 格式检查 — 签章行是否填写、必填表格有无空单元格

输出 review_checklist.json，供 Claude 语义审核 (3.2) 和质检报告 (3.3) 使用。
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
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# 1. 完整性检查
# ---------------------------------------------------------------------------
def _check_completeness(
    sections: list[dict], actions: list[dict], overrides: list[dict],
    instruction: dict | None = None,
) -> dict:
    """检查 requirements_spec 中每个 section 是否都有 fill_action 覆盖。"""
    instruction = instruction or {}

    # 按 block_type / section_id 收集 fill_actions
    action_section_ids: set[str] = set()
    action_block_types: set[str] = set()
    action_field_prefixes: set[str] = set()
    for a in actions:
        meta = a.get("metadata", {})
        bt = meta.get("block_type", "")
        if bt:
            action_block_types.add(bt)
        anchor = a.get("anchor_id", "")
        m = re.search(r"p-(\d+)", anchor)
        if m:
            action_section_ids.add(m.group(1))
        fn = a.get("field_name", "")
        if fn:
            prefix = fn.split("_")[0] if "_" in fn else fn
            action_field_prefixes.add(prefix)

    # override 覆盖的 section_id（同时保留原始 id 和提取的数字）
    override_section_ids: set[str] = set()
    override_raw_ids: set[str] = set()
    for ov in overrides:
        sid = ov.get("section_id", "")
        if sid:
            override_raw_ids.add(sid)
        m2 = re.search(r"(\d+)", sid)
        if m2:
            override_section_ids.add(m2.group(1))

    # service_plan 覆盖的 section keys
    sp = instruction.get("service_plan", {})
    service_plan_keys: set[str] = set()
    if isinstance(sp, dict):
        service_plan_keys = set(sp.get("sections", {}).keys())

    # 统计每个 section 的覆盖情况
    passed: list[dict] = []
    failed: list[dict] = []

    for sec in sections:
        sid_raw = sec.get("section_id", "")
        title = sec.get("title", "")
        m3 = re.search(r"(\d+)", sid_raw)
        sec_num = m3.group(1) if m3 else ""

        covered = False
        cover_source = ""

        # 检查 override 覆盖（数字匹配）
        if sec_num and sec_num in override_section_ids:
            covered = True
            cover_source = "section_override"

        # 检查 override 覆盖（原始 id 匹配，用于 virtual section）
        if not covered and sid_raw and sid_raw in override_raw_ids:
            covered = True
            cover_source = "section_override"

        # 检查 service_plan 覆盖
        if not covered and sid_raw and sid_raw in service_plan_keys:
            covered = True
            cover_source = "service_plan"

        # 检查 fill_actions field_name 前缀匹配（用于 virtual section）
        if not covered and sid_raw and sid_raw in action_field_prefixes:
            covered = True
            cover_source = "fill_action_field"

        # 检查 fill_actions 中 paragraph_index 落在该 section 范围
        if not covered:
            for a in actions:
                pidx = a.get("metadata", {}).get("paragraph_index")
                if pidx is not None and sec_num and str(pidx).startswith(sec_num[:3]):
                    covered = True
                    cover_source = "fill_action"
                    break

        # 更精确的匹配：section_id 数字直接对应 paragraph_index
        if not covered and sec_num:
            sec_idx = int(sec_num)
            for a in actions:
                pidx = a.get("metadata", {}).get("paragraph_index")
                if pidx is not None and abs(pidx - sec_idx) <= 100:
                    covered = True
                    cover_source = "fill_action_nearby"
                    break

        entry = {"section_id": sid_raw, "title": title}
        if covered:
            entry["cover_source"] = cover_source
            passed.append(entry)
        else:
            failed.append(entry)

    # 统计 action 状态
    status_counts: dict[str, int] = {}
    for a in actions:
        s = a.get("status", "unknown")
        status_counts[s] = status_counts.get(s, 0) + 1

    # 占位符检查
    PLACEHOLDER_KEYWORDS = ("待人工确认", "待补充", "待确认")
    placeholder_actions: list[dict] = []
    for a in actions:
        val = str(a.get("value", ""))
        for kw in PLACEHOLDER_KEYWORDS:
            if kw in val:
                placeholder_actions.append({
                    "field_name": a.get("field_name", ""),
                    "anchor_id": a.get("anchor_id", ""),
                    "keyword": kw,
                })
                break

    return {
        "passed": len(passed),
        "failed": len(failed),
        "total_sections": len(sections),
        "total_actions": len(actions),
        "status_counts": status_counts,
        "placeholder_count": len(placeholder_actions),
        "details": {
            "covered_sections": passed,
            "uncovered_sections": failed,
            "placeholder_actions": placeholder_actions,
        },
    }


# ---------------------------------------------------------------------------
# 2. 一致性检查
# ---------------------------------------------------------------------------
def _check_consistency(actions: list[dict], instruction: dict) -> dict:
    """检查公司名称、日期、金额在所有 action 中是否一致。"""

    issues: list[dict] = []

    # 收集所有公司名称出现
    company_names: dict[str, list[str]] = {}
    # 收集所有日期
    dates: dict[str, list[str]] = {}
    # 收集金额
    amounts: dict[str, list[str]] = {}

    for a in actions:
        fname = a.get("field_name", "")
        val = str(a.get("value", ""))
        block_type = a.get("metadata", {}).get("block_type", "")

        # 公司名称相关字段
        if any(k in fname for k in ("company_name", "bidder_name", "投标人")):
            company_names.setdefault(val, []).append(f"{block_type}::{fname}")

        # 日期相关字段
        if any(k in fname for k in ("date", "日期", "service_date")):
            dates.setdefault(val, []).append(f"{block_type}::{fname}")

        # 金额相关字段
        if any(k in fname for k in ("amount", "price", "金额", "报价")):
            amounts.setdefault(val, []).append(f"{block_type}::{fname}")

    # 公司名称一致性
    if len(company_names) > 1:
        def _normalize_company(name: str) -> str:
            name = name.removeprefix("投标人电子印章：").removeprefix("投标人（电子印章）：")
            name = name.removesuffix("（电子印章）")
            return name.strip()

        normalized = {_normalize_company(k) for k in company_names}
        severity = "info" if len(normalized) == 1 else "high"
        issues.append({
            "type": "company_name_inconsistent",
            "severity": severity,
            "variants": {k: v for k, v in company_names.items()},
            "message": f"公司名称出现 {len(company_names)} 种不同写法" + ("（均为格式变体，非实质差异）" if severity == "info" else ""),
        })

    # 日期一致性
    if len(dates) > 1:
        # 过滤掉明显不同用途的日期（如有效期 vs 投标日期）
        issues.append({
            "type": "date_variants",
            "severity": "info",
            "variants": {k: v for k, v in dates.items()},
            "message": f"日期字段出现 {len(dates)} 种不同值（可能正常，需人工确认用途是否匹配）",
        })

    # 检查 instruction 中的公司名称是否与 actions 一致
    ep = instruction.get("enterprise_profile", {})
    inst_company = ep.get("company_name", "")
    if inst_company and company_names:
        action_names = set(company_names.keys())
        if inst_company not in action_names:
            issues.append({
                "type": "company_name_mismatch_instruction",
                "severity": "high",
                "instruction_value": inst_company,
                "action_values": list(action_names),
                "message": "instruction 中的公司名称与 fill_actions 中的不一致",
            })

    return {
        "passed": len(issues) == 0,
        "issues": issues,
    }


# ---------------------------------------------------------------------------
# 3. 素材有效性检查
# ---------------------------------------------------------------------------
def _parse_chinese_date(text: str) -> datetime | None:
    """尝试解析中文日期如 '2027年2月28日' 或 '2027-02-28'。"""
    patterns = [
        (r"(\d{4})年(\d{1,2})月(\d{1,2})日", "%Y-%m-%d"),
        (r"(\d{4})-(\d{1,2})-(\d{1,2})", "%Y-%m-%d"),
        (r"(\d{4})/(\d{1,2})/(\d{1,2})", "%Y-%m-%d"),
    ]
    for pat, _ in patterns:
        m = re.search(pat, text)
        if m:
            try:
                return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                continue
    return None


def _check_evidence_validity(
    actions: list[dict],
    materials: dict,
    deadline_str: str | None,
) -> dict:
    """检查素材有效性：文件存在性 + 证书有效期覆盖投标截止日。"""

    deadline = _parse_chinese_date(deadline_str) if deadline_str else None

    # 检查 image_insertion 类型 action 的文件是否存在
    missing_files: list[dict] = []
    existing_files: int = 0

    for a in actions:
        render_mode = a.get("metadata", {}).get("render_mode", "")
        if render_mode == "image_insertion":
            img_path = a.get("value", "")
            if img_path and not os.path.exists(img_path):
                missing_files.append({
                    "field_name": a.get("field_name", ""),
                    "path": img_path,
                    "anchor_id": a.get("anchor_id", ""),
                })
            elif img_path:
                existing_files += 1

    # 检查 section_overrides 中 evidence_attach 的图片
    # (这些已经在 fill_actions 中了，所以上面的循环会覆盖)

    # 检查 materials.json 中的素材路径
    mat_missing: list[dict] = []
    mat_found: int = 0
    attachments = materials.get("attachments", {})
    for key, val in attachments.items():
        paths = []
        if isinstance(val, list):
            for item in val:
                if isinstance(item, str):
                    paths.append(item)
                elif isinstance(item, dict):
                    # 结构化数据，检查其中的路径字段
                    for fk in ("cert_image", "source_docx"):
                        if fk in item and isinstance(item[fk], str):
                            paths.append(item[fk])
                    for fk in ("verify_screenshots",):
                        if fk in item and isinstance(item[fk], list):
                            paths.extend(item[fk])
        elif isinstance(val, dict):
            for sub_key, sub_val in val.items():
                if isinstance(sub_val, list):
                    paths.extend(p for p in sub_val if isinstance(p, str))
        elif isinstance(val, str):
            paths.append(val)

        for p in paths:
            if p and not os.path.exists(p):
                mat_missing.append({"attachments_key": key, "path": p})
            elif p:
                mat_found += 1

    # 证书有效期检查（从 fill_actions 的 value 中找日期信息）
    expired_certs: list[dict] = []
    valid_certs: int = 0

    if deadline:
        for a in actions:
            fname = a.get("field_name", "")
            val = str(a.get("value", ""))
            if "valid_to" in fname or "有效期" in fname or "截止" in fname:
                cert_date = _parse_chinese_date(val)
                if cert_date:
                    if cert_date < deadline:
                        expired_certs.append({
                            "field_name": fname,
                            "valid_to": val,
                            "deadline": deadline_str,
                            "anchor_id": a.get("anchor_id", ""),
                        })
                    else:
                        valid_certs += 1

    return {
        "files_existing": existing_files,
        "files_missing": len(missing_files),
        "materials_found": mat_found,
        "materials_missing": len(mat_missing),
        "certs_valid": valid_certs,
        "certs_expired": len(expired_certs),
        "details": {
            "missing_action_files": missing_files,
            "missing_material_files": mat_missing,
            "expired_certificates": expired_certs,
        },
    }


# ---------------------------------------------------------------------------
# 4. 格式检查
# ---------------------------------------------------------------------------
def _check_format(actions: list[dict]) -> dict:
    """检查签章行填写和表格空单元格。"""

    # 签章相关字段
    SIGNATURE_FIELDS = (
        "company_name", "seal", "signature", "印章",
        "service_date", "date", "日期",
    )
    SIGNATURE_BLOCK_TYPES = (
        "bid_letter", "commitment", "authorization_letter",
        "integrity_commitment", "related_party_disclosure",
    )

    signature_filled: list[dict] = []
    signature_missing: list[dict] = []

    for a in actions:
        fname = a.get("field_name", "")
        bt = a.get("metadata", {}).get("block_type", "")
        val = str(a.get("value", "")).strip()

        is_sig_field = any(k in fname for k in SIGNATURE_FIELDS) and bt in SIGNATURE_BLOCK_TYPES
        if is_sig_field:
            entry = {
                "field_name": fname,
                "block_type": bt,
                "anchor_id": a.get("anchor_id", ""),
            }
            if val and val not in ("待人工确认", "待补充", "待确认"):
                signature_filled.append(entry)
            else:
                entry["value"] = val
                signature_missing.append(entry)

    # 表格空单元格检查
    empty_table_cells: list[dict] = []
    filled_table_cells: int = 0

    for a in actions:
        if a.get("target_type") == "table_cell":
            val = str(a.get("value", "")).strip()
            if not val or val in ("待人工确认", "待补充", "待确认"):
                empty_table_cells.append({
                    "field_name": a.get("field_name", ""),
                    "anchor_id": a.get("anchor_id", ""),
                    "block_type": a.get("metadata", {}).get("block_type", ""),
                })
            else:
                filled_table_cells += 1

    return {
        "signature_filled": len(signature_filled),
        "signature_missing": len(signature_missing),
        "table_cells_filled": filled_table_cells,
        "table_cells_empty": len(empty_table_cells),
        "details": {
            "missing_signatures": signature_missing,
            "empty_table_cells": empty_table_cells,
        },
    }


# ---------------------------------------------------------------------------
# 主函数
# ---------------------------------------------------------------------------
def run_review(
    requirements_spec_path: str,
    fill_actions_path: str,
    instruction_path: str | None = None,
    materials_path: str | None = None,
) -> dict:
    """执行全部 4 类检查，返回 review_checklist。"""

    # 读取输入文件
    with open(requirements_spec_path, "r", encoding="utf-8") as f:
        spec = json.load(f)

    with open(fill_actions_path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    # fill_actions 可能直接是列表，也可能包在 fill_actions 字段里
    if isinstance(raw, list):
        actions = raw
    else:
        actions = raw.get("fill_actions", [])

    instruction: dict = {}
    if instruction_path and Path(instruction_path).exists():
        with open(instruction_path, "r", encoding="utf-8") as f:
            instruction = json.load(f)

    materials: dict = {}
    if materials_path and Path(materials_path).exists():
        with open(materials_path, "r", encoding="utf-8") as f:
            materials = json.load(f)

    sections = spec.get("section_requirements", [])
    overrides = instruction.get("section_overrides", [])
    deadline = spec.get("project_info", {}).get("deadline")

    # 执行 4 类检查
    completeness = _check_completeness(sections, actions, overrides, instruction)
    consistency = _check_consistency(actions, instruction)
    evidence = _check_evidence_validity(actions, materials, deadline)
    fmt = _check_format(actions)

    # 汇总
    has_critical = (
        completeness["failed"] > 0
        or not consistency["passed"]
        or evidence["files_missing"] > 0
        or evidence["certs_expired"] > 0
        or fmt["signature_missing"] > 0
    )

    checklist = {
        "review_timestamp": datetime.now().isoformat(),
        "overall_status": "needs_review" if has_critical else "passed",
        "auto_checks": {
            "completeness": completeness,
            "consistency": consistency,
            "evidence_validity": evidence,
            "format": fmt,
        },
        "summary": {
            "total_issues": (
                completeness["failed"]
                + len(consistency["issues"])
                + evidence["files_missing"]
                + evidence["materials_missing"]
                + evidence["certs_expired"]
                + fmt["signature_missing"]
                + fmt["table_cells_empty"]
                + completeness["placeholder_count"]
            ),
            "critical_issues": (
                completeness["failed"]
                + sum(1 for i in consistency["issues"] if i.get("severity") == "high")
                + evidence["certs_expired"]
                + fmt["signature_missing"]
            ),
        },
    }

    return checklist


def main() -> None:
    parser = argparse.ArgumentParser(description="标书自动审核工具")
    parser.add_argument(
        "--requirements-spec", required=True,
        help="需求规格书 JSON 路径",
    )
    parser.add_argument(
        "--fill-actions", required=True,
        help="fill_actions JSON 路径",
    )
    parser.add_argument(
        "--instruction", default=None,
        help="instruction JSON 路径（可选，用于一致性检查）",
    )
    parser.add_argument(
        "--materials", default=None,
        help="materials JSON 路径（可选，用于素材有效性检查）",
    )
    parser.add_argument(
        "--output", "-o", default=None,
        help="输出路径（默认打印到 stdout）",
    )
    args = parser.parse_args()

    checklist = run_review(
        args.requirements_spec,
        args.fill_actions,
        args.instruction,
        args.materials,
    )

    output_text = json.dumps(checklist, ensure_ascii=False, indent=2)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output_text, encoding="utf-8")
        print(f"review_checklist 已保存: {out_path}")
    else:
        print(output_text)

    # 打印摘要
    summary = checklist["summary"]
    status = checklist["overall_status"]
    print()
    print("=" * 60)
    print("标书审核报告摘要")
    print("=" * 60)

    compl = checklist["auto_checks"]["completeness"]
    print(f"  完整性: {compl['passed']}/{compl['total_sections']} sections 已覆盖"
          f"  (未覆盖: {compl['failed']})")
    print(f"  占位符: {compl['placeholder_count']} 个待确认字段")

    cons = checklist["auto_checks"]["consistency"]
    cons_issues = len(cons["issues"])
    cons_msg = "通过" if cons["passed"] else f"发现 {cons_issues} 个问题"
    print(f"  一致性: {cons_msg}")

    ev = checklist["auto_checks"]["evidence_validity"]
    print(f"  素材:   文件 {ev['files_existing']} 存在 / {ev['files_missing']} 缺失"
          f"  证书 {ev['certs_valid']} 有效 / {ev['certs_expired']} 过期")

    fm = checklist["auto_checks"]["format"]
    print(f"  签章:   {fm['signature_filled']} 已填 / {fm['signature_missing']} 缺失")
    print(f"  表格:   {fm['table_cells_filled']} 已填 / {fm['table_cells_empty']} 空")

    print()
    print(f"  总问题数: {summary['total_issues']}  (关键: {summary['critical_issues']})")
    print(f"  状态: [{status.upper()}]")

    if status != "passed":
        sys.exit(1)


if __name__ == "__main__":
    main()
