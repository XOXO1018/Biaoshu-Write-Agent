"""逐章节独立 API 调用撰写文字内容。

将步骤7（内容撰写）拆分为逐章节独立调用：
  - 筛选 type=="content_compose" 的章节
  - 每章节 1 次 API 调用生成段落内容
  - doc_type=="service_plan"/local_service/confidentiality_measures/consulting_service → 写入 materials.json 对应字段
  - 其他 → 追加到 content_overrides.json

用法：
  python compose_content_by_section.py \
    --requirements-spec output/requirements_spec.json \
    --tender-parsed output/tender_parsed.json \
    [--material-lib-path <素材库根目录>] \
    --output-overrides output/content_overrides.json \
    --output-materials output/materials.json \
    [--model deepseek-chat] \
    [--base-url https://api.deepseek.com] \
    [--concurrency 3]
"""
import _path_setup  # noqa: F401 — 必须第一行

import argparse
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from openai import OpenAI

# ── 常量 ──

DEFAULT_MODEL = "deepseek-chat"
DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_CONCURRENCY = 3

# ── 工具函数（与 fill_requirements_by_section.py 相同） ──


def _make_client(base_url: str) -> OpenAI:
    api_key = os.environ.get("DEEPSEEK_API_KEY") or _read_env("DEEPSEEK_API_KEY")
    if not api_key:
        print("[错误] 未设置环境变量 DEEPSEEK_API_KEY", file=sys.stderr)
        sys.exit(1)
    return OpenAI(api_key=api_key, base_url=base_url)


def _read_env(key: str) -> str:
    """从 .env 文件读取指定 key（兜底）。"""
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if env_path.exists():
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith(key) and "=" in line:
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _call_llm(client: OpenAI, model: str, system_prompt: str, user_prompt: str,
              retries: int = 3) -> str:
    for attempt in range(retries):
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.3,
            )
            return resp.choices[0].message.content
        except Exception as e:
            if attempt == retries - 1:
                raise
            wait = 2 ** attempt
            print(f"  [重试] 第 {attempt + 1} 次失败: {e}，{wait}s 后重试...",
                  file=sys.stderr)
            time.sleep(wait)


def _parse_json_response(text: str) -> dict | list:
    text = text.strip()
    text = re.sub(r'^```(?:json)?\s*', '', text, flags=re.MULTILINE)
    text = re.sub(r'\s*```\s*$', '', text, flags=re.MULTILINE)
    return json.loads(text)


def _get_block_text(tender_parsed: dict, block_id: str) -> str:
    blocks = tender_parsed.get("template_blocks", [])
    paragraphs = tender_parsed.get("template_paragraphs", [])

    target_block = None
    for b in blocks:
        if b.get("block_id") == block_id:
            target_block = b
            break
    if not target_block:
        return ""

    para_indexes = target_block.get("paragraph_indexes", [])
    if not para_indexes:
        return ""

    para_map = {p.get("paragraph_index"): p.get("text", "") for p in paragraphs}
    lines = []
    for idx in para_indexes:
        text = para_map.get(idx, "")
        if text.strip():
            lines.append(text.strip())
    return "\n".join(lines)


def _load_company_info(material_lib_path: Path) -> str:
    index_path = material_lib_path / "00_公司核心信息" / "00_总索引_给标书智能体.md"
    core_dir = material_lib_path / "00_公司核心信息"
    preferred_files = [
        index_path,
        core_dir / "company_basic.md",
        core_dir / "company_branches.md",
        core_dir / "company_profile.md",
        core_dir / "company_personnel.md",
        core_dir / "company_qualifications.md",
    ]
    chunks = []
    for path in preferred_files:
        if path.exists():
            chunks.append(f"\n\n# {path.name}\n{path.read_text(encoding='utf-8')}")
    if chunks:
        return "\n".join(chunks)
    if core_dir.exists():
        for f in sorted(core_dir.iterdir()):
            if f.suffix == ".md" and f.stat().st_size > 100:
                return f.read_text(encoding="utf-8")
    return ""


