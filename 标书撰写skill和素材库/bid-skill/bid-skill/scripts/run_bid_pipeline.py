"""标书生成管道脚本。

Claude 通过素材库 skill 智能匹配素材，产出四个判断文件：
  1. requirements_spec.json  — 需求规格书
  2. search_config.json      — 素材搜索配置（含检索策略记录）
  3. materials.json           — 已验证的素材清单（通过素材库 skill 检索+验证）
  4. content_overrides.json  — 文字内容 override（可选）

管道不再做素材搜索，所有素材必须由 Claude 通过素材库 skill 检索并验证后提供。

用法：
  python run_bid_pipeline.py \
    --tender-path <招标文件.docx> \
    --requirements-spec <requirements_spec.json> \
    --search-config <search_config.json> \
    --materials <materials.json> \
    [--content-overrides <content_overrides.json>] \
    --company-info <company_info.json> \
    --basic-info <basic_info.json> \
    --manifest <素材库manifest.json> \
    [--output-dir <输出目录>] \
    [--skip-parse] \
    [--skip-review]
"""
from __future__ import annotations

import _path_setup  # noqa: F401  — 注入 bid 项目路径

import argparse
import json
import sys
from pathlib import Path

from tender_parser import parse_tender, write_sidecar_outputs
from build_instruction import build_instruction
from template_filler import generate_fill_actions
from docx_renderer import render_docx
from validate_materials import validate as validate_materials
from bid_reviewer import run_review

from app.contracts.pipeline_schemas import validate_pipeline_inputs
from app.generation.material_library_profile_loader import MaterialLibraryProfileLoader
from app.config.project_settings import settings


def _resolve_output_dir(base_dir: Path, tender_path: Path, reuse: bool = False) -> Path:
    """根据招标文件名创建输出子文件夹，重名时追加数字后缀。
    reuse=True 时复用已有目录（用于 --skip-parse 场景）。
    """
    folder_name = Path(tender_path).stem
    candidate = base_dir / folder_name
    if not candidate.exists():
        candidate.mkdir(parents=True, exist_ok=True)
        return candidate
    if reuse:
        return candidate
    suffix = 1
    while True:
        candidate = base_dir / f"{folder_name}{suffix}"
        if not candidate.exists():
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        suffix += 1


def _load_template_structure(parsed: dict, output_dir: Path) -> dict:
    sidecar_path = output_dir / "template_structure.json"
    if sidecar_path.exists():
        return json.loads(sidecar_path.read_text(encoding="utf-8"))
    return parsed.get("template_structure", {})


def _load_section_ranges(parsed: dict, output_dir: Path) -> dict:
    sidecar_path = output_dir / "section_ranges.json"
    if sidecar_path.exists():
        return json.loads(sidecar_path.read_text(encoding="utf-8"))
    return parsed.get("section_ranges", {})


# ---------------------------------------------------------------------------
# 自动查找 anchor + 生成 overrides
# ---------------------------------------------------------------------------

def _paragraph_text(para: dict) -> str:
    return (para.get("raw_text") or para.get("text") or "").strip()


def _collect_section_ranges(parsed: dict, section_ranges_payload: dict | None = None) -> list[dict]:
    """优先从 section_ranges sidecar 读取，否则回退到 template_paragraphs 现算。"""
    if section_ranges_payload:
        sections = section_ranges_payload.get("sections", [])
        if sections:
            return [
                {
                    "section_id": item.get("section_id"),
                    "title": item.get("title", ""),
                    "start": item.get("start_paragraph_index"),
                    "end": item.get("end_paragraph_index"),
                    "next_start": item.get("next_section_start_index"),
                    "preferred_anchor_index": item.get("preferred_anchor_index"),
                }
                for item in sections
                if item.get("section_id")
            ]

    paragraphs = sorted(
        parsed.get("template_paragraphs", []),
        key=lambda item: item.get("paragraph_index", 0),
    )
    section_starts: list[dict] = []
    seen: set[str] = set()
    for para in paragraphs:
        block_id = para.get("block_id")
        if not block_id or not str(block_id).startswith("section-") or block_id in seen:
            continue
        seen.add(block_id)
        section_starts.append({
            "section_id": block_id,
            "start": para.get("paragraph_index"),
            "title": _paragraph_text(para),
        })

    ranges: list[dict] = []
    for i, item in enumerate(section_starts):
        start = item.get("start")
        if start is None:
            continue
        next_start = section_starts[i + 1]["start"] if i + 1 < len(section_starts) else None
        end = (next_start - 1) if next_start is not None else (paragraphs[-1].get("paragraph_index") if paragraphs else start)
        ranges.append({
            "section_id": item["section_id"],
            "title": item.get("title", ""),
            "start": start,
            "end": end,
            "next_start": next_start,
        })
    return ranges


def _find_section_range(section_id: str, parsed: dict, section_ranges_payload: dict | None = None) -> dict | None:
    for item in _collect_section_ranges(parsed, section_ranges_payload):
        if item["section_id"] == section_id:
            return item
    return None


