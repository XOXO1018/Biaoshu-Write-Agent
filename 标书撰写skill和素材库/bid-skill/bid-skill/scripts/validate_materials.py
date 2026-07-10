
"""素材完整性校验。

用法：
  python validate_materials.py --requirements-spec <requirements_spec.json> --materials <materials.json> [--registry <image_registry.jsonl>]

对照 requirements_spec.json 中的 section_requirements 和 scoring_matrix，
检查 materials.json 是否提供了完整的素材。

检查项：
  1. evidence_attach 类型的 section 是否有对应素材
  2. 需要结构化数据的字段是否只给了扁平列表
  3. 素材路径是否指向实际存在的文件
  4. 数量是否满足评分规则的约束
  5. 结构化字段值是否能在素材库索引中反查到（防止编造数据）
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
import sys
from pathlib import Path


# 已知需要结构化格式的字段
STRUCTURED_FIELD_RULES = {
    "iso_certifications": {
        "flat_fallback": "iso_certification_pages",
        "required_keys": ["iso_code", "system_name", "cert_image", "verify_screenshots"],
        "description": "管理体系认证（需包含证书图片+官网查验截图）",
    },
}

# section title 关键词 → attachments 中期望的 key
SECTION_MATERIAL_MAP = {
    "营业执照": ["company_license"],
    "资质证书": ["qualification_certificate_pages"],
    "管理体系认证": ["iso_certifications"],
    "企业信誉": ["tax_credit_pages"],
    "财务报告": ["financial_report_2023_pages", "financial_report_2024_pages"],
    "从业年限": ["years_of_experience_pages"],
    "业绩案例": ["performance_contract_pages"],
    "服务团队": ["team_cert_pages"],
    "法定代表人授权书": ["legal_representative_id_front", "legal_representative_id_back",
                    "authorized_representative_id_front", "authorized_representative_id_back"],
}


def _load_registry(registry_path: Path) -> dict[str, dict]:
    """加载素材库索引，返回 {image_name: structured_fields} 映射。"""
    registry = {}
    if not registry_path.exists():
        return registry
    with open(registry_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            name = record.get("image_name", "")
            sf = record.get("structured_fields", {})
            # 提取所有有值的字段
            values = {}
            for field_key, field_data in sf.items():
                if isinstance(field_data, dict):
                    val = field_data.get("value", "")
                    if val and val not in ("待补充", "待确认", "待人工确认"):
                        values[field_key] = val
            if values:
                registry[name] = values
            # 也按完整路径索引
            file_path = record.get("file_path", "")
            if file_path and values:
                registry[file_path] = values
    return registry


# 结构化字段中需要反查索引的字段名
_TRACEABLE_FIELDS = {"issuer", "valid_to", "certificate_number"}


def _check_data_provenance(
    attachments: dict,
    registry: dict[str, dict],
) -> tuple[list[dict], list[dict]]:
    """检查结构化字段值是否能在素材库索引中找到对应记录。"""
    errors: list[dict] = []
    passed: list[dict] = []

    for struct_key in STRUCTURED_FIELD_RULES:
        items = attachments.get(struct_key, [])
        if not isinstance(items, list):
            continue
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            cert_image = item.get("cert_image", "")
            cert_name = Path(cert_image).name if cert_image else ""

            for field_name in _TRACEABLE_FIELDS:
                value = item.get(field_name, "")
                if not value:
                    continue

                # 在索引中反查：先按证书图片名查，再全索引扫描
                found = False
                if cert_name and cert_name in registry:
                    index_value = registry[cert_name].get(field_name, "")
                    if index_value and index_value in value or value in index_value:
                        found = True

                if not found:
                    # 全索引扫描
                    for reg_name, reg_fields in registry.items():
                        reg_val = reg_fields.get(field_name, "")
                        if reg_val and (reg_val in value or value in reg_val):
                            found = True
                            break

                if found:
                    passed.append({
                        "check": "data_provenance",
                        "field": f"{struct_key}[{i}].{field_name}",
                        "message": f"'{value}' 在素材库索引中有对应记录",
                    })
                else:
                    errors.append({
                        "check": "data_provenance",
                        "field": f"{struct_key}[{i}].{field_name}",
                        "message": f"'{value}' 在素材库索引中找不到对应记录，可能是编造数据",
                    })

    return errors, passed


def validate(requirements_spec: dict, materials: dict, registry: dict[str, dict] | None = None) -> dict:
    """验证 materials 完整性，返回报告。"""
    attachments = materials.get("attachments", {})
    section_reqs = requirements_spec.get("section_requirements", [])
    scoring_matrix = requirements_spec.get("scoring_matrix", [])

    errors: list[dict] = []
    warnings: list[dict] = []
    passed: list[dict] = []

    # 1. 检查结构化字段是否只给了扁平列表
    for struct_key, rule in STRUCTURED_FIELD_RULES.items():
        flat_key = rule["flat_fallback"]
        has_structured = struct_key in attachments and attachments[struct_key]
        has_flat = flat_key in attachments and attachments[flat_key]

        if has_flat and not has_structured:
            errors.append({
                "check": "structured_format",
                "field": struct_key,
                "message": f"只有扁平列表 '{flat_key}'，缺少结构化数据 '{struct_key}'。"
                           f"builder 会走回退路径，表格不填、查验截图不插。"
                           f"需要的字段: {rule['required_keys']}",
                "description": rule["description"],
            })
        elif has_structured:
            # 检查结构化数据的完整性
            items = attachments[struct_key]
            for i, item in enumerate(items):
                missing_keys = [k for k in rule["required_keys"] if not item.get(k)]
                if missing_keys:
                    warnings.append({
                        "check": "structured_completeness",
                        "field": f"{struct_key}[{i}]",
                        "message": f"缺少字段: {missing_keys}",
                    })
            passed.append({
                "check": "structured_format",
                "field": struct_key,
                "message": f"结构化数据完整，共 {len(items)} 条",
            })

    # 2. 检查每个 evidence_attach section 是否有对应素材
    for section in section_reqs:
        section_type = section.get("type", "")
        title = section.get("title", "")

        if section_type != "evidence_attach":
            continue

        # 找对应的 attachments key
        matched_keys = []
        for keyword, keys in SECTION_MATERIAL_MAP.items():
            if keyword in title:
                matched_keys = keys
                break

        if not matched_keys:
            warnings.append({
                "check": "section_material_mapping",
                "section": title,
                "message": f"未找到 section '{title}' 对应的素材映射规则，需人工确认",
            })
            continue

        for key in matched_keys:
            value = attachments.get(key)
            if value is None or value == [] or value == "":
                errors.append({
                    "check": "missing_material",
                    "section": title,
                    "field": key,
                    "message": f"section '{title}' 需要素材 '{key}'，但 materials.json 中缺失",
                })
            elif isinstance(value, str):
                if not Path(value).exists():
                    errors.append({
                        "check": "file_not_found",
                        "section": title,
                        "field": key,
                        "message": f"文件不存在: {value}",
                    })
                else:
                    passed.append({"check": "material_exists", "section": title, "field": key, "message": "OK"})
            elif isinstance(value, list):
                # list of str (paths) or list of dict (structured data)
                if value and isinstance(value[0], dict):
                    # 结构化数据列表，已在上面的 STRUCTURED_FIELD_RULES 检查中处理
                    passed.append({"check": "material_exists", "section": title, "field": key, "message": f"结构化数据 {len(value)} 条"})
                else:
                    missing_files = [p for p in value if p and not Path(p).exists()]
                    if missing_files:
                        errors.append({
                            "check": "file_not_found",
                            "section": title,
                            "field": key,
                            "message": f"{len(missing_files)} 个文件不存在: {missing_files[:3]}...",
                        })
                    else:
                        passed.append({"check": "material_exists", "section": title, "field": key, "message": f"{len(value)} 个文件全部存在"})
            elif isinstance(value, dict):
                # dict 类型（如 performance_contract_pages, team_cert_pages）
                total_files = sum(len(v) if isinstance(v, list) else 1 for v in value.values())
                passed.append({"check": "material_exists", "section": title, "field": key, "message": f"{len(value)} 组，共 {total_files} 个文件"})

    # 3. 检查评分规则的数量约束
    for scoring in scoring_matrix:
        qty = scoring.get("quantity_constraint")
        if not qty:
            continue
        related = scoring.get("related_section", "")
        item_name = scoring.get("item", "")
        warnings.append({
            "check": "quantity_constraint",
            "scoring_item": item_name,
            "related_section": related,
            "constraint": qty,
            "message": f"评分项 '{item_name}' 有数量约束 '{qty}'，请确认素材数量符合要求",
        })

    # 4. 数据来源校验（结构化字段值反查素材库索引）
    if registry:
        prov_errors, prov_passed = _check_data_provenance(attachments, registry)
        errors.extend(prov_errors)
        passed.extend(prov_passed)

    return {
        "status": "FAIL" if errors else "PASS",
        "errors": errors,
        "warnings": warnings,
        "passed": passed,
        "summary": {
            "total_checks": len(errors) + len(warnings) + len(passed),
            "errors": len(errors),
            "warnings": len(warnings),
            "passed": len(passed),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="验证 materials.json 完整性")
    parser.add_argument("--requirements-spec", required=True, help="requirements_spec.json 路径")
    parser.add_argument("--materials", required=True, help="materials.json 路径")
    parser.add_argument("--registry", default=None, help="素材库索引 image_registry.jsonl 路径（用于数据来源校验）")
    parser.add_argument("--output", "-o", default=None, help="输出报告路径（默认打印到 stdout）")
    args = parser.parse_args()

    req_spec = json.loads(Path(args.requirements_spec).read_text(encoding="utf-8"))
    materials = json.loads(Path(args.materials).read_text(encoding="utf-8"))

    registry = None
    if args.registry:
        registry = _load_registry(Path(args.registry))

    report = validate(req_spec, materials, registry)

    output_text = json.dumps(report, ensure_ascii=False, indent=2)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output_text, encoding="utf-8")
        print(f"验证报告已保存: {out_path}")
    else:
        print(output_text)

    # 打印摘要
    print(f"\n{'='*50}")
    print(f"验证结果: {report['status']}")
    print(f"  通过: {report['summary']['passed']}")
    print(f"  警告: {report['summary']['warnings']}")
    print(f"  错误: {report['summary']['errors']}")

    if report["errors"]:
        print(f"\n错误项:")
        for e in report["errors"]:
            print(f"  X [{e.get('check')}] {e['message']}")

    if report["warnings"]:
        print(f"\n警告项:")
        for w in report["warnings"]:
            print(f"  ! [{w.get('check')}] {w['message']}")

    sys.exit(1 if report["errors"] else 0)


if __name__ == "__main__":
    main()