def _resolve_material_lib(args_path: str | None) -> Path:
    if args_path:
        return Path(args_path)
    try:
        from app.config.project_settings import settings
        return settings.material_library_root
    except ImportError:
        return Path("素材库")


# ── 内容撰写 prompt ──

COMPOSE_SYSTEM = """你是一个专业的投标文件撰写专家。你的任务是为投标文件的一个章节撰写正文内容。

你会收到：
1. 该章节的需求信息（标题、要求、评分关联、证明材料）
2. 关联的评分规则（如有）
3. 该章节在招标文件模板中的原文
4. 公司核心信息摘要

撰写要求：
- 必须逐条回应 requirements 中的每一项要求
- 如果有 scoring_link 关联的评分项，内容必须覆盖评分规则中的每个得分维度
- 使用具体的措施、方案、数据，禁止空话套话（如"我们会做好"、"确保质量"）
- 引用公司信息时必须准确；公司资料没有明确给出的字段不得编造，可写为"以随附证明文件为准"或不写该字段
- 严禁编造公司资料中未明确给出的成立日期、负责人、联系电话、邮箱、证书编号、合同编号、登记号、项目名称、客户名称；资料标注为"待补充"的字段不得转写为具体内容。
- 对本地服务机构章节，分公司信息只能使用公司核心信息中已明确给出的字段；缺失的负责人、联系方式等字段应写"以营业执照及随附证明文件为准"或不写。
- 禁止使用占位符（XXX、待补充、【待人工确认】、___）
- 段落结构清晰，使用"一、二、三"或"（一）（二）（三）"编号
- 如果章节标记为暗标章节：不得出现任何可识别投标人身份的信息，包括公司名称、品牌名、人员姓名、联系电话、邮箱、网址、地址、证书编号、软件名称/著作权编号、客户名称、具体业绩项目名称、LOGO、专有系统名称；只能使用匿名化表述，如"投标人"、"项目团队"、"评估作业平台"、"同类项目经验"。

输出格式：
输出一个 JSON 对象，包含一个字段：
- paragraphs（list[string]）：段落列表，每项对应 docx 中的一个段落
  - 空字符串 "" 表示空行（段落间距）
  - 每个段落应是完整的一段文字

输出纯 JSON，用 ```json 包裹。"""


def _is_blind_section(section: dict) -> bool:
    doc_type = section.get("doc_type")
    title = section.get("title", "")
    requirements_text = "\n".join(str(r) for r in section.get("requirements", []))
    return (
        doc_type in {"service_plan", "confidentiality_measures", "consulting_service"}
        or "暗标" in title
        or "暗标" in requirements_text
    )


def _compose_single(client: OpenAI, model: str, section: dict,
                     block_text: str, scoring_items: list,
                     company_info: str) -> tuple[str, dict]:
    section_id = section["section_id"]
    title = section.get("title", "")

    section_info = {
        "section_id": section_id,
        "title": title,
        "type": section.get("type"),
        "doc_type": section.get("doc_type"),
        "requirements": section.get("requirements", []),
        "scoring_link": section.get("scoring_link", []),
        "evidence_list": section.get("evidence_list", []),
    }

    scoring_text = ""
    if scoring_items:
        scoring_text = f"\n关联评分项：\n{json.dumps(scoring_items, ensure_ascii=False, indent=2)}"

    is_blind = _is_blind_section(section)
    company_excerpt = "(暗标章节：不提供公司资料，必须匿名化撰写)" if is_blind else (company_info[:9000] if company_info else "(无公司信息)")
    blind_rule = (
        "\n暗标约束：本章节必须匿名化，不得出现投标人名称、品牌名、人员姓名、联系方式、地址、网址、证书编号、软件名称、客户名称、具体业绩名称等身份识别信息。"
        if is_blind else ""
    )

    user_prompt = f"""章节信息：
{json.dumps(section_info, ensure_ascii=False, indent=2)}
{scoring_text}
{blind_rule}

该章节在招标文件模板中的原文：
{block_text if block_text else "(该章节无模板原文)"}

公司核心信息（只可用于明标章节；暗标章节不得引用）：
{company_excerpt}

请为该章节撰写投标文件正文内容。"""

    raw = _call_llm(client, model, COMPOSE_SYSTEM, user_prompt)
    result = _parse_json_response(raw)
    return section_id, result