def find_anchor_for_section(section_id: str, parsed: dict, section_ranges_payload: dict | None = None) -> int | None:
    """在 section 合法范围内选择锚点。

    优先级：
    1. section 内最后一个非空段后面的首个空段
    2. section 内首个空段
    3. section 内最后一个非空段
    4. section 起始段
    """
    section_range = _find_section_range(section_id, parsed, section_ranges_payload)
    if not section_range:
        return None

    preferred_anchor = section_range.get("preferred_anchor_index")
    if preferred_anchor is not None:
        return preferred_anchor

    start = section_range["start"]
    end = section_range["end"]
    paragraphs = sorted(
        (
            p for p in parsed.get("template_paragraphs", [])
            if p.get("paragraph_index") is not None and start <= p.get("paragraph_index") <= end
        ),
        key=lambda item: item.get("paragraph_index", 0),
    )
    if not paragraphs:
        return start

    first_empty = None
    last_non_empty_idx = None
    note_anchor = None

    for idx, para in enumerate(paragraphs):
        pidx = para.get("paragraph_index")
        text = _paragraph_text(para)
        is_empty = not text
        if is_empty and first_empty is None:
            first_empty = pidx
        if not is_empty:
            last_non_empty_idx = pidx
            if text.startswith("注") or "如无" in text or "附于此" in text:
                next_para = paragraphs[idx + 1] if idx + 1 < len(paragraphs) else None
                if next_para and not _paragraph_text(next_para):
                    note_anchor = next_para.get("paragraph_index")
                else:
                    note_anchor = pidx

    if note_anchor is not None:
        return note_anchor
    if last_non_empty_idx is not None:
        for para in paragraphs:
            pidx = para.get("paragraph_index")
            if pidx > last_non_empty_idx and not _paragraph_text(para):
                return pidx
    if first_empty is not None:
        return first_empty
    if last_non_empty_idx is not None:
        return last_non_empty_idx
    return start


def _collect_image_paths(value) -> list[str]:
    """从 materials.json 的一个字段值中收集所有图片路径。"""
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list):
        paths = []
        for item in value:
            if isinstance(item, str):
                paths.append(item)
            elif isinstance(item, dict):
                # 结构化数据：提取 cert_image + verify_screenshots 等路径字段
                for key in ("cert_image", "source_docx"):
                    if key in item and isinstance(item[key], str) and item[key]:
                        paths.append(item[key])
                for key in ("verify_screenshots",):
                    if key in item and isinstance(item[key], list):
                        paths.extend(p for p in item[key] if isinstance(p, str) and p)
        return paths
    if isinstance(value, dict):
        paths = []
        for sub_val in value.values():
            if isinstance(sub_val, list):
                paths.extend(p for p in sub_val if isinstance(p, str) and p)
            elif isinstance(sub_val, str) and sub_val:
                paths.append(sub_val)
        return paths
    return []


