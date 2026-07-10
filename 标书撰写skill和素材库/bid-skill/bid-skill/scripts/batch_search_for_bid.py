"""步骤5加速器：批量检索素材并输出 builder 格式的 materials.json。

Claude 负责决策（选人、选业绩、选附件），本脚本负责执行（批量检索、格式组装、路径验证）。

用法：
  python batch_search_for_bid.py \
    --selection PROJECT_DIR/material_selection.json \
    --manifest 素材库skill/manifest.json \
    --root 素材库 \
    --output PROJECT_DIR/materials.json

输入 material_selection.json 由 Claude 在步骤5中构造，格式见下方。
输出 materials.json 直接符合 builder 要求，无需二次重构。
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
from datetime import datetime
from pathlib import Path


# ── 索引加载（只加载一次） ──

def _load_image_registry(indexes_dir: Path) -> list[dict]:
    path = indexes_dir / "image_registry.jsonl"
    if not path.exists():
        print(f"[错误] 索引文件不存在: {path}", file=sys.stderr)
        return []
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def _load_contract_registry(indexes_dir: Path) -> list[dict]:
    path = indexes_dir / "contract_registry.jsonl"
    if not path.exists():
        return []
    records = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def _resolve_path(rec: dict, library_root: str) -> str:
    """从索引记录中解析出绝对路径（优先用相对路径字段，跨电脑可移植）。"""
    rel = rec.get("library_relative_path") or rec.get("relative_path") or ""
    if rel:
        return str(Path(library_root) / rel.replace("\\", "/"))
    return rec.get("path") or ""


# ── 图片检索 ──

def _search_person_images(
    registry: list[dict],
    person_name: str,
    library_root: str,
    include_patterns: list[str] | None = None,
    exclude_patterns: list[str] | None = None,
) -> list[str]:
    """按人名检索图片，返回 resolved_path 列表。"""
    # 默认只取证书类图片，排除身份证和劳动合同（这些走 attachments 字段，不放入团队证书）
    if include_patterns is None:
        include_patterns = ["注册证书", "资格证书", "执业会员证书", "协会查验截图", "社保缴纳证明", "养老保险"]
    if exclude_patterns is None:
        exclude_patterns = ["身份证", "劳动合同", "劳动关系"]

    results = []
    for rec in registry:
        subject = rec.get("final_subject_name") or rec.get("subject_name") or ""
        if subject != person_name:
            continue
        category = rec.get("category", "")
        if "11_人员简历及证书" not in category:
            continue
        image_name = rec.get("image_name", "")
        if any(p in image_name for p in exclude_patterns):
            continue
        if not any(p in image_name for p in include_patterns):
            continue
        resolved = _resolve_path(rec, library_root)
        if resolved and Path(resolved).exists():
            results.append(resolved)
    return results


def _search_category_images(
    registry: list[dict],
    category_prefix: str,
    library_root: str,
    query_keywords: list[str] | str | None = None,
    subject_name: str | None = None,
    exclude_keywords: list[str] | str | None = None,
    sub_category: str | None = None,
    exclude_sub_category: str | None = None,
    limit: int = 50,
) -> list[str]:
    """按分类检索图片。"""
    # 防御：字符串自动转为列表，避免逐字符迭代导致过滤失效
    if isinstance(query_keywords, str):
        query_keywords = [query_keywords]
    if isinstance(exclude_keywords, str):
        exclude_keywords = [exclude_keywords]
    results = []
    for rec in registry:
        cat = rec.get("category", "")
        if category_prefix not in cat:
            continue
        if sub_category:
            rec_sub = rec.get("sub_category", "")
            if sub_category not in rec_sub:
                continue
        if exclude_sub_category:
            rec_sub = rec.get("sub_category", "")
            if exclude_sub_category in rec_sub:
                continue
        if subject_name:
            subj = rec.get("final_subject_name") or rec.get("subject_name") or ""
            if subj != subject_name:
                continue
        image_name = rec.get("image_name", "")
        if query_keywords and not any(kw in image_name for kw in query_keywords):
            continue
        if exclude_keywords and any(kw in image_name for kw in exclude_keywords):
            continue
        resolved = _resolve_path(rec, library_root)
        if resolved and Path(resolved).exists():
            results.append(resolved)
        if len(results) >= limit:
            break
    return results


def _search_contract_images(
    registry: list[dict],
    contract_dir: str,
    library_root: str,
) -> list[str]:
    """按业绩合同目录检索图片。"""
    results = []
    target_dir = contract_dir.replace("\\", "/").rstrip("/")
    for rec in registry:
        rel = (rec.get("library_relative_path") or rec.get("relative_path") or "").replace("\\", "/")
        if rel == target_dir or rel.startswith(target_dir + "/"):
            resolved = _resolve_path(rec, library_root)
            if resolved and Path(resolved).exists():
                results.append(resolved)
    return sorted(results)


# ── ISO 认证结构化构建 ──

# 支持的三大管理体系认证，顺序决定输出顺序
# 元组格式：(ISO代码, 查验截图的 image_name 关键词)
_ISO_SYSTEMS = [
    ("ISO9001", "质量管理体系认证证书官网查验截图"),
    ("ISO14001", "环境管理体系认证证书官网查验截图"),
    ("ISO45001", "职业健康安全管理体系认证证书官网查验截图"),
]

# 当 company_qualifications.md 中未填写体系名称时的兜底默认值
_ISO_NAME_DEFAULTS = {
    "ISO9001": "质量管理体系认证",
    "ISO14001": "环境管理体系认证",
    "ISO45001": "职业健康安全管理体系认证",
}


def _parse_qualifications_md(library_root: str) -> dict[str, str]:
    """从 company_qualifications.md 解析 ISO 相关字段（iso_9001, iso_9001_scope 等）。"""
    path = Path(library_root) / "00_公司核心信息" / "company_qualifications.md"
    if not path.exists():
        return {}
    result: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        m = re.match(r"^-\s*([^:：]+)\s*[：:]\s*(.+)$", line)
        if m:
            key = m.group(1).strip()
            value = m.group(2).strip().strip("`")
            result[key] = value
    return result


def _extract_iso_cert_name(raw: str) -> str:
    """从 'ISO9001质量管理体系认证（认证标准：ISO9001:2015）' 提取 '质量管理体系认证'。"""
    name = raw.split("（")[0].strip()
    for prefix in ("ISO9001", "ISO14001", "ISO45001"):
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    return name.strip() or raw


def _build_iso_certifications_structured(
    registry: list[dict],
    library_root: str,
) -> list[dict]:
    """从 image_registry + company_qualifications.md 构建 ManagementCertificationBuilder 期望的结构化数据。

    返回格式与 MaterialLibraryProfileLoader._build_iso_certifications() 一致：
    [{"iso_code", "system_name", "scope", "issuer", "valid_to", "cert_image", "verify_screenshots"}, ...]
    """
    # 1. 从 company_qualifications.md 读取体系名称和范围
    qual = _parse_qualifications_md(library_root)
    name_map = {
        "ISO9001": _extract_iso_cert_name(qual.get("iso_9001", _ISO_NAME_DEFAULTS["ISO9001"])),
        "ISO14001": _extract_iso_cert_name(qual.get("iso_14001", _ISO_NAME_DEFAULTS["ISO14001"])),
        "ISO45001": _extract_iso_cert_name(qual.get("iso_45001", _ISO_NAME_DEFAULTS["ISO45001"])),
    }
    scope_map = {
        "ISO9001": qual.get("iso_9001_scope", "【待人工确认】"),
        "ISO14001": qual.get("iso_14001_scope", "【待人工确认】"),
        "ISO45001": qual.get("iso_45001_scope", "【待人工确认】"),
    }

    # 2. 从 registry 提取 structured_fields（issuer, valid_to）
    reject_values = ("待补充", "待确认", "待人工确认", "")
    iso_meta: dict[str, dict[str, str]] = {}
    for entry in registry:
        name = entry.get("image_name", "")
        for code in ("ISO9001", "ISO14001", "ISO45001"):
            if name.startswith(f"{code}_") and "官网查验截图" not in name:
                fields = entry.get("structured_fields", {})
                issuer_val = fields.get("issuer", {}).get("value", "")
                valid_val = fields.get("valid_to", {}).get("value", "")
                data: dict[str, str] = {}
                if issuer_val and issuer_val not in reject_values:
                    data["issuer"] = issuer_val
                if valid_val and valid_val not in reject_values:
                    data["valid_to"] = valid_val
                if data:
                    iso_meta[code] = data
                break

    # 3. 按体系检索证书图片和查验截图
    result = []
    for iso_code, verify_prefix in _ISO_SYSTEMS:
        # 查找证书图片（以 ISO9001_ 开头，不含"官网查验截图"）
        cert_image = ""
        for rec in registry:
            img_name = rec.get("image_name", "")
            if img_name.startswith(f"{iso_code}_") and "官网查验截图" not in img_name:
                resolved = _resolve_path(rec, library_root)
                if resolved and Path(resolved).exists():
                    cert_image = resolved
                    break
        if not cert_image:
            continue

        # 查找查验截图（image_name 含 verify_prefix）
        verify_screenshots = []
        for rec in registry:
            img_name = rec.get("image_name", "")
            if verify_prefix in img_name:
                resolved = _resolve_path(rec, library_root)
                if resolved and Path(resolved).exists():
                    verify_screenshots.append(resolved)

        meta = iso_meta.get(iso_code, {})
        result.append({
            "iso_code": iso_code,
            "system_name": name_map.get(iso_code, "【待人工确认】"),
            "scope": scope_map.get(iso_code, "【待人工确认】"),
            "issuer": meta.get("issuer", "【待人工确认】"),
            "valid_to": meta.get("valid_to", "【待人工确认】"),
            "cert_image": cert_image,
            "verify_screenshots": verify_screenshots,
        })
    return result


# ── FIELD_SPEC：每个标准键名的检索策略、输出类型、默认参数 ──
# Claude 只需在 material_selection.json 中写 field 名 + 可选覆盖参数，
# 脚本根据此表决定怎么搜、输出什么类型。
# 格式: field_name → (strategy, output_type, default_params)
#   strategy:
#     "category_search"  - 按分类目录 + 关键词过滤检索图片
#     "person_search"    - 按人名检索证书图片，返回 {人名: [路径]}
#     "contract_search"  - 按合同目录检索业绩图片，返回 {合同名: [路径]}
#     "auto_structured"  - 自动构建结构化数据（ISO认证/税收信用），不走图片检索
#     "identity_pair"    - 检索身份证正反面对，返回 [正面, 反面]
#   output_type: "str" | "list[str]" | "list[dict]" | "dict[str,list[str]]"
#   default_params: 传给对应 _execute_* 函数的默认参数，可被 material_selection 中的值覆盖

FIELD_SPEC: dict[str, tuple[str, str, dict]] = {
    # 证照类
    "company_license":        ("category_search", "str",  {"category": "01_营业执照", "sub_category": "总公司", "exclude_sub_category": "分公司"}),
    # 证件类
    "legal_representative_id_front":  ("category_search", "str",  {"category": "02_法定代表人证件", "keywords": ["正面"]}),
    "legal_representative_id_back":   ("category_search", "str",  {"category": "02_法定代表人证件", "keywords": ["反面"]}),
    "authorized_representative_id_front":  ("category_search", "str",  {"category": "03_授权代表证件", "keywords": ["正面"]}),
    "authorized_representative_id_back":   ("category_search", "str",  {"category": "03_授权代表证件", "keywords": ["反面"]}),
    "authorized_representative_signature": ("category_search", "str",  {"category": "03_授权代表证件", "keywords": ["签字", "签名"]}),
    "authorized_representative_social_security_pages": ("category_search", "list[str]", {"category": "11_人员简历及证书", "keywords": ["社保缴纳证明"]}),
    "legal_representative_identity_pair":     ("identity_pair", "list[str]", {"category": "02_法定代表人证件"}),
    "authorized_representative_identity_pair": ("identity_pair", "list[str]", {"category": "03_授权代表证件"}),
    # 资质类
    "qualification_certificate_pages": ("category_search", "list[str]", {"category": "07_资质证书"}),
    "iso_certification_pages":         ("category_search", "list[str]", {"category": "07_资质证书", "keywords": ["ISO"]}),
    "iso_certifications":              ("auto_structured", "list[dict]", {}),
    "years_of_experience_pages":       ("category_search", "list[str]", {"category": "08_业绩案例", "limit": 10}),
    "credit_china_screenshot":         ("category_search", "list[str]", {"category": "10_信用信息截图", "keywords": ["信用中国"]}),
    "enterprise_credit_screenshot":    ("category_search", "list[str]", {"category": "10_信用信息截图", "keywords": ["企业信用", "国家企业"]}),
    "branch_certificates":             ("category_search", "list[str]", {"category": "01_营业执照", "sub_category": "分公司"}),
    # 财务类
    "financial_report_2023_pages": ("category_search", "list[str]", {"category": "04_财务报告", "keywords": ["2023"]}),
    "financial_report_2024_pages": ("category_search", "list[str]", {"category": "04_财务报告", "keywords": ["2024"]}),
    "tax_credit_pages":            ("category_search", "list[str]", {"category": "05_税收证明"}),
    "tax_credit_structured":       ("auto_structured", "list[dict]", {"category": "05_税收证明"}),
    "bank_account_info":           ("category_search", "str",  {"category": "14_投标保证金及银行材料", "keywords": ["基本存款", "开户信息"]}),
    "bank_account_permit":         ("category_search", "str",  {"category": "14_投标保证金及银行材料", "keywords": ["开户许可"]}),
    "bid_bond_deposit_receipt":    ("category_search", "str",  {"category": "14_投标保证金及银行材料", "keywords": ["保证金", "凭证"]}),
    # 业绩类
    "performance_contract_pages":  ("contract_search", "dict[str,list[str]]", {}),
    # 团队类
    "team_cert_pages":             ("person_search", "dict[str,list[str]]", {"category": "11_人员简历及证书"}),
    "evaluation_report_samples":   ("category_search", "list[str]", {"category": "12_评估报告案例"}),
    "social_security_pages":       ("category_search", "list[str]", {"category": "06_社保证明"}),
}

# 键名缩写 → 标准键名映射（兼容旧格式 / Claude 可能使用的简写）
# 新增字段时优先使用标准键名，此表仅作向后兼容
_SELECTION_TO_STANDARD: dict[str, str] = {
    "business_license": "company_license",
    "legal_rep_id": "legal_representative_id_front",
    "legal_rep_id_front": "legal_representative_id_front",
    "legal_rep_id_back": "legal_representative_id_back",
    "auth_rep_id_front": "authorized_representative_id_front",
    "auth_rep_id_back": "authorized_representative_id_back",
    "auth_rep_signature": "authorized_representative_signature",
    "auth_rep_social_security": "authorized_representative_social_security_pages",
    "financial_report_2023": "financial_report_2023_pages",
    "financial_report_2024": "financial_report_2024_pages",
    "tax_credit": "tax_credit_pages",
    "qualification_certificates": "qualification_certificate_pages",
    "iso_certification": "iso_certification_pages",
    "iso_9001": "iso_certification_pages",
    "iso_certifications_flat": "iso_certification_pages",
    "credit_china": "credit_china_screenshot",
    "credit_china_screenshots": "credit_china_screenshot",
    "enterprise_credit": "enterprise_credit_screenshot",
    "enterprise_credit_screenshots": "enterprise_credit_screenshot",
    "branch_licenses": "branch_certificates",
    "social_security_company": "social_security_pages",
    "social_security": "social_security_pages",
    "aaa_certificates": "qualification_certificate_pages",
    "office_lease": "branch_certificates",
    "tax_credit_screenshots": "tax_credit_pages",
}


def _merge_params(defaults: dict, overrides: dict) -> dict:
    """合并默认参数和 AI 提供的覆盖参数。AI 参数优先。"""
    merged = dict(defaults)
    for k, v in overrides.items():
        if k in ("skip", "reason", "force_list"):
            continue
        if v is not None and v != [] and v != "":
            merged[k] = v
    return merged


def _execute_category_search(
    registry: list[dict], library_root: str, params: dict, output_type: str,
) -> tuple:
    """执行分类检索，按 output_type 格式化结果。返回 (result, image_count)。"""
    paths = _search_category_images(
        registry, params.get("category", ""), library_root,
        query_keywords=params.get("keywords") or None,
        subject_name=params.get("subject_name") or params.get("person"),
        exclude_keywords=params.get("exclude_keywords") or None,
        sub_category=params.get("sub_category"),
        exclude_sub_category=params.get("exclude_sub_category"),
        limit=params.get("limit", 50),
    )
    if output_type == "str":
        return (paths[0] if paths else "", len(paths[:1]))
    return (paths, len(paths))


def _execute_identity_pair_search(
    registry: list[dict], library_root: str, params: dict,
) -> tuple:
    """检索身份证正反面对，返回 [正面, 反面] 列表。"""
    cat = params.get("category", "")
    front = _search_category_images(registry, cat, library_root,
                                    query_keywords=["正面"], limit=1)
    back = _search_category_images(registry, cat, library_root,
                                   query_keywords=["反面"], limit=1)
    pair = (front[:1] + back[:1])
    return (pair, len(pair))


def _execute_person_search(
    registry: list[dict], library_root: str, params: dict,
) -> tuple:
    """按人名分组检索证书图片，返回 {人名: [路径]}。"""
    persons = params.get("persons", [])
    result: dict[str, list[str]] = {}
    total = 0
    for name in persons:
        images = _search_person_images(registry, name, library_root)
        result[name] = images
        total += len(images)
    return (result, total)


def _execute_contract_search(
    registry: list[dict], library_root: str, params: dict,
) -> tuple:
    """按合同名称检索业绩合同图片，返回 {合同名: [路径]}。"""
    cases = params.get("cases", [])
    result: dict[str, list[str]] = {}
    total = 0
    for case_name in cases:
        images = _search_contract_images(registry, case_name, library_root)
        result[case_name] = images
        total += len(images)
    return (result, total)


# ── 主逻辑 ──

def build_materials(selection: dict, registry: list[dict], contracts: list[dict],
                    library_root: str) -> dict:
    """根据 Claude 的选择清单，批量检索并组装 materials.json。"""

    materials: dict = {
        "parse_run_id": selection.get("parse_run_id", ""),
        "generated_at": datetime.now().isoformat(),
        "library_root": library_root,
        "attachments": {},
        "service_team": {},
        "performance_cases": {},
        "service_plan": selection.get("service_plan", {}),
        "validation_summary": {},
    }

    stats = {"total_images": 0, "missing_paths": 0, "persons_matched": 0, "cases_matched": 0}

    # ── 1. 附件检索（基于 FIELD_SPEC 映射表） ──
    attachment_requests = selection.get("attachments", {})
    attachments: dict = {}
    renamed_keys: list[str] = []

    for raw_field, user_params in attachment_requests.items():
        # 1a. 键名标准化
        field_name = _SELECTION_TO_STANDARD.get(raw_field, raw_field)
        if field_name != raw_field:
            renamed_keys.append(f"{raw_field} → {field_name}")

        # 1b. 值必须是 dict
        if not isinstance(user_params, dict):
            print(f"  [错误] {field_name} 的值必须是 dict，实际为 {type(user_params).__name__}，跳过")
            continue

        # 1c. 跳过标记
        if user_params.get("skip"):
            print(f"  跳过 {field_name}: {user_params.get('reason', '用户标记跳过')}")
            continue

        # 1d. 查 FIELD_SPEC 获取默认策略
        spec_entry = FIELD_SPEC.get(field_name)
        if spec_entry is None:
            print(f"  [警告] 未知字段 {field_name}，跳过")
            continue
        strategy, output_type, default_params = spec_entry

        # 1e. 合并默认参数和 AI 覆盖参数
        params = _merge_params(default_params, user_params)

        # 1f. 按策略执行检索
        if strategy == "auto_structured" and field_name == "iso_certifications":
            structured = _build_iso_certifications_structured(registry, library_root)
            attachments[field_name] = structured
            img_count = sum(1 + len(c.get("verify_screenshots", [])) for c in structured)
            stats["total_images"] += img_count
        elif strategy == "auto_structured":
            attachments[field_name] = []
        elif strategy == "identity_pair":
            result, count = _execute_identity_pair_search(registry, library_root, params)
            attachments[field_name] = result
            stats["total_images"] += count
        elif strategy == "person_search":
            result, count = _execute_person_search(registry, library_root, params)
            attachments[field_name] = result
            stats["total_images"] += count
        elif strategy == "contract_search":
            result, count = _execute_contract_search(registry, library_root, params)
            attachments[field_name] = result
            stats["total_images"] += count
        else:
            result, count = _execute_category_search(registry, library_root, params, output_type)
            attachments[field_name] = result
            stats["total_images"] += count

        found_count = len(attachments[field_name]) if isinstance(attachments[field_name], (list, dict)) else (1 if attachments[field_name] else 0)
        print(f"  {field_name}: {found_count} 项")

    if renamed_keys:
        print(f"  键名标准化: {len(renamed_keys)} 个")
        for r in renamed_keys:
            print(f"    {r}")
    materials["attachments"] = attachments

    # ── 2. 服务团队检索 ──
    team_selection = selection.get("service_team", {})
    roster_input = team_selection.get("roster", [])
    roster_output = []

    for person in roster_input:
        name = person.get("name", "")
        include = person.get("image_include_patterns")
        exclude = person.get("image_exclude_patterns")
        images = _search_person_images(registry, name, library_root,
                                       include_patterns=include,
                                       exclude_patterns=exclude)
        roster_entry = {
            "name": name,
            "age": str(person.get("age", "")),
            "education": person.get("education", ""),
            "certificates": person.get("certificates", ""),
            "evaluation_work_years": person.get("evaluation_work_years", ""),
            "role": person.get("role", ""),
            "images": images,
        }
        roster_output.append(roster_entry)
        stats["total_images"] += len(images)
        if images:
            stats["persons_matched"] += 1

    materials["service_team"] = {
        "roster": roster_output,
        "table_index": team_selection.get("table_index"),
        "column_mapping": team_selection.get("column_mapping", {}),
        "stamp_paragraph_index": team_selection.get("stamp_paragraph_index"),
        "date_paragraph_index": team_selection.get("date_paragraph_index"),
        "proof_anchor_indexes": team_selection.get("proof_anchor_indexes", []),
    }

    # ── 3. 业绩案例检索 ──
    perf_selection = selection.get("performance_cases", {})
    perf_output = {}

    for cat_key in ("cat1", "cat2"):
        cases_input = perf_selection.get(cat_key, [])
        cases_output = []
        for case in cases_input:
            source_dir = case.get("source_dir", "")
            images = _search_contract_images(registry, source_dir, library_root)
            case_entry = {
                "client": case.get("client", ""),
                "contract_title": case.get("contract_title", ""),
                "contract_date": case.get("contract_date", ""),
                "bank_level": case.get("bank_level", ""),
                "industry": case.get("industry", ""),
                "standard_service_type": case.get("standard_service_type", ""),
                "contact_name": case.get("contact_name", ""),
                "contact_phone": case.get("contact_phone", ""),
                "images": images,
            }
            cases_output.append(case_entry)
            stats["total_images"] += len(images)
            stats["cases_matched"] += 1
        perf_output[cat_key] = cases_output

    perf_output["case_proof_anchors"] = perf_selection.get("case_proof_anchors", [])
    if "case_table_config" in perf_selection:
        perf_output["case_table_config"] = perf_selection["case_table_config"]
    raw_fm = perf_selection.get("field_mapping", {
        "contract_name": "contract_title",
        "sign_time": "contract_date",
        "level": "bank_level",
        "service_content": "standard_service_type",
    })
    # 清理旧映射：case 中已直接使用 "images" 键，不再需要 resolved_image_paths 映射
    if raw_fm.get("images") == "resolved_image_paths":
        del raw_fm["images"]
    perf_output["field_mapping"] = raw_fm
    materials["performance_cases"] = perf_output

    # ── 4. 验证汇总 ──
    materials["validation_summary"] = {
        "total_images": stats["total_images"],
        "service_team_members": len(roster_output),
        "service_team_with_images": stats["persons_matched"],
        "performance_cases_total": stats["cases_matched"],
        "library_root": library_root,
    }

    return materials


def main():
    parser = argparse.ArgumentParser(description="批量检索素材并输出 builder 格式的 materials.json")
    parser.add_argument("--selection", required=True, help="Claude 构造的选择清单 JSON")
    parser.add_argument("--manifest", required=True, help="素材库 manifest.json")
    parser.add_argument("--root", default=None, help="素材库实际根目录（覆盖 manifest 中的 library_root）")
    parser.add_argument("--output", default=None, help="输出文件路径（默认与 selection 同目录）")
    args = parser.parse_args()
    if args.output is None:
        args.output = str(Path(args.selection).parent / "materials.json")

    # 加载 manifest
    with open(args.manifest, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    # 确定实际根目录（以 manifest 所在目录为基准解析相对路径）
    manifest_dir = Path(args.manifest).resolve().parent
    if args.root:
        library_root = str(Path(args.root).resolve())
    else:
        raw_root = manifest.get("asset_library", {}).get("library_root", "")
        if raw_root:
            library_root = str((manifest_dir / raw_root).resolve())
        else:
            library_root = str(manifest_dir.parent)

    # 确定索引目录
    # image_registry 在 skill/indexes/，contract/personnel_cert_registry 在 data_root/indexes/
    skill_indexes_dir = manifest_dir / "indexes"
    asset_lib = manifest.get("asset_library", {})
    raw_data_root = asset_lib.get("data_root", "")
    if raw_data_root:
        data_indexes_dir = (manifest_dir / raw_data_root / "indexes").resolve()
    else:
        data_indexes_dir = (Path(library_root) / "图片素材库数据" / "indexes")

    # 加载选择清单
    with open(args.selection, "r", encoding="utf-8") as f:
        selection = json.load(f)

    # 一次性加载索引
    print(f"加载图片索引: {skill_indexes_dir / 'image_registry.jsonl'}")
    registry = _load_image_registry(skill_indexes_dir)
    print(f"  记录数: {len(registry)}")

    contracts = _load_contract_registry(data_indexes_dir)
    if not contracts:
        contracts = _load_contract_registry(skill_indexes_dir)
    if contracts:
        print(f"加载合同索引: {len(contracts)} 条")

    # 批量检索
    print(f"\n开始批量检索...")
    materials = build_materials(selection, registry, contracts, library_root)

    # 输出
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(materials, f, ensure_ascii=False, indent=2)

    vs = materials["validation_summary"]
    print(f"\n完成:")
    print(f"  总图片数: {vs['total_images']}")
    print(f"  团队成员: {vs['service_team_members']} 人 ({vs['service_team_with_images']} 人有图片)")
    print(f"  业绩案例: {vs['performance_cases_total']} 个")
    print(f"  输出: {output_path}")


if __name__ == "__main__":
    main()
