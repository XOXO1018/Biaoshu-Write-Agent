"""管道运行前的强制检查，防止格式错误的文件进入管道。

文件格式 / 类型 / 必填字段检查由 JSON Schema 完成（见 app/contracts/schemas/）。
本脚本只保留 schema 无法表达的跨文件 / 语义 / 文件系统检查：

- parse_run_id 跨文件一致性
- attachments 中路径必须是绝对路径
- 各 section 是否被 builder / search_config / content_overrides 覆盖
- basic_info.sign_date.display_default 是否提供
- requirements_spec 的语义完整性（调用 validate_requirements_spec 模块）
"""
import os as _os, sys as _sys
_os.environ.setdefault("PYTHONUTF8", "1")
if hasattr(_sys.stdout, "reconfigure"):
    _sys.stdout.reconfigure(encoding="utf-8")
if hasattr(_sys.stderr, "reconfigure"):
    _sys.stderr.reconfigure(encoding="utf-8")

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

# Add bid-skill root to path so app.contracts is importable when run as script
_SCRIPT_DIR = Path(__file__).resolve().parent
_BID_SKILL_ROOT = _SCRIPT_DIR.parent
if str(_BID_SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(_BID_SKILL_ROOT))
# Make this script directory importable for sibling validate_requirements_spec
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from app.contracts.schema_loader import SchemaLoader
from app.contracts.pipeline_schemas import ATTACHMENT_STANDARD_KEYS


@dataclass
class CheckResult:
    exit_code: int = 0
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


FILE_TO_SCHEMA = {
    "requirements_spec.json": "requirements_spec",
    "materials.json": "materials",
    "search_config.json": "search_config",
    "content_overrides.json": "content_overrides",
    "basic_info.json": "basic_info",
    # material_selection.json is optional and validated separately if present
}


def check_file_ready(file_path: Path, min_size_kb: float = 1) -> tuple:
    """检查文件是否存在且有实际内容。"""
    if not file_path.exists():
        return False, f"文件不存在: {file_path}"

    size_kb = file_path.stat().st_size / 1024
    if size_kb < min_size_kb:
        return False, f"文件过小 ({size_kb:.1f}KB)，可能是空文件: {file_path}"

    return True, ""


def _collect_paths(obj) -> list:
    """递归收集所有字符串路径。"""
    paths = []
    if isinstance(obj, str) and ('素材库' in obj or '\\' in obj or '/' in obj):
        paths.append(obj)
    elif isinstance(obj, list):
        for item in obj:
            paths.extend(_collect_paths(item))
    elif isinstance(obj, dict):
        for v in obj.values():
            paths.extend(_collect_paths(v))
    return paths


def _is_absolute_path(p: str) -> bool:
    """识别 POSIX 和 Windows 绝对路径（跨平台兼容）。

    - POSIX: /foo/bar
    - Windows drive: D:\\foo, D:/foo
    - UNC: \\\\server\\share
    """
    if not p:
        return False
    if os.path.isabs(p):
        return True
    # Windows drive letter: e.g. D:\... or D:/...
    if len(p) >= 3 and p[1] == ':' and p[0].isalpha() and p[2] in ('\\', '/'):
        return True
    # UNC path
    if p.startswith('\\\\') or p.startswith('//'):
        return True
    return False


def _schema_validate(output_dir: Path, result: CheckResult) -> None:
    """对所有输入文件运行 JSON Schema 校验。"""
    loader = SchemaLoader()
    for filename, schema_name in FILE_TO_SCHEMA.items():
        path = output_dir / filename
        if not path.exists():
            # required-file check is done elsewhere via check_file_ready
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            result.errors.append(f"{filename}: invalid JSON: {e}")
            result.exit_code = 1
            continue
        errors = loader.validate(data, schema_name)
        for e in errors:
            result.errors.append(f"{filename}: {e}")
        if errors:
            result.exit_code = 1
    # material_selection.json optional
    ms_path = output_dir / "material_selection.json"
    if ms_path.exists():
        try:
            ms = json.loads(ms_path.read_text(encoding="utf-8"))
            for e in loader.validate(ms, "material_selection"):
                result.errors.append(f"material_selection.json: {e}")
                result.exit_code = 1
        except json.JSONDecodeError:
            pass  # ignore if malformed JSON; schema validation already reported above