def build_section_overrides(
    search_config: dict,
    materials: dict,
    content_overrides: list[dict],
    parsed: dict,
    section_ranges_payload: dict | None = None,
    requirements_spec: dict | None = None,
    template_block_ids: set[str] | None = None,
) -> list[dict]:
    """根据 section_material_mapping 自动生成 evidence_attach overrides，
    并合并 content_overrides 中的 content_compose/docx_merge overrides。"""

    # 内置 builder 处理图片插入的 doc_type，不应通过 evidence_attach 重复插入
    _BUILDER_HANDLES_IMAGES = {
        "authorization_letter",
        "attachment_placeholder",
        "qualification_certificate",
        "management_certification",
        "enterprise_credit",
        "years_of_experience",
    }

    # 构建 section_id → doc_type 映射
    sid_to_doc_type: dict[str, str] = {}
    if requirements_spec:
        for sr in requirements_spec.get("section_requirements", []):
            sid = sr.get("section_id", "")
            dt = sr.get("doc_type", "")
            if sid and dt:
                sid_to_doc_type[sid] = dt

    overrides: list[dict] = []
    attachments = materials.get("attachments", {})
    mapping = search_config.get("section_material_mapping", [])
    used_image_paths: set[str] = set()
    for m in mapping:
        section_id = m["section_id"]
        mode = m.get("mode", "evidence_attach")

        doc_type = sid_to_doc_type.get(section_id, "")
        is_standalone_block = template_block_ids is None or section_id in template_block_ids
        if doc_type in _BUILDER_HANDLES_IMAGES and is_standalone_block:
            print(f"  [跳过] section {section_id}: doc_type={doc_type} 由内置 builder 处理图片，不生成 evidence_attach")
            continue

        # 收集图片路径
        images: list[str] = []

        # material_field (单个) 或 material_fields (多个)
        fields = []
        if "material_field" in m:
            fields.append(m["material_field"])
        if "material_fields" in m:
            fields.extend(m["material_fields"])

        extract_mode = m.get("extract")  # "images" / "all_values" / None

        for field_name in fields:
            value = attachments.get(field_name)
            if value is None:
                continue

            if extract_mode == "images":
                # 仅提取图片路径（从结构化数据）
                images.extend(_collect_image_paths(value))
            elif extract_mode == "all_values":
                # 提取所有路径值（从 grouped dict 或 list）
                images.extend(_collect_image_paths(value))
            else:
                # 默认：直接提取路径
                images.extend(_collect_image_paths(value))

        if not images:
            print(f"  [警告] section {section_id}: 未找到素材路径 (fields={fields})")
            continue

        deduped = [p for p in images if p not in used_image_paths]
        if len(deduped) < len(images):
            skipped = len(images) - len(deduped)
            print(f"  [去重] section {section_id}: 跳过 {skipped} 张已被其他 section 使用的图片")
        if not deduped:
            print(f"  [警告] section {section_id}: 去重后无剩余图片")
            continue
        used_image_paths.update(deduped)

        # 自动查找 anchor
        anchor = find_anchor_for_section(section_id, parsed, section_ranges_payload)
        section_range = _find_section_range(section_id, parsed, section_ranges_payload)
        if anchor is None or section_range is None:
            print(f"  [警告] section {section_id}: 未找到 anchor 段落")
            continue

        overrides.append({
            "section_id": section_id,
            "mode": mode,
            "images": deduped,
            "anchor_paragraph_index": anchor,
            "paragraph_range_start": section_range["start"],
            "paragraph_range_end": section_range["end"],
        })

    # 合并 content_overrides（已有 anchor 的直接用，没有的自动查找）
    for co in content_overrides:
        sid = co.get("section_id", "")
        section_range = _find_section_range(sid, parsed, section_ranges_payload) if sid else None
        if "anchor_paragraph_index" not in co or co["anchor_paragraph_index"] is None:
            anchor = find_anchor_for_section(sid, parsed, section_ranges_payload)
            if anchor is not None:
                co["anchor_paragraph_index"] = anchor
            else:
                print(f"  [警告] content_override {sid}: 未找到 anchor 段落")
                continue
        if section_range is not None:
            co.setdefault("paragraph_range_start", section_range["start"])
            co.setdefault("paragraph_range_end", section_range["end"])
        overrides.append(co)

    return overrides


# ---------------------------------------------------------------------------
# 主管道
# ---------------------------------------------------------------------------


def _validate_instruction_completeness(
    requirements_spec: dict,
    instruction: dict,
) -> None:
    """验证 instruction 是否覆盖了所有需要 builder 的章节。

    基于 requirements_spec.section_requirements 中的 doc_type 标注进行检查。
    """
    # 以下 doc_type 的 builder 自动从 context 读取数据并定位段落，
    # 不需要显式的 section_overrides 配置。
    AUTO_HANDLED_DOC_TYPES = {
        "bid_cover",
        "letter_of_bid",
        "bid_summary_table",
        "attachment_placeholder",
        "bid_bond_refund_account",
        "commitment_letter",
        "authorization_letter",
        "integrity_commitment",
        "bidder_introduction",
        "related_party_disclosure",
        "qualification_certificate",
        "management_certification",
        "enterprise_credit",
        "years_of_experience",
        "financial_report",
        "requirement_response_table",
    }

    section_requirements = requirements_spec.get("section_requirements", [])

    if not section_requirements:
        print("  [警告] requirements_spec.json 中没有 section_requirements 字段")
        print("         无法验证章节完整性，建议在步骤2补充此字段")
        return

    # 找出所有标注了 doc_type 的 section（排除自动处理的和 type=skip 的）
    required_sections = [
        s for s in section_requirements
        if s.get("doc_type") and s["doc_type"] not in AUTO_HANDLED_DOC_TYPES
        and s.get("type") != "skip"
    ]

    if not required_sections:
        print("  [OK] 无需要 builder 的章节")
        return

    missing = []
    for section in required_sections:
        doc_type = section["doc_type"]
        section_id = section["section_id"]

        # 检查顶层字段（builder 从 instruction 顶层读取数据）
        if doc_type in instruction and instruction[doc_type]:
            continue

        # 检查 section_overrides 中是否有配置
        section_overrides = instruction.get("section_overrides", [])
        found = any(
            override.get("section_id") == section_id
            for override in section_overrides
        )

        if not found:
            missing.append(section)

    if missing:
        print()
        print("=" * 60)
        print("Instruction 完整性校验失败")
        print("=" * 60)
        print(f"发现 {len(missing)} 个需要 builder 的章节未配置：\n")
        for section in missing:
            print(f"  X {section.get('title', '未知标题')}")
            print(f"    section_id: {section['section_id']}")
            print(f"    doc_type: {section['doc_type']}")
            print()
        print("[FAIL] 请在 instruction.json 中为以上章节添加配置。")
        print("提示：service_team / performance_cases 需要在顶层字段配置，")
        print("      其他章节需要在 section_overrides 中配置。")
        print("\n根本原因：requirements_spec.json 的 section_requirements 中标注了这些章节需要 builder，")
        print("         但 instruction.json 中没有对应配置。")
        print("         请回到步骤5，为这些章节准备配置。")
        sys.exit(1)

    print(f"  [OK] 所有 {len(required_sections)} 个需要 builder 的章节都已配置")


