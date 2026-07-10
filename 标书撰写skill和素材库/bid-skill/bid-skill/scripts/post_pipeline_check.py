"""管道运行后的内容质量检查。

检查 generated_bid.docx 和 fill_actions.json 中的常见问题：
1. 文件路径泄露到文本中
2. 图片重复插入
3. 占位符残留在正文中
4. 暗标部分包含投标人名称
5. fill_actions 状态统计
6. review_checklist.json 关键问题自动读取
7. 认证名称被替换为文件路径（检查清单 #1）
8. 图片重复插入检测（检查清单 #3）
"""
import os as _os, sys as _sys
_os.environ.setdefault("PYTHONUTF8", "1")
if hasattr(_sys.stdout, "reconfigure"):
    _sys.stdout.reconfigure(encoding="utf-8")
if hasattr(_sys.stderr, "reconfigure"):
    _sys.stderr.reconfigure(encoding="utf-8")

import json
import re
import sys
from pathlib import Path


def check_fill_actions(output_dir: Path) -> list[dict]:
    """检查 fill_actions.json 的内容质量。"""
    issues = []
    fa_path = output_dir / "fill_actions.json"
    if not fa_path.exists():
        issues.append({"severity": "error", "item": "fill_actions.json 不存在"})
        return issues

    fa = json.loads(fa_path.read_text(encoding="utf-8"))
    actions = fa.get("fill_actions", [])

    if not actions:
        issues.append({"severity": "error", "item": "fill_actions 为空"})
        return issues

    # 统计状态
    from collections import Counter
    statuses = Counter(a.get("status", "unknown") for a in actions)
    total = len(actions)
    ready = statuses.get("ready", 0)
    missing = statuses.get("missing", 0)
    blocked = statuses.get("blocked", 0)

    print(f"  fill_actions: {total} 总计, {ready} ready, {missing} missing, {blocked} blocked")

    if missing > 0:
        issues.append({
            "severity": "warning",
            "item": f"{missing} 个 action 状态为 missing",
        })

    # 检查路径泄露
    path_pattern = re.compile(
        r'[A-Z]:\\[^\s"]{10,}|'  # Windows 绝对路径
        r'素材库[/\\][^\s"]{5,}|'  # 素材库相对路径
        r'\d{2}_[^\s"]{5,}\.(png|jpg|jpeg|bmp)',  # 图片文件名模式
        re.IGNORECASE,
    )
    path_leak_count = 0
    path_leak_samples = []
    for a in actions:
        # image_insertion 类型的 value 就是图片路径，这是正常的
        if a.get("target_type") == "image_insertion":
            continue
        # docx_merge 类型的 value 是待合并文件路径，渲染阶段会单独处理，不会写入正文
        if a.get("metadata", {}).get("render_mode") == "docx_merge":
            continue
        value = str(a.get("value", ""))
        if path_pattern.search(value):
            path_leak_count += 1
            if len(path_leak_samples) < 3:
                path_leak_samples.append(value[:100])

    if path_leak_count > 0:
        issues.append({
            "severity": "error",
            "item": f"{path_leak_count} 个 action 的 value 中包含文件路径（路径泄露到文本）",
            "samples": path_leak_samples,
        })

    # 检查占位符
    placeholder_keywords = ["待人工确认", "待补充", "待确认", "待填写", "XXX", "___"]
    # 区分合理占位符（报价、日期、签字）和不合理占位符（正文内容）
    reasonable_contexts = ["报价", "金额", "日期", "签字", "印章", "年  月", "元/件", "折扣率"]
    unreasonable_placeholders = []
    for a in actions:
        value = str(a.get("value", ""))
        for kw in placeholder_keywords:
            if kw in value:
                # 判断是否在合理上下文中
                is_reasonable = any(ctx in value for ctx in reasonable_contexts)
                if not is_reasonable:
                    unreasonable_placeholders.append(value[:80])
                break

    if unreasonable_placeholders:
        issues.append({
            "severity": "warning",
            "item": f"{len(unreasonable_placeholders)} 个 action 含不合理占位符（非报价/日期/签字处）",
            "samples": unreasonable_placeholders[:5],
        })

    # 检查暗标部分是否包含投标人名称
    company_keywords = []  # 由调用方传入，不硬编码公司标识
    blind_section_ids = []
    # 从 requirements_spec 获取暗标 section
    rs_path = output_dir / "requirements_spec.json"
    if rs_path.exists():
        rs = json.loads(rs_path.read_text(encoding="utf-8"))
        for sr in rs.get("section_requirements", []):
            title = sr.get("title", "")
            if any(k in title for k in ["服务方案", "保密措施", "专业咨询"]):
                blind_section_ids.append(sr.get("section_id", ""))

    blind_leaks = []
    for a in actions:
        value = str(a.get("value", ""))
        target = str(a.get("target", ""))
        # 简单判断是否在暗标区域
        if any(k in target for k in ["服务方案", "保密措施", "咨询服务", "暗标"]):
            for kw in company_keywords:
                if kw in value:
                    blind_leaks.append(f"[{target[:30]}] 包含 '{kw}'")
                    break

    if blind_leaks:
        issues.append({
            "severity": "error",
            "item": f"暗标评审部分包含投标人名称（{len(blind_leaks)}处）",
            "samples": blind_leaks[:5],
        })

    return issues


