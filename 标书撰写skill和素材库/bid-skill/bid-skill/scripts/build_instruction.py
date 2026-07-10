"""第二期指令构建器：从 Claude 提供的 JSON 输入构建 instruction.json。

用法：
  python build_instruction.py \
    --company-info <company_info.json> \
    --basic-info <basic_info.json> \
    --materials <materials.json> \
    --output <instruction.json>

输入说明：
  --company-info: 企业信息 JSON（Claude 从素材库 00_公司核心信息/ 读取后构造）
    必须包含 company_name, legal_representative, unified_social_credit_code
    可选包含 address, phone, email, contacts, branches 等
    可选包含 attachments（素材路径映射）
    可选包含 company_introduction_docx, company_introduction_text

  --basic-info: 项目基本信息 JSON（Claude 从 chapters_content.json 提取；兼容期也可从 tender_parsed.json 章节提取）
    必须包含 project_name, bid_no
    可选包含 deadline, purchaser, budget, packages

  --materials: 素材匹配结果 JSON（Claude 调素材库 skill 后输出）
    格式：{ "attachments": { "key": "path_or_list", ... } }
    会合并到 enterprise_profile.attachments 中

输出：
  instruction.json，包含 mapped_fields, field_packs, enterprise_profile, basic_info
  可直接传给 template_filler.py

第一期的 generate_instruction.py 会自己调 MaterialLibraryProfileLoader 加载素材；
本脚本不再自动加载——所有数据由外部（Claude）传入。
"""
from __future__ import annotations

import _path_setup  # noqa: F401

import argparse
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from app.generation.field_pack_builder import FieldPackBuilder
from app.rules.material_mapping_rules import MaterialMappingRules


def _derive_sign_date(basic_info: dict) -> tuple[dict[str, str], str | None]:
    sign_date = basic_info.get("sign_date")
    if isinstance(sign_date, dict):
        display = sign_date.get("display_default")
        if display:
            return sign_date, display

    deadline = str(basic_info.get("deadline") or "")
    matched = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", deadline)
    if not matched:
        return {}, None

    base_date = datetime(
        year=int(matched.group(1)),
        month=int(matched.group(2)),
        day=int(matched.group(3)),
    ) - timedelta(days=1)
    derived = {
        "base_date": base_date.strftime("%Y-%m-%d"),
        "display_default": f"{base_date.year}年{base_date.month}月{base_date.day}日",
        "source": "deadline_minus_one_day",
    }
    basic_info["sign_date"] = derived
    return derived, derived["display_default"]


def build_instruction(
    company_info: dict,
    basic_info: dict,
    materials: dict | None = None,
) -> dict:
    """从 Claude 提供的结构化输入构建 instruction.json 内容。"""
    materials = materials or {}

    # 防御性断言：contacts 必须是嵌套 dict（防止 LLM 拍平结构）
    contacts = company_info.get("contacts")
    if contacts is not None and not isinstance(contacts, dict):
        raise ValueError(
            f"company_info['contacts'] 应为 dict，实际为 {type(contacts).__name__}。"
            f"请检查 company_info.json 的结构是否正确（contacts 应为嵌套对象）。"
        )

    # 1. 字段映射
    field_mapping = MaterialMappingRules().map_fields(
        ["company_name", "legal_representative", "unified_social_credit_code"],
        company_info,
    )

    # 2. 组装 mapped_fields
    mapped = field_mapping["mapped_fields"]
    _, normalized_sign_date = _derive_sign_date(basic_info)
    service_date = normalized_sign_date or "【待人工确认】"

    mapped_fields = {
        "project_name": basic_info.get("project_name") or "【待人工确认】",
        "bid_no": basic_info.get("bid_no") or "【待人工确认】",
        "company_name": mapped.get("company_name") or "【待人工确认】",
        "legal_representative": mapped.get("legal_representative") or "【待人工确认】",
        "service_date": service_date,
        "tax_rate": "【待填写】",
        "amount": "【待填写】",
    }

    # 3. 构建 field_packs（cover/authorization/qualification/pricing 四组字段包）
    field_packs = FieldPackBuilder().build(basic_info, field_mapping)
    mapped_fields["amount_upper"] = field_packs["pricing"].get("amount_upper") or "【待填写】"

    # 4. 组装 enterprise_profile
    #    以 company_info 为基础，合并 materials 中的 attachments。
    #    performance_contract_pages 强制以 materials 为准（空 dict 表示无业绩），
    #    避免回落到素材库全量合同导致业绩超出招标要求数量。
    enterprise_profile = dict(company_info)
    existing_attachments = enterprise_profile.get("attachments", {})
    if not isinstance(existing_attachments, dict):
        existing_attachments = {}
    material_attachments = materials.get("attachments", {}) if isinstance(materials, dict) else {}
    if not isinstance(material_attachments, dict):
        material_attachments = {}

    merged_attachments = dict(existing_attachments)
    merged_attachments.update(material_attachments)
    if "performance_contract_pages" in material_attachments:
        merged_attachments["performance_contract_pages"] = material_attachments["performance_contract_pages"]
    else:
        merged_attachments["performance_contract_pages"] = {}
    enterprise_profile["attachments"] = merged_attachments

    result = {
        "mapped_fields": mapped_fields,
        "field_packs": field_packs,
        "enterprise_profile": enterprise_profile,
        "basic_info": basic_info,
    }

    # builder 专用数据：service_team / performance_cases / service_plan 及新增 builder
    # 纯渲染架构的 builder 从 instruction.json 顶层字段读取，
    # 数据由 Claude 在步骤5准备并写入 materials.json。
    for key in (
        "service_team",
        "performance_cases",
        "service_plan",
        "tech_deviation_table",
        "contract_deviation_table",
        "local_service",
        "p2p_response",
        "requirement_response_table",
        "confidentiality_measures",
        "consulting_service",
        "pricing_table",
        "review_index",
        "customer_satisfaction",
        "table_overrides",
    ):
        if key in materials:
            result[key] = materials[key]

    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="构建 instruction.json（第二期）")
    parser.add_argument("--company-info", required=True, help="企业信息 JSON 路径")
    parser.add_argument("--basic-info", required=True, help="项目基本信息 JSON 路径")
    parser.add_argument("--materials", default=None, help="素材匹配结果 JSON 路径")
    parser.add_argument("--output", "-o", default=None, help="输出路径（默认打印到 stdout）")
    args = parser.parse_args()

    company_info = json.loads(Path(args.company_info).read_text(encoding="utf-8"))
    basic_info = json.loads(Path(args.basic_info).read_text(encoding="utf-8"))
    materials = None
    if args.materials:
        materials = json.loads(Path(args.materials).read_text(encoding="utf-8"))

    result = build_instruction(company_info, basic_info, materials)

    output_text = json.dumps(result, ensure_ascii=False, indent=2, default=str)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output_text, encoding="utf-8")
        print(f"instruction.json 已保存: {out_path}")
        print(f"  公司名: {result['mapped_fields'].get('company_name')}")
        print(f"  项目名: {result['mapped_fields'].get('project_name')}")
        print(f"  field_packs: {list(result['field_packs'].keys())}")
    else:
        print(output_text)


if __name__ == "__main__":
    main()