def _validate_builder_image_paths(instruction: dict, library_root: Path) -> None:
    """校验 service_team / performance_cases 中的图片路径必须是绝对路径、文件存在且位于素材库目录下。"""
    errors: list[str] = []
    library_root = library_root.resolve()

    def _check(label: str, img: str) -> None:
        if not img:
            return
        p = Path(img)
        if not p.is_absolute():
            errors.append(f"{label} 图片路径非绝对路径: {img}")
            return
        if not p.exists():
            errors.append(f"{label} 图片文件不存在: {img}")
            return
        try:
            resolved = p.resolve()
        except OSError:
            errors.append(f"{label} 图片路径无法解析: {img}")
            return
        if not resolved.is_relative_to(library_root):
            errors.append(
                f"{label} 图片路径不在素材库目录下: {img}\n"
                f"         素材库根目录: {library_root}\n"
                f"         请通过素材库 skill 检索并使用 resolved_path。"
            )

    for person in instruction.get("service_team", {}).get("roster", []):
        name = person.get("name", "?")
        for img in person.get("images", []):
            _check(f"service_team.roster[{name}]", img)

    for cat_key, cases in instruction.get("performance_cases", {}).items():
        if not isinstance(cases, list):
            continue
        for case in cases:
            if not isinstance(case, dict):
                continue
            for img in case.get("images", case.get("resolved_image_paths", [])):
                _check(f"performance_cases.{cat_key}", img)

    if errors:
        print()
        print("=" * 60)
        print("Builder 图片路径校验失败")
        print("=" * 60)
        for e in errors:
            print(f"  X {e}")
        print()
        print("[FAIL] 图片路径不合法，管道中止。请通过素材库 skill 检索图片并使用 resolved_path。")
        sys.exit(1)

    print("  [OK] service_team / performance_cases 图片路径校验通过")