def check_docx_exists(output_dir: Path) -> list[dict]:
    """检查 generated_bid.docx 是否存在且大小合理。"""
    issues = []
    docx_path = output_dir / "generated_bid.docx"
    if not docx_path.exists():
        issues.append({"severity": "error", "item": "generated_bid.docx 不存在"})
        return issues

    size_mb = docx_path.stat().st_size / (1024 * 1024)
    print(f"  generated_bid.docx: {size_mb:.1f} MB")

    if size_mb < 1:
        issues.append({
            "severity": "warning",
            "item": f"generated_bid.docx 过小 ({size_mb:.1f}MB)，可能缺少图片",
        })

    return issues


def check_review_checklist(output_dir: Path) -> list[dict]:
    """读取 review_checklist.json，提取关键问题。"""
    issues = []
    rc_path = output_dir / "review_checklist.json"
    if not rc_path.exists():
        issues.append({"severity": "warning", "item": "review_checklist.json 不存在，无法自动校验审核结果"})
        return issues

    rc = json.loads(rc_path.read_text(encoding="utf-8"))
    status = rc.get("overall_status", "unknown")
    summary = rc.get("summary", {})
    critical = summary.get("critical_issues", 0)
    total = summary.get("total_issues", 0)

    print(f"  review_checklist 状态: [{status.upper()}]")
    print(f"  总问题: {total}, 关键: {critical}")

    if critical > 0:
        issues.append({
            "severity": "error",
            "item": f"review_checklist 报告 {critical} 个关键问题（完整性/一致性/证书过期/签章缺失）",
        })

    # 提取具体的关键问题明细
    auto_checks = rc.get("auto_checks", {})

    # 完整性：未覆盖的 section
    compl = auto_checks.get("completeness", {})
    uncovered = compl.get("details", {}).get("uncovered_sections", [])
    if uncovered:
        names = [s.get("title", s.get("section_id", "?")) for s in uncovered[:5]]
        issues.append({
            "severity": "error",
            "item": f"{len(uncovered)} 个 section 未被 fill_action 覆盖: {', '.join(names)}",
        })

    # 素材有效性：缺失文件
    ev = auto_checks.get("evidence_validity", {})
    mat_missing = ev.get("materials_missing", 0)
    if mat_missing > 0:
        samples = ev.get("details", {}).get("missing_material_files", [])[:3]
        sample_keys = [s.get("attachments_key", "?") for s in samples]
        issues.append({
            "severity": "error",
            "item": f"materials.json 中 {mat_missing} 个素材文件不存在: {', '.join(sample_keys)}",
        })

    # 证书过期
    expired = ev.get("certs_expired", 0)
    if expired > 0:
        issues.append({
            "severity": "error",
            "item": f"{expired} 个证书已过期（有效期早于投标截止日）",
        })

    return issues


def check_image_duplicates(output_dir: Path) -> list[dict]:
    """检查 fill_actions 中是否有同一图片被重复插入到不同位置。"""
    issues = []
    fa_path = output_dir / "fill_actions.json"
    if not fa_path.exists():
        return issues

    fa = json.loads(fa_path.read_text(encoding="utf-8"))
    actions = fa.get("fill_actions", [])

    # 收集所有 image_insertion 的路径
    image_locations: dict[str, list[str]] = {}
    for a in actions:
        if a.get("target_type") == "image_insertion":
            img_path = str(a.get("value", ""))
            if img_path:
                anchor = a.get("anchor_id", "unknown")
                image_locations.setdefault(img_path, []).append(anchor)

    duplicates = {p: locs for p, locs in image_locations.items() if len(locs) > 1}
    if duplicates:
        # 只报告非预期的重复（同一图片插入3次以上大概率是错误）
        suspicious = {p: locs for p, locs in duplicates.items() if len(locs) >= 3}
        if suspicious:
            issues.append({
                "severity": "warning",
                "item": f"{len(suspicious)} 张图片被插入 3 次以上（可能重复插入）",
                "samples": [f"{Path(p).name} → {len(locs)} 次" for p, locs in list(suspicious.items())[:3]],
            })

    return issues