# ── 主流程 ──

def main():
    parser = argparse.ArgumentParser(
        description="逐章节独立 API 调用撰写文字内容"
    )
    parser.add_argument("--requirements-spec", required=True,
                        help="requirements_spec.json 路径")
    parser.add_argument("--tender-parsed", required=True,
                        help="tender_parsed.json 路径")
    parser.add_argument("--material-lib-path", default=None,
                        help="素材库根目录（不传则自动推导）")
    parser.add_argument("--output-overrides", default=None,
                        help="输出 content_overrides.json 路径（默认与 tender-parsed 同目录）")
    parser.add_argument("--output-materials", default=None,
                        help="输出 materials.json 路径（默认与 tender-parsed 同目录）")
    parser.add_argument("--model", default=DEFAULT_MODEL,
                        help=f"模型名称（默认 {DEFAULT_MODEL}）")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL,
                        help="API base URL")
    parser.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY,
                        help=f"并发数（默认 {DEFAULT_CONCURRENCY}）")
    args = parser.parse_args()

    spec_path = Path(args.requirements_spec)
    tender_path = Path(args.tender_parsed)
    project_dir = tender_path.parent
    overrides_path = Path(args.output_overrides) if args.output_overrides else project_dir / "content_overrides.json"
    materials_path = Path(args.output_materials) if args.output_materials else project_dir / "materials.json"

    if not spec_path.exists():
        print(f"[错误] 文件不存在: {spec_path}", file=sys.stderr)
        sys.exit(1)
    if not tender_path.exists():
        print(f"[错误] 文件不存在: {tender_path}", file=sys.stderr)
        sys.exit(1)

    with open(spec_path, "r", encoding="utf-8") as f:
        spec = json.load(f)
    with open(tender_path, "r", encoding="utf-8") as f:
        tender_parsed = json.load(f)

    material_lib = _resolve_material_lib(args.material_lib_path)
    company_info = _load_company_info(material_lib)
    if company_info:
        print(f"已加载公司核心信息: {len(company_info)} 字符")
    else:
        print("[警告] 未找到公司核心信息文件", file=sys.stderr)

    # 加载已有文件用于增量合并
    existing_overrides: list[dict] = []
    if overrides_path.exists():
        data = json.loads(overrides_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            existing_overrides = data

    existing_materials: dict = {}
    if materials_path.exists():
        existing_materials = json.loads(materials_path.read_text(encoding="utf-8"))

    # 筛选 content_compose 章节
    sections = spec.get("section_requirements", [])
    compose_sections = [
        s for s in sections if s.get("type") == "content_compose"
    ]

    if not compose_sections:
        print("没有 type=content_compose 的章节，无需撰写")
        sys.exit(0)

    # 构建 scoring_matrix 索引
    scoring_map: dict[str, dict] = {}
    for item in spec.get("scoring_matrix", []):
        if isinstance(item, dict) and item.get("id"):
            scoring_map[item["id"]] = item

    client = _make_client(args.base_url)

    print("=" * 60)
    print("compose_content_by_section — 逐章节内容撰写")
    print(f"模型: {args.model} | 并发: {args.concurrency}")
    print(f"待撰写章节: {len(compose_sections)} 个")
    print("=" * 60)

    t0 = time.time()

    results: dict[str, dict] = {}
    errors: list[str] = []

    def _process(sec):
        block_text = _get_block_text(tender_parsed, sec["section_id"])
        scoring_links = sec.get("scoring_link", [])
        scoring_items = [scoring_map[sid] for sid in scoring_links if sid in scoring_map]
        return _compose_single(client, args.model, sec, block_text,
                               scoring_items, company_info)

    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = {pool.submit(_process, sec): sec for sec in compose_sections}
        for i, future in enumerate(as_completed(futures), 1):
            sec = futures[future]
            sid = sec["section_id"]
            try:
                section_id, data = future.result()
                results[section_id] = data
                para_count = len(data.get("paragraphs", []))
                print(f"  [{i}/{len(compose_sections)}] {sid} "
                      f"({sec.get('title', '')[:20]}) ✓ {para_count} 段落")
            except Exception as e:
                errors.append(f"{sid}: {e}")
                print(f"  [{i}/{len(compose_sections)}] {sid} ✗ {e}",
                      file=sys.stderr)

    if errors:
        print(f"\n[警告] {len(errors)} 个章节撰写失败:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)

    # 路由输出。内容类 builder 从 materials.json 顶层字段读取数据；
    # 其他 content_compose 章节仍走 content_overrides。
    materials_doc_types = {
        "service_plan",
        "local_service",
        "confidentiality_measures",
        "consulting_service",
    }
    section_doc_types = {
        s.get("section_id"): s.get("doc_type")
        for s in compose_sections
    }
    material_sections_by_type: dict[str, dict[str, dict]] = {
        doc_type: {} for doc_type in materials_doc_types
    }
    for sid, data in results.items():
        doc_type = section_doc_types.get(sid)
        if doc_type in materials_doc_types:
            material_sections_by_type[doc_type][sid] = data

    material_section_ids = {
        sid
        for sections_by_sid in material_sections_by_type.values()
        for sid in sections_by_sid
    }
    override_sections = {
        sid: data for sid, data in results.items()
        if sid not in material_section_ids
    }

    # 写入 content_overrides.json
    override_index = {item["section_id"]: i for i, item in enumerate(existing_overrides)
                      if isinstance(item, dict) and "section_id" in item}

    for sid, data in override_sections.items():
        entry = {
            "section_id": sid,
            "mode": "content_compose",
            "paragraphs": data.get("paragraphs", []),
            "review_flag": "llm_generated",
        }
        if sid in override_index:
            existing_overrides[override_index[sid]] = entry
        else:
            existing_overrides.append(entry)

    generated_section_ids = set(results.keys())
    existing_overrides = [
        item for item in existing_overrides
        if not (
            isinstance(item, dict)
            and item.get("section_id") in generated_section_ids
            and item.get("section_id") not in override_sections
        )
    ]

    overrides_path.parent.mkdir(parents=True, exist_ok=True)
    with open(overrides_path, "w", encoding="utf-8") as f:
        json.dump(existing_overrides, f, ensure_ascii=False, indent=2)
    print(f"\ncontent_overrides.json: {len(override_sections)} 个章节写入 → {overrides_path}")

    # 写入 materials.json 的内容类 builder 字段
    written_material_sections = 0
    for doc_type, sections_by_sid in material_sections_by_type.items():
        if not sections_by_sid:
            continue
        written_material_sections += len(sections_by_sid)
        if len(sections_by_sid) == 1:
            _, only_data = next(iter(sections_by_sid.items()))
            existing_materials[doc_type] = {
                "paragraphs": only_data.get("paragraphs", [])
            }
        else:
            existing_materials[doc_type] = {
                "sections": {
                    sid: {"paragraphs": data.get("paragraphs", [])}
                    for sid, data in sections_by_sid.items()
                }
            }

    if written_material_sections:
        if "parse_run_id" not in existing_materials:
            existing_materials["parse_run_id"] = spec.get("parse_run_id", "")

        materials_path.parent.mkdir(parents=True, exist_ok=True)
        with open(materials_path, "w", encoding="utf-8") as f:
            json.dump(existing_materials, f, ensure_ascii=False, indent=2)
        detail = ", ".join(
            f"{doc_type}={len(sections_by_sid)}"
            for doc_type, sections_by_sid in sorted(material_sections_by_type.items())
            if sections_by_sid
        )
        print(f"materials.json: {written_material_sections} 个内容 builder 章节写入 ({detail}) → {materials_path}")

    elapsed = time.time() - t0
    print(f"\n{'=' * 60}")
    print(f"总耗时: {elapsed:.1f}s")
    print(f"成功: {len(results)}/{len(compose_sections)} 个章节")
    print(f"  → content_overrides: {len(override_sections)} 个")
    print(f"  → materials content builders: {written_material_sections} 个")
    print("=" * 60)

    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