def run_pipeline(args: argparse.Namespace) -> None:
    """执行完整的标书生成管道。"""
    base_dir = Path(args.output_dir)
    base_dir.mkdir(parents=True, exist_ok=True)
    output_dir = _resolve_output_dir(base_dir, args.tender_path, reuse=args.skip_parse)
    print(f"[输出目录] {output_dir}")

    tender_path = args.tender_path
    manifest_path = args.manifest

    # 读取 Claude 的三个判断产物
    req_spec = json.loads(Path(args.requirements_spec).read_text(encoding="utf-8"))
    search_config = json.loads(Path(args.search_config).read_text(encoding="utf-8"))
    content_overrides: list[dict] = []
    if args.content_overrides:
        content_overrides = json.loads(Path(args.content_overrides).read_text(encoding="utf-8"))
    basic_info = json.loads(Path(args.basic_info).read_text(encoding="utf-8"))
    materials = json.loads(Path(args.materials).read_text(encoding="utf-8"))

    # 企业信息：确定性生成（不再依赖 LLM 构造 company_info.json）
    if args.company_info:
        print("[注意] --company-info 已废弃，企业信息改由 MaterialLibraryProfileLoader 确定性生成。")
        print("       传入的 company_info.json 将被忽略。")
    company_info = MaterialLibraryProfileLoader().load()
    # 保险丝：业绩案例仅允许从 materials.json 注入，避免回流素材库全量合同。
    attachments = company_info.get("attachments")
    if not isinstance(attachments, dict):
        attachments = {}
    attachments["performance_contract_pages"] = {}
    company_info["attachments"] = attachments

    # ── Schema 验证门禁 ──
    schema_errors = validate_pipeline_inputs(
        basic_info=basic_info,
        requirements_spec=req_spec,
        search_config=search_config,
        materials=materials,
        content_overrides=content_overrides if content_overrides else None,
    )
    if schema_errors:
        print()
        print("=" * 60)
        print("Schema 验证失败")
        print("=" * 60)
        hard_errors = [e for e in schema_errors if not e.startswith("[警告]")]
        warnings = [e for e in schema_errors if e.startswith("[警告]")]
        for e in hard_errors:
            print(f"  X {e}")
        for w in warnings:
            print(f"  {w}")
        if hard_errors:
            print()
            print("[FAIL] 输入文件结构不符合 schema 要求，管道中止。")
            sys.exit(1)
        print()

    # ── Step 1: 解析招标文件 ──
    parsed_path = output_dir / "tender_parsed.json"
    if args.skip_parse and parsed_path.exists():
        print("步骤 1/8: 跳过解析（复用已有 tender_parsed.json）")
        parsed = json.loads(parsed_path.read_text(encoding="utf-8"))
    else:
        print("步骤 1/8: 解析招标文件...")
        parsed = parse_tender(tender_path)
        parsed_path.write_text(
            json.dumps(parsed, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        write_sidecar_outputs(parsed, parsed_path)
        print(f"  输出: {parsed_path}")
        print(f"  章节数: {len(parsed.get('chapters', []))}")
        print(f"  模板段落数: {len(parsed.get('template_paragraphs', []))}")

    template_structure = _load_template_structure(parsed, output_dir)
    section_ranges_payload = _load_section_ranges(parsed, output_dir)

    parsed_run_id = parsed.get("parse_run_id", "")
    if parsed_run_id:
        print(f"\n  parse_run_id: {parsed_run_id}")
    mismatches: list[str] = []
    for label, data, src_path in [
        ("requirements_spec", req_spec, args.requirements_spec),
        ("search_config", search_config, args.search_config),
    ]:
        declared = data.get("parse_run_id", "")
        if not declared:
            # 没声明 parse_run_id — 旧格式文件，给警告
            mismatches.append(
                f"  [警告] {label} ({src_path}) 缺少 parse_run_id 字段。"
                f"无法确认它与当前 tender_parsed.json 是同一次解析的产物。"
                f"\n         请在文件顶层加入 \"parse_run_id\": \"{parsed_run_id}\""
            )
        elif declared != parsed_run_id:
            mismatches.append(
                f"  [错误] {label} 的 parse_run_id 不匹配！"
                f"\n         tender_parsed:  {parsed_run_id}"
                f"\n         {label}:  {declared}"
                f"\n         这说明 {label} 是基于旧的解析结果构造的，section_id 可能全部错位。"
                f"\n         请基于当前 tender_parsed.json 重新生成 {label}。"
            )
    if mismatches:
        print()
        print("=" * 60)
        print("血缘校验")
        print("=" * 60)
        has_error = any("[错误]" in m for m in mismatches)
        for m in mismatches:
            print(m)
        if has_error:
            print()
            print("[FAIL] 输入文件与 tender_parsed.json 不匹配，管道中止。")
            sys.exit(1)
        print()

    # ── Step 2: 加载 Claude 通过素材库 skill 验证的素材 ──
    print("\n步骤 2/8: 加载素材（Claude 通过素材库 skill 检索+验证）...")
    # materials 已在入口处提前加载并通过 schema 验证
    materials_path = output_dir / "materials.json"
    materials_path.write_text(
        json.dumps(materials, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    att = materials.get("attachments", {})
    total_fields = len(att)
    non_empty = sum(1 for v in att.values() if v)
    print(f"  来源: {args.materials}")
    print(f"  字段: {non_empty}/{total_fields} 有值")
    # 检查 validation_summary
    vs = materials.get("validation_summary", {})
    if vs:
        missing = vs.get("missing", 0)
        if missing:
            print(f"  [注意] Claude 标记了 {missing} 个字段素材缺失:")
            for md in vs.get("missing_details", []):
                print(f"    - {md.get('field', '?')}: {md.get('note', '?')}")

    # ── Step 3: 校验素材完整性 ──
    print("\n步骤 3/8: 校验素材完整性...")
    validation = validate_materials(req_spec, materials)
    validation_path = output_dir / "validation_report.json"
    validation_path.write_text(
        json.dumps(validation, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"  结果: {validation['status']}")
    print(f"  通过: {validation['summary']['passed']}  "
          f"警告: {validation['summary']['warnings']}  "
          f"错误: {validation['summary']['errors']}")
    if validation["errors"]:
        print("\n  错误项:")
        for e in validation["errors"]:
            print(f"    X [{e.get('check')}] {e['message']}")
        print("\n[FAIL] 素材校验未通过，管道中止。")
        sys.exit(1)

    # ── Step 4: 构建 instruction.json ──
    print("\n步骤 4/8: 构建 instruction.json...")
    instruction = build_instruction(company_info, basic_info, materials)
    print(f"  公司名: {instruction['mapped_fields'].get('company_name')}")
    print(f"  项目名: {instruction['mapped_fields'].get('project_name')}")

    # ── Step 5: 自动生成 overrides ──
    print("\n步骤 5/8: 自动生成 section_overrides...")
    # 获取 TemplateBuilder 实际生成的独立 block_id 集合，
    # 用于判断哪些 section 的图片由 builder 处理（只有独立 block 才会被 builder 处理）
    from app.generation.template_builder import TemplateBuilder
    _ts = template_structure or parsed
    _tpl_blocks = TemplateBuilder().build(
        _ts.get("template_outline", []),
        _ts.get("anchor_candidates", []),
        _ts.get("template_paragraphs", []),
        _ts.get("template_tables", []),
        _ts.get("template_blocks", []),
    )
    _tpl_block_ids = {b.block_id if hasattr(b, "block_id") else b.get("block_id", "") for b in _tpl_blocks}
    section_overrides = build_section_overrides(
        search_config, materials, content_overrides, template_structure or parsed, section_ranges_payload,
        requirements_spec=req_spec,
        template_block_ids=_tpl_block_ids,
    )
    instruction["section_overrides"] = section_overrides
    instruction_path = output_dir / "instruction.json"
    instruction_path.write_text(
        json.dumps(instruction, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    evidence_count = sum(1 for o in section_overrides if o.get("mode") == "evidence_attach")
    content_count = sum(1 for o in section_overrides if o.get("mode") in ("content_compose", "docx_merge"))
    print(f"  输出: {instruction_path}")
    print(f"  overrides: {len(section_overrides)} 个 "
          f"(evidence_attach={evidence_count}, content={content_count})")

    # ── Step 5.5: 校验 instruction 完整性 ──
    print("\n步骤 5.5/8: 校验 instruction 完整性...")
    _validate_instruction_completeness(req_spec, instruction)

    # ── Step 5.6: 校验 service_team / performance_cases 图片路径 ──
    _validate_builder_image_paths(instruction, library_root=settings.material_library_root)

    # ── Step 6: 生成 fill_actions ──
    print("\n步骤 6/8: 生成 fill_actions...")
    fill_result = generate_fill_actions(
        str(instruction_path), str(parsed_path), tender_path,
    )
    fill_actions_path = output_dir / "fill_actions.json"
    fill_actions_path.write_text(
        json.dumps(fill_result, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    actions = fill_result.get("fill_actions", [])
    ready = sum(1 for a in actions if a.get("status") == "ready")
    print(f"  输出: {fill_actions_path}")
    print(f"  总 action 数: {len(actions)}  ready: {ready}")

    # 检查占位符
    PLACEHOLDER_KW = ("待人工确认", "待补充", "待确认")
    placeholder_count = sum(
        1 for a in actions
        if any(kw in str(a.get("value", "")) for kw in PLACEHOLDER_KW)
    )
    if placeholder_count:
        print(f"  [警告] {placeholder_count} 个 action 含占位符")

    # ── Step 6.5: fill_actions 预演检查 ──
    print("\n步骤 6.5: fill_actions 预演检查...")
    from app.quality.rehearsal import FillActionRehearsal
    section_ranges_path = output_dir / "section_ranges.json"
    sr_data = json.loads(section_ranges_path.read_text(encoding="utf-8")) if section_ranges_path.exists() else None
    rehearsal_engine = FillActionRehearsal(parsed, sr_data)
    rehearsal_report = rehearsal_engine.rehearse(actions)
    print(f"  检查 {rehearsal_report.rehearsed}/{rehearsal_report.total_actions} actions")
    if rehearsal_report.has_errors:
        rehearsal_out = output_dir / "rehearsal_report.json"
        rehearsal_out.write_text(
            json.dumps(rehearsal_report.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n{rehearsal_report.summary()}")
        print(f"\n  报告已保存: {rehearsal_out}")
        print("  [ERROR] 预演检查发现严重问题，中止渲染。请修复后重跑。")
        sys.exit(1)
    elif rehearsal_report.warning_count > 0:
        print(f"  [WARN] {rehearsal_report.warning_count} 个警告（不阻塞渲染）")
    else:
        print("  预演通过。")

    # ── Step 7: 渲染标书 ──
    print("\n步骤 7/8: 渲染标书...")
    docx_output = output_dir / "generated_bid.docx"

    from app.generation.format_enforcer import has_substantive_format_requirements
    format_override = {"skip": True}
    print("  [格式] 保留招标文件模板原始格式（不做格式覆盖）")

    # 识别封面/目录 block，从正文（投标函）开始渲染
    skip_blocks = set()
    template_structure_path = output_dir / "template_structure.json"
    if template_structure_path.exists():
        ts_data = json.loads(template_structure_path.read_text(encoding="utf-8"))
        blocks = ts_data.get("template_blocks", [])
        # 找实际投标函模板（多段落），而非目录条目（单段落）
        first_content_idx = None
        for i, blk in enumerate(blocks):
            if blk.get("doc_section") == "letter_of_bid" and len(blk.get("paragraph_indexes", [])) > 1:
                first_content_idx = i
                break
        if first_content_idx is not None:
            for blk in blocks[:first_content_idx]:
                skip_blocks.add(blk["block_id"])
            print(f"  [跳过] 封面/目录共 {len(skip_blocks)} 个 block（从投标函开始渲染）")

    result_path = render_docx(
        str(fill_actions_path), tender_path, str(parsed_path), str(docx_output),
        format_override=format_override,
        skip_blocks=skip_blocks if skip_blocks else None,
    )
    size_kb = Path(result_path).stat().st_size / 1024
    print(f"  输出: {result_path} ({size_kb:.1f} KB)")

    # ── Step 8: 自动审核（硬性 gate） ──
    if args.skip_review:
        print("\n步骤 8/8: 跳过自动审核")
    else:
        print("\n步骤 8/8: 自动审核...")
        req_spec_path = output_dir / "requirements_spec.json"
        # 保存一份 requirements_spec 到 output_dir（如果不在那里）
        if not req_spec_path.exists():
            req_spec_path.write_text(
                json.dumps(req_spec, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        review_checklist = run_review(
            str(req_spec_path),
            str(fill_actions_path),
            str(instruction_path),
            str(materials_path),
        )
        review_path = output_dir / "review_checklist.json"
        review_path.write_text(
            json.dumps(review_checklist, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        status = review_checklist.get("overall_status", "unknown")
        summary = review_checklist.get("summary", {})
        critical = summary.get("critical_issues", 0)
        print(f"  输出: {review_path}")
        print(f"  状态: [{status.upper()}]")
        print(f"  总问题数: {summary.get('total_issues', 0)}  "
              f"关键: {critical}")

        # 硬性 gate：critical_issues > 0 时阻断管道
        if critical > 0:
            print()
            print("!" * 60)
            print(f"❌ 自动审核发现 {critical} 个关键问题，管道中止。")
            print("请检查 review_checklist.json 中的问题项，修正后重跑管道。")
            print("如需强制跳过审核，使用 --skip-review 参数（不推荐）。")
            print("!" * 60)
            sys.exit(1)

    # ── 完成 ──
    print()
    print("=" * 60)
    print("管道执行完成")
    print("=" * 60)
    print(f"  输出目录: {output_dir}")
    print(f"  标书文件: {docx_output}")
    print()
    print("产出文件:")
    for f in sorted(output_dir.glob("*")):
        if f.is_file():
            sz = f.stat().st_size / 1024
            print(f"  {f.name:30s}  {sz:8.1f} KB")


# ---------------------------------------------------------------------------
# 执行计划支持（阶段 B）
# ---------------------------------------------------------------------------

def _topological_batches(bid_items: list[dict]) -> list[list[dict]]:
    """对标项文件进行拓扑排序，返回可并行执行的批次列表。"""
    # 构建依赖图
    in_degree = {item["item_id"]: 0 for item in bid_items}
    dependents = {item["item_id"]: [] for item in bid_items}

    for item in bid_items:
        item_id = item["item_id"]
        for dep_id in item.get("depends_on", []):
            if dep_id in dependents:
                dependents[dep_id].append(item_id)
                in_degree[item_id] = in_degree.get(item_id, 0) + 1

    # Kahn's algorithm
    batches = []
    queue = [item_id for item_id, degree in in_degree.items() if degree == 0]
    item_map = {item["item_id"]: item for item in bid_items}

    while queue:
        batches.append([item_map[item_id] for item_id in queue])
        next_queue = []
        for item_id in queue:
            for dep_id in dependents.get(item_id, []):
                in_degree[dep_id] -= 1
                if in_degree[dep_id] == 0:
                    next_queue.append(dep_id)
        queue = next_queue

    return batches


def _check_backward_compatibility(output_dir: Path, tender_path: str) -> bool:
    """检查向后兼容性：execution_plan.json 不存在时走旧流程。"""
    execution_plan_path = output_dir / "execution_plan.json"
    if execution_plan_path.exists():
        return True
    # 旧流程：检查 requirements_spec.json 是否存在
    requirements_spec_path = output_dir / "requirements_spec.json"
    return requirements_spec_path.exists()


def run_pipeline_with_plan(args) -> None:
    """使用 execution_plan.json 的新流程。"""
    from tender_parser import parse_tender, write_sidecar_outputs

    # 读取 execution_plan.json
    execution_plan_path = Path(args.execution_plan)
    if not execution_plan_path.exists():
        print(f"[错误] execution_plan.json 不存在: {execution_plan_path}", file=sys.stderr)
        sys.exit(1)

    with open(execution_plan_path, "r", encoding="utf-8") as f:
        execution_plan = json.load(f)

    plan = execution_plan.get("execution_plan", {})
    bid_items = plan.get("bid_items", [])
    capability_gaps = plan.get("capability_gaps", [])

    print("=" * 60)
    print("标书生成管道 — 新流程（execution_plan 模式）")
    print("=" * 60)
    print(f"  招标文件: {args.tender_path}")
    print(f"  标项文件数: {len(bid_items)}")
    print(f"  能力缺口: {len(capability_gaps)}")

    # 解析招标文件（如果需要）
    tender_path = Path(args.tender_path)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    parsed_path = output_dir / "tender_parsed.json"
    if args.skip_parse and parsed_path.exists():
        print(f"\n[跳过解析] 复用已有: {parsed_path}")
    else:
        print("\n[步骤 0/1] 解析招标文件...")
        parsed = parse_tender(str(tender_path))
        write_sidecar_outputs(parsed, str(output_dir))
        parsed_path.write_text(
            json.dumps(parsed, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"  输出: {parsed_path}")

    # 拓扑排序
    batches = _topological_batches(bid_items)
    print(f"\n[执行计划] {len(batches)} 个批次，按依赖关系串行执行")

    # 为每个标项文件执行管道
    results = []
    for batch_idx, batch in enumerate(batches):
        print(f"\n{'=' * 60}")
        print(f"批次 {batch_idx + 1}/{len(batches)}: {len(batch)} 个标项文件")
        print(f"{'=' * 60}")

        for item in batch:
            item_id = item.get("item_id", "")
            title = item.get("title", "")
            print(f"\n--- 标项文件: {title} ({item_id}) ---")

            # 创建标项文件输出目录
            item_output_dir = output_dir / item_id
            item_output_dir.mkdir(parents=True, exist_ok=True)

            # 执行该标项的管道（简化版：跳过素材匹配，直接使用已有文件）
            try:
                # 检查必需文件是否存在
                required_files = [
                    "requirements_spec.json",
                    "materials.json",
                    "basic_info.json",
                ]
                missing_files = [
                    f for f in required_files
                    if not (item_output_dir / f).exists()
                ]

                if missing_files:
                    print(f"  [警告] 缺少文件: {missing_files}")
                    print(f"  [提示] 请先为该标项文件准备判断文件")
                    results.append({
                        "item_id": item_id,
                        "title": title,
                        "status": "skipped",
                        "reason": f"缺少文件: {missing_files}",
                    })
                    continue

                # 执行管道
                item_args = argparse.Namespace(
                    tender_path=str(tender_path),
                    requirements_spec=str(item_output_dir / "requirements_spec.json"),
                    search_config=str(item_output_dir / "search_config.json"),
                    materials=str(item_output_dir / "materials.json"),
                    content_overrides=str(item_output_dir / "content_overrides.json") if (item_output_dir / "content_overrides.json").exists() else None,
                    basic_info=str(item_output_dir / "basic_info.json"),
                    manifest=args.manifest,
                    output_dir=str(item_output_dir),
                    skip_parse=True,  # 已在外部解析
                    skip_review=args.skip_review,
                )
                run_pipeline(item_args)
                results.append({
                    "item_id": item_id,
                    "title": title,
                    "status": "completed",
                })
            except Exception as e:
                print(f"  [错误] 执行失败: {e}")
                results.append({
                    "item_id": item_id,
                    "title": title,
                    "status": "failed",
                    "error": str(e),
                })

    # 输出汇总
    print("\n" + "=" * 60)
    print("执行计划完成")
    print("=" * 60)
    completed = sum(1 for r in results if r["status"] == "completed")
    skipped = sum(1 for r in results if r["status"] == "skipped")
    failed = sum(1 for r in results if r["status"] == "failed")
    print(f"  完成: {completed}")
    print(f"  跳过: {skipped}")
    print(f"  失败: {failed}")

    if capability_gaps:
        print(f"\n[能力缺口] {len(capability_gaps)} 个章节需要新 Builder:")
        for gap in capability_gaps:
            print(f"  - {gap.get('inferred_name', '未知')}: {gap.get('description', '')}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="标书生成管道脚本 — 一键从 Claude 判断产物到最终标书",
    )
    parser.add_argument("--tender-path", required=True, help="招标文件 .docx 路径")
    parser.add_argument("--requirements-spec", help="requirements_spec.json 路径（旧流程）")
    parser.add_argument("--search-config", help="search_config.json 路径（旧流程）")
    parser.add_argument("--materials", help="materials.json 路径（旧流程）")
    parser.add_argument("--content-overrides", default=None, help="content_overrides.json 路径（可选）")
    parser.add_argument("--company-info", default=None, help="[已废弃] 企业信息改由 MaterialLibraryProfileLoader 确定性生成")
    parser.add_argument("--basic-info", help="basic_info.json 路径（旧流程）")
    parser.add_argument("--manifest", required=True, help="素材库 manifest.json 路径")
    parser.add_argument("--output-dir", default="output", help="输出目录（默认 output/）")
    parser.add_argument("--skip-parse", action="store_true", help="跳过招标文件解析，复用已有 tender_parsed.json")
    parser.add_argument("--skip-review", action="store_true", help="跳过自动审核步骤")
    # 新流程参数
    parser.add_argument("--execution-plan", help="execution_plan.json 路径（新流程）")
    parser.add_argument("--use-new-flow", action="store_true", help="使用新流程（execution_plan 模式）")
    args = parser.parse_args()

    # 检查使用哪种流程
    if args.use_new_flow or args.execution_plan:
        # 新流程：使用 execution_plan.json
        if not args.execution_plan:
            # 自动查找 execution_plan.json
            output_dir = Path(args.output_dir)
            execution_plan_path = output_dir / "execution_plan.json"
            if execution_plan_path.exists():
                args.execution_plan = str(execution_plan_path)
            else:
                print("[错误] 未找到 execution_plan.json，请使用 --execution-plan 指定路径",
                      file=sys.stderr)
                sys.exit(1)
        run_pipeline_with_plan(args)
    else:
        # 旧流程：检查必需参数
        if not args.requirements_spec or not args.search_config or not args.materials or not args.basic_info:
            print("[错误] 旧流程需要 --requirements-spec, --search-config, --materials, --basic-info 参数",
                  file=sys.stderr)
            sys.exit(1)
        run_pipeline(args)


if __name__ == "__main__":
    main()