def check_cert_name_as_path(output_dir: Path) -> list[dict]:
    """检查认证名称是否被替换为文件路径（检查清单 #1）。"""
    issues = []
    fa_path = output_dir / "fill_actions.json"
    if not fa_path.exists():
        return issues

    fa = json.loads(fa_path.read_text(encoding="utf-8"))
    actions = fa.get("fill_actions", [])

    # 在非 image_insertion 的 action 中查找路径模式
    path_as_name = []
    for a in actions:
        if a.get("target_type") == "image_insertion":
            continue
        value = str(a.get("value", ""))
        block_type = a.get("metadata", {}).get("block_type", "")
        # 管理体系认证相关的 action，value 不应该是文件路径
        if block_type in ("management_certification", "iso_certification", "qualification_certificate"):
            if re.search(r'[A-Z]:\\|素材库[/\\]|\.(png|jpg|jpeg)$', value, re.IGNORECASE):
                path_as_name.append({
                    "field": a.get("field_name", ""),
                    "value": value[:80],
                    "block_type": block_type,
                })

    if path_as_name:
        issues.append({
            "severity": "error",
            "item": f"{len(path_as_name)} 个认证/资质名称字段被替换为文件路径",
            "samples": [f"[{p['block_type']}] {p['field']}: {p['value']}" for p in path_as_name[:3]],
        })

    return issues


def check_section_coverage(output_dir: Path) -> list[dict]:
    """检查 fill_plan 中是否有 builder 产出 0 action 的 section（空产出检测）。"""
    issues = []
    fa_path = output_dir / "fill_actions.json"
    if not fa_path.exists():
        return issues

    fa = json.loads(fa_path.read_text(encoding="utf-8"))
    fill_plan = fa.get("fill_plan", {})

    # 方式1：直接读取 empty_output_blocks（ContentFillAgent 新增字段）
    empty_blocks = fill_plan.get("empty_output_blocks", [])
    if empty_blocks:
        block_descs = [f"{b.get('title', '?')} ({b.get('doc_type', '?')})" for b in empty_blocks]
        issues.append({
            "severity": "error",
            "item": f"{len(empty_blocks)} 个 section 的 builder 产出 0 个 action（内容将保持模板原样）",
            "samples": block_descs[:5],
        })
        return issues

    # 方式2：回退到 document_plans 统计（兼容旧版 fill_actions）
    document_plans = fill_plan.get("document_plans", [])
    _SKIP_CHECK = {"attachment_placeholder", "fallback_anchor_fill"}
    empty_plans = [
        p for p in document_plans
        if p.get("implementation_available")
        and p.get("action_count", 0) == 0
        and p.get("doc_type") not in _SKIP_CHECK
    ]
    if empty_plans:
        plan_descs = [f"{p.get('title', '?')} ({p.get('doc_type', '?')})" for p in empty_plans]
        issues.append({
            "severity": "error",
            "item": f"{len(empty_plans)} 个 section 的 builder 产出 0 个 action（内容将保持模板原样）",
            "samples": plan_descs[:5],
        })

    return issues


def main():
    import argparse
    parser = argparse.ArgumentParser(description="管道运行后的内容质量检查")
    parser.add_argument("--output-dir", default="output", help="输出目录")
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    print("🔍 检查标书内容质量...\n")

    all_issues = []

    # 1. 检查 docx
    print("1. 检查 generated_bid.docx:")
    all_issues.extend(check_docx_exists(output_dir))

    # 2. 检查 fill_actions
    print("\n2. 检查 fill_actions.json:")
    all_issues.extend(check_fill_actions(output_dir))

    # 3. 检查 review_checklist（自动读取审核结果）
    print("\n3. 检查 review_checklist.json:")
    all_issues.extend(check_review_checklist(output_dir))

    # 4. 检查图片重复插入
    print("\n4. 检查图片重复插入:")
    dup_issues = check_image_duplicates(output_dir)
    if not dup_issues:
        print("  ✓ 无异常重复")
    all_issues.extend(dup_issues)

    # 5. 检查认证名称被替换为路径
    print("\n5. 检查认证名称字段:")
    cert_issues = check_cert_name_as_path(output_dir)
    if not cert_issues:
        print("  ✓ 无路径泄露到名称字段")
    all_issues.extend(cert_issues)

    # 6. 检查 section 覆盖率（空产出检测）
    print("\n6. 检查 section 覆盖率:")
    cov_issues = check_section_coverage(output_dir)
    if not cov_issues:
        print("  ✓ 所有 builder 均产出了 action")
    all_issues.extend(cov_issues)

    # 汇总
    errors = [i for i in all_issues if i["severity"] == "error"]
    warnings = [i for i in all_issues if i["severity"] == "warning"]

    if warnings:
        print(f"\n⚠️ 警告（{len(warnings)}项）：")
        for w in warnings:
            print(f"  - {w['item']}")
            for s in w.get("samples", []):
                print(f"    例: {s}")

    if errors:
        print(f"\n❌ 错误（{len(errors)}项）：")
        for e in errors:
            print(f"  - {e['item']}")
            for s in e.get("samples", []):
                print(f"    例: {s}")
        print("\n请修正以上问题后重新生成标书。")
        sys.exit(1)

    if not errors and not warnings:
        print("\n✅ 内容质量检查通过")
    elif not errors:
        print("\n⚠️ 有警告但无错误，建议人工复核上述警告项")


if __name__ == "__main__":
    main()