def run_checks(output_dir: Path) -> CheckResult:
    """执行全部检查，返回结构化结果。"""
    output_dir = Path(output_dir)
    result = CheckResult()

    # ── Schema validation（替代原来手写的类型 / 必填字段检查）──
    _schema_validate(output_dir, result)

    # ── requirements_spec 语义完整性（schema 无法表达的业务规则）──
    req_spec_path = output_dir / "requirements_spec.json"
    tender_parsed_path = output_dir / "tender_parsed.json"
    ok, msg = check_file_ready(req_spec_path, min_size_kb=1)
    if not ok:
        result.errors.append(msg)
        result.exit_code = 1
    else:
        try:
            from validate_requirements_spec import validate as validate_req_spec
            spec_data = json.loads(req_spec_path.read_text(encoding="utf-8"))
            tp_data = None
            if tender_parsed_path.exists():
                tp_data = json.loads(tender_parsed_path.read_text(encoding="utf-8"))
            vr = validate_req_spec(spec_data, tp_data)
            if vr.has_errors:
                result.errors.append(f"requirements_spec.json 校验失败 ({len(vr.errors)} 个错误):")
                for e in vr.errors:
                    result.errors.append(f"  ↳ {e}")
                result.exit_code = 1
            if vr.has_warnings:
                for w in vr.warnings:
                    result.warnings.append(f"requirements_spec: {w}")
        except ImportError:
            # 降级：仅依赖 schema 校验
            pass

    # ── search_config：非标准键名 warning（schema 已校验 list/dict 类型）──
    search_config_path = output_dir / "search_config.json"
    sc = None
    if search_config_path.exists():
        try:
            sc = json.loads(search_config_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            sc = None
        if isinstance(sc, dict):
            mapping = sc.get("section_material_mapping")
            if isinstance(mapping, list):
                if len(mapping) == 0:
                    result.warnings.append(
                        f"{search_config_path}: section_material_mapping 为空"
                    )
                for i, m in enumerate(mapping):
                    if not isinstance(m, dict):
                        continue
                    # 标准键名 warning
                    fields = []
                    if m.get("material_field"):
                        fields.append(m.get("material_field"))
                    fields.extend(m.get("material_fields", []) or [])
                    for f in fields:
                        if f and f not in ATTACHMENT_STANDARD_KEYS:
                            result.warnings.append(
                                f"  mapping[{i}].material_field '{f}' 不是标准键名"
                            )

    # ── materials：非空 + 路径必须是绝对路径（schema 无法表达） ──
    materials_path = output_dir / "materials.json"
    mat = None
    if materials_path.exists():
        ok, msg = check_file_ready(materials_path, min_size_kb=1)
        if not ok:
            result.errors.append(msg)
            result.exit_code = 1
        else:
            try:
                mat = json.loads(materials_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                mat = None
            if isinstance(mat, dict):
                attachments = mat.get("attachments", {})
                if not attachments:
                    result.errors.append(f"{materials_path}: attachments 为空")
                    result.exit_code = 1
                else:
                    # 非标准键名 warning（schema 用 additionalProperties:false 已转为 error，
                    # 但仍保留此项以便在 schema 关闭时仍能提示）
                    if isinstance(attachments, dict):
                        unknown = set(attachments.keys()) - ATTACHMENT_STANDARD_KEYS
                        if unknown:
                            result.warnings.append(
                                f"  attachments 含非标准键名: {sorted(unknown)}"
                            )
                        # 路径必须是绝对路径（POSIX 或 Windows 风格）
                        all_paths = _collect_paths(attachments)
                        relative_paths = [p for p in all_paths[:20] if not _is_absolute_path(p)]
                        if relative_paths:
                            result.errors.append(
                                f"  发现 {len(relative_paths)} 个非绝对路径（抽样前20个），"
                                f"如: {relative_paths[0][:80]}"
                            )
                            result.exit_code = 1

                # service_team / performance_cases 顶层字段图片路径检查
                if mat.get("service_team"):
                    roster = mat["service_team"].get("roster", []) or []
                    for member in roster[:3]:
                        for img in member.get("images", [])[:2]:
                            if not _is_absolute_path(img):
                                result.errors.append(
                                    f"  service_team.roster[{member.get('name')}] "
                                    f"图片非绝对路径: {img[:60]}"
                                )
                                result.exit_code = 1
                                break

    # ── content_overrides：list 和 mode 由 schema 校验，这里不再重复检查 ──
    co_path = output_dir / "content_overrides.json"
    co = None
    if co_path.exists():
        try:
            co_loaded = json.loads(co_path.read_text(encoding="utf-8"))
            if isinstance(co_loaded, list):
                co = co_loaded
        except json.JSONDecodeError:
            pass

    # ── parse_run_id 跨文件一致性 ──
    if tender_parsed_path.exists():
        try:
            tp = json.loads(tender_parsed_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            tp = None
        if isinstance(tp, dict):
            expected_id = tp.get("parse_run_id", "")
            for fname in ["requirements_spec.json", "search_config.json", "materials.json"]:
                fpath = output_dir / fname
                if not fpath.exists():
                    continue
                try:
                    data = json.loads(fpath.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict) and data.get("parse_run_id") != expected_id:
                    result.errors.append(
                        f"  {fname} 的 parse_run_id 与 tender_parsed.json 不匹配"
                    )
                    result.exit_code = 1

    # ── section 覆盖完整性（builder 注册 / mapping / overrides 三者并集）──
    basic_info_path = output_dir / "basic_info.json"
    if req_spec_path.exists() and search_config_path.exists() and materials_path.exists():
        try:
            spec = json.loads(req_spec_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            spec = None
        if isinstance(spec, dict) and isinstance(sc, dict) and isinstance(mat, dict):
            section_reqs = spec.get("section_requirements", [])
            mapping_ids = set()
            for m_item in sc.get("section_material_mapping", []) or []:
                if isinstance(m_item, dict):
                    mapping_ids.add(m_item.get("section_id", ""))

            co_ids = set()
            skip_ids = set()
            if co is not None:
                for item in co:
                    if not isinstance(item, dict):
                        continue
                    sid_of_item = item.get("section_id", "")
                    if item.get("mode") == "skip":
                        # mode=skip 表示用户显式决定跳过该 section（视作已覆盖）
                        skip_ids.add(sid_of_item)
                        continue
                    co_ids.add(sid_of_item)

            uncovered = []
            for sr in section_reqs:
                sid = sr.get("section_id", "")
                title = sr.get("title", "")
                doc_type = sr.get("doc_type", "")
                sec_type = sr.get("type", "")

                if sec_type == "skip":
                    continue
                if sid in skip_ids:
                    # 用户在 content_overrides 中显式 mode=skip
                    continue

                covered = False
                _MATERIALS_TOP_LEVEL_BUILDERS = {
                    "service_team", "performance_cases", "service_plan",
                    "tech_deviation_table", "contract_deviation_table",
                    "local_service", "p2p_response", "requirement_response_table",
                    "confidentiality_measures", "consulting_service",
                    "pricing_table", "review_index", "customer_satisfaction",
                }
                _AUTO_HANDLED_BUILDERS = {
                    "bid_cover", "letter_of_bid", "bid_summary_table",
                    "attachment_placeholder",
                    "bid_bond_refund_account", "commitment_letter",
                    "authorization_letter", "integrity_commitment",
                    "related_party_disclosure", "bidder_introduction",
                    "financial_report", "fallback_anchor_fill",
                    # 其他在 doc_type_registry 中注册、不依赖 materials 顶层字段的 builder
                    "qualification_certificate", "management_certification",
                    "enterprise_credit", "years_of_experience",
                }
                if doc_type in _AUTO_HANDLED_BUILDERS:
                    covered = True
                    if doc_type in ("bid_cover", "letter_of_bid", "bid_summary_table"):
                        if basic_info_path.exists():
                            try:
                                bi = json.loads(basic_info_path.read_text(encoding="utf-8"))
                            except json.JSONDecodeError:
                                bi = {}
                        else:
                            bi = {}
                        if not bi.get("project_name") or not bi.get("bid_no"):
                            result.warnings.append(
                                f"{title} ({sid}) 的 builder 需要 basic_info.project_name 和 bid_no，"
                                f"当前缺失将导致该 section 字段显示'待人工确认'"
                            )
                elif doc_type in _MATERIALS_TOP_LEVEL_BUILDERS:
                    top_data = mat.get(doc_type)
                    if top_data or sid in co_ids:
                        covered = True
                    if isinstance(top_data, dict) and top_data:
                        _has_content = False
                        if top_data.get("rows") or top_data.get("tables") or top_data.get("sections"):
                            _has_content = True
                        if top_data.get("paragraphs") or top_data.get("content") or top_data.get("source_docx"):
                            _has_content = True
                        if top_data.get("roster") or top_data.get("evidence_images"):
                            _has_content = True
                        if not _has_content:
                            result.warnings.append(
                                f"{title} ({sid}): materials.json 中 '{doc_type}' 字段存在但内容为空 dict，"
                                f"builder 将产出 0 个 action，该 section 将保持模板原样"
                            )
                    if doc_type == "service_plan" and isinstance(top_data, dict):
                        paras = top_data.get("paragraphs", [])
                        secs = top_data.get("sections", [])
                        if not paras and not secs:
                            result.warnings.append(
                                f"service_plan 数据存在但 paragraphs 和 sections 均为空，方案内容可能未撰写"
                            )
                elif doc_type:
                    if sid in mapping_ids or sid in co_ids:
                        covered = True
                elif sec_type == "content_compose":
                    if sid in co_ids:
                        covered = True

                if not covered and (doc_type or sec_type == "content_compose"):
                    uncovered.append(
                        f"{title} ({sid}, doc_type={doc_type or 'N/A'}, type={sec_type})"
                    )

            if uncovered:
                result.errors.append(f"以下 {len(uncovered)} 个 section 未配置（遗漏章节）：")
                for item in uncovered:
                    result.errors.append(f"  ↳ {item}")
                result.exit_code = 1

    # ── basic_info.sign_date.display_default 语义检查 ──
    if basic_info_path.exists():
        try:
            basic_info = json.loads(basic_info_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            basic_info = None
        if isinstance(basic_info, dict):
            sign_date = basic_info.get("sign_date", {})
            if isinstance(sign_date, dict):
                if not sign_date or not sign_date.get("display_default"):
                    result.warnings.append(
                        "basic_info.json 缺少 sign_date.display_default，"
                        "标书中日期将显示为'待人工确认'"
                    )

    return result


def main():
    import argparse
    parser = argparse.ArgumentParser(description="检查管道输入文件是否准备就绪")
    parser.add_argument("--output-dir", default="output", help="输出目录")
    args = parser.parse_args()

    print("🔍 检查管道输入文件...")
    result = run_checks(Path(args.output_dir))

    if result.warnings:
        print(f"\n⚠️ 警告（{len(result.warnings)}项）：")
        for w in result.warnings:
            print(f"  {w}")

    if result.errors:
        print(f"\n❌ 检查失败，发现 {len(result.errors)} 个问题：\n")
        for i, err in enumerate(result.errors, 1):
            print(f"  {i}. {err}")
        sys.exit(result.exit_code)

    print("\n✅ 所有检查通过，可以运行管道")


if __name__ == "__main__":
    main()
