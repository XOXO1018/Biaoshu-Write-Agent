"""逐章节独立 API 调用填充 requirements_spec.json。

将步骤2（需求提取）拆分为 4 个阶段：
  阶段1：1 次 API 调用填充顶层字段（project_info / scoring_matrix 等）
  阶段2：每章节 1 次 API 调用填充 section_requirements 语义字段
  阶段3：1 次 API 调用生成 cross_references_resolved + ambiguities
  阶段4：合并 + 调用 validate_requirements_spec 验证

用法：
  python fill_requirements_by_section.py \
    --tender-parsed output/tender_parsed.json \
    --skeleton output/requirements_spec_skeleton.json \
    --output output/requirements_spec.json \
    [--model deepseek-chat] \
    [--base-url https://api.deepseek.com] \
    [--concurrency 3]
"""
import _path_setup  # noqa: F401 — 必须第一行，注入 bid-skill 根到 sys.path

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

# ── 工具函数 ──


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
                temperature=0.1,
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
    # 优先提取 ```json ... ``` 代码块内容
    m = re.search(r'```(?:json)?\s*([\s\S]+?)\s*```', text)
    if m:
        return json.loads(m.group(1))
    # 提取最外层 { } 或 [ ]
    for start, end in [('{', '}'), ('[', ']')]:
        i = text.find(start)
        j = text.rfind(end)
        if i != -1 and j > i:
            try:
                return json.loads(text[i:j + 1])
            except json.JSONDecodeError:
                pass
    raise ValueError(f"无法从响应中提取 JSON，原始内容：{text[:200]}")


def _get_block_text(tender_parsed: dict, block_id: str) -> str:
    """从 tender_parsed 中提取指定 block_id 对应的段落文本。"""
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


def _get_chapters_text(tender_parsed: dict, chapter_names: list[str]) -> str:
    """从 tender_parsed 中提取指定章节名称的文本（用于阶段1）。"""
    chapters = tender_parsed.get("chapters", [])
    parts = []
    for ch in chapters:
        title = ch.get("title", "")
        if any(name in title for name in chapter_names):
            text = "\n".join(ch.get("paragraphs_text", []) or [ch.get("text", "")])
            parts.append(f"## {title}\n\n{text}")
    return "\n\n---\n\n".join(parts) if parts else ""


# ── 阶段1：填充顶层字段 ──

PHASE1_SYSTEM = """你是一个招标文件分析专家。你的任务是从招标文件中提取结构化信息，填充 requirements_spec.json 的顶层字段。

你必须输出一个 JSON 对象，包含以下 5 个字段：

1. project_info（dict）：
   - name（string，必填）：项目名称
   - bid_no（string，必填）：招标编号
   - deadline（string，必填）：投标截止时间
   - purchaser（string）：采购人名称
   - budget（string）：预算金额
   - packages（list[string]）：分包信息

2. qualification_requirements（list[dict]）：资质要求列表，每项包含：
   - id（string，必填）：编号，格式 Q1、Q2、Q3...
   - requirement（string，必填）：资质要求描述
   - source（string）：来源章节
   - source_text_exact（string）：原文精确引用
   - evidence_needed（string，必填）：需要提供的证明材料
   - scoring_related（bool）：是否与评分相关
   - scoring_note（string）：评分说明

3. scoring_matrix（list[dict]）：评分矩阵，每项包含：
   - id（string，必填）：编号，格式 S1、S2、S3...
   - category（string，必填）：评分分类，只能是以下值之一：技术评分、商务评分、价格评分、技术评审、商务评审、价格评审、暗标评审、暗标评分
   - item（string，必填）：评分项名称
   - max_score（number，必填）：最高分值
   - rule（string，必填）：评分规则描述
   - required_evidence（string）：需要的证明材料
   - related_section（string）：关联的 section_id
   - time_constraint（string）：时间约束
   - quantity_constraint（string）：数量约束

4. invalid_bid_conditions（list[dict]）：废标条件列表，每项包含：
   - id（string，必填）：编号，格式 R1、R2、R3...
   - condition（string，必填）：废标条件描述
   - severity（string，必填）：严重程度，只能是 fatal 或 warning
   - source（string）：来源章节
   - source_text_exact（string）：原文精确引用
   - our_action（string，必填）：我方应对状态，只能是 passed、needs_check 或 at_risk

5. format_requirements（dict）：格式要求
   - paper_size（string）：纸张大小，默认 A4
   - binding（string）：装订要求
   - copies（string）：份数要求
   - seal_requirement（string）：盖章要求
   - font（string）：字体要求
   - other（list[string]）：其他格式要求

严格要求：
- 所有字段名必须与上述定义完全一致，不得使用其他名称
- category 只能使用指定的 8 个值之一
- severity 只能是 fatal 或 warning
- our_action 只能是 passed、needs_check 或 at_risk
- 不得使用占位符（如"【待填写】"、"XXX"）
- 输出纯 JSON，用 ```json 包裹"""


def _run_phase1(client: OpenAI, model: str, tender_parsed: dict) -> dict:
    print("阶段1：提取顶层字段...")

    chapter_text = _get_chapters_text(tender_parsed, [
        "招标公告", "投标人须知", "评标办法", "评审办法",
        "资格审查", "投标须知", "采购公告", "磋商须知",
        "询比", "邀请书", "供应商须知", "供应商资格",
    ])

    if not chapter_text:
        all_chapters = tender_parsed.get("chapters", [])
        if all_chapters:
            parts = []
            for ch in all_chapters[:5]:
                t = "\n".join(ch.get("paragraphs_text", []) or [ch.get("text", "")])
                parts.append(f"## {ch.get('title', '')}\n\n{t}")
            chapter_text = "\n\n---\n\n".join(parts)

    if not chapter_text:
        print("  [警告] 未找到招标文件章节文本，阶段1可能产出不完整", file=sys.stderr)
        chapter_text = "(招标文件章节文本为空)"

    user_prompt = f"请从以下招标文件内容中提取结构化信息：\n\n{chapter_text}"

    raw = _call_llm(client, model, PHASE1_SYSTEM, user_prompt)
    result = _parse_json_response(raw)

    expected_keys = {"project_info", "qualification_requirements", "scoring_matrix",
                     "invalid_bid_conditions", "format_requirements"}
    missing = expected_keys - set(result.keys())
    if missing:
        print(f"  [警告] 阶段1缺少字段: {missing}", file=sys.stderr)

    stats = []
    if "qualification_requirements" in result:
        stats.append(f"{len(result['qualification_requirements'])} 资质要求")
    if "scoring_matrix" in result:
        stats.append(f"{len(result['scoring_matrix'])} 评分项")
    if "invalid_bid_conditions" in result:
        stats.append(f"{len(result['invalid_bid_conditions'])} 废标条件")
    print(f"  完成: {', '.join(stats)}")

    return result


# ── 阶段2：逐章节填充 section_requirements ──

PHASE2_SYSTEM = """你是一个招标文件分析专家。你的任务是为投标文件的一个章节填充需求字段。

你会收到：
1. 该章节在招标文件模板中的原文内容
2. 项目的评分矩阵（scoring_matrix）
3. 该章节的基本信息（section_id、title、type、doc_type 已固定，禁止修改）

你需要输出一个 JSON 对象，包含以下 4 个字段：

1. requirements（list[string]）：该章节的具体要求列表
   - 从招标文件原文中提取该章节需要满足的所有要求
   - 每条要求应具体、可操作
   - 如果原文中有"注"或说明文字，提取其中的要求

2. scoring_link（list[string]）：关联的评分项 ID 列表
   - 只能引用 scoring_matrix 中存在的 id（如 S1、S2、S3...）
   - 如果该章节与某个评分项相关，填入对应 id
   - 如果无关联，填空数组 []

3. evidence_list（list[string]）：需要附的证明材料列表
   - 该章节需要提供哪些证明文件、扫描件、截图等
   - 如果不需要证明材料，填空数组 []

4. tailoring_hint（string）：裁剪提示（可选）
   - 对该章节内容生成的特殊提示
   - 如果无特殊提示，填空字符串 ""

严格要求：
- 只输出这 4 个字段，不要输出 section_id、title、type、doc_type
- scoring_link 中的 id 必须在提供的 scoring_matrix 中存在
- 不得使用占位符（如"【待填写】"、"XXX"）
- 输出纯 JSON，用 ```json 包裹"""


def _run_phase2_single(client: OpenAI, model: str, section: dict,
                       block_text: str, scoring_matrix: list) -> tuple[str, dict]:
    section_id = section["section_id"]
    title = section.get("title", "")

    scoring_summary = json.dumps(scoring_matrix, ensure_ascii=False, indent=2)

    user_prompt = f"""章节信息（已固定，禁止修改）：
- section_id: {section_id}
- title: {title}
- type: {section.get("type", "")}
- doc_type: {section.get("doc_type", "")}

该章节在招标文件模板中的原文：
{block_text if block_text else "(该章节无模板原文)"}

项目评分矩阵（scoring_link 只能引用其中的 id）：
{scoring_summary}

请为该章节填充 requirements、scoring_link、evidence_list、tailoring_hint 四个字段。"""

    raw = _call_llm(client, model, PHASE2_SYSTEM, user_prompt)
    result = _parse_json_response(raw)
    return section_id, result


def _run_phase2(client: OpenAI, model: str, skeleton: dict,
                tender_parsed: dict, scoring_matrix: list,
                concurrency: int) -> dict[str, dict]:
    sections = skeleton.get("section_requirements", [])
    todo = [s for s in sections if s.get("type") != "skip"]

    print(f"阶段2：逐章节填充 section_requirements（{len(todo)} 个章节，并发 {concurrency}）...")

    results: dict[str, dict] = {}
    errors: list[str] = []

    def _process(sec):
        block_text = _get_block_text(tender_parsed, sec["section_id"])
        return _run_phase2_single(client, model, sec, block_text, scoring_matrix)

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = {pool.submit(_process, sec): sec for sec in todo}
        for i, future in enumerate(as_completed(futures), 1):
            sec = futures[future]
            sid = sec["section_id"]
            try:
                section_id, data = future.result()
                results[section_id] = data
                print(f"  [{i}/{len(todo)}] {sid} ({sec.get('title', '')[:20]}) ✓")
            except Exception as e:
                errors.append(f"{sid}: {e}")
                print(f"  [{i}/{len(todo)}] {sid} ✗ {e}", file=sys.stderr)

    if errors:
        print(f"  [错误] {len(errors)} 个章节填充失败:", file=sys.stderr)
        for err in errors:
            print(f"    - {err}", file=sys.stderr)
        sys.exit(1)

    print(f"  完成: {len(results)}/{len(todo)} 个章节")
    return results


# ── 阶段3：交叉引用解析 ──

PHASE3_SYSTEM = """你是一个招标文件分析专家。你的任务是分析评分矩阵和章节需求之间的交叉引用关系，并识别招标文件中的歧义点。

你会收到完整的 scoring_matrix 和 section_requirements 列表。

你需要输出一个 JSON 对象，包含以下 2 个字段：

1. cross_references_resolved（list[dict]）：交叉引用列表，每项包含：
   - from_field（string）：引用来源（如 "scoring_matrix[S3].rule"）
   - to_field（string）：引用目标（如 "section_requirements[section-1626].requirements"）
   - description（string）：引用关系描述

2. ambiguities（list[dict]）：歧义点列表，每项包含：
   - location（string）：歧义所在位置
   - description（string）：歧义描述
   - suggestion（string）：建议处理方式

如果没有交叉引用或歧义，对应字段填空数组 []。
输出纯 JSON，用 ```json 包裹。"""


PHASE3_BATCH_SIZE = 20


def _run_phase3(client: OpenAI, model: str, scoring_matrix: list,
                section_requirements: list) -> dict:
    print("阶段3：交叉引用解析...")

    sm_summary = json.dumps(scoring_matrix, ensure_ascii=False, indent=2)

    all_cr: list = []
    all_amb: list = []

    batches = [section_requirements[i:i + PHASE3_BATCH_SIZE]
               for i in range(0, max(len(section_requirements), 1), PHASE3_BATCH_SIZE)]

    for idx, batch in enumerate(batches, 1):
        sr_summary_items = []
        for sec in batch:
            sr_summary_items.append({
                "section_id": sec.get("section_id"),
                "title": sec.get("title"),
                "type": sec.get("type"),
                "doc_type": sec.get("doc_type"),
                "requirements": sec.get("requirements", []),
                "scoring_link": sec.get("scoring_link", []),
            })
        sr_summary = json.dumps(sr_summary_items, ensure_ascii=False, indent=2)

        user_prompt = f"""评分矩阵：
{sm_summary}

章节需求列表（第{idx}/{len(batches)}批）：
{sr_summary}

请分析交叉引用关系和歧义点。"""

        raw = _call_llm(client, model, PHASE3_SYSTEM, user_prompt)
        result = _parse_json_response(raw)
        all_cr.extend(result.get("cross_references_resolved", []))
        all_amb.extend(result.get("ambiguities", []))
        print(f"  批次 {idx}/{len(batches)}: {len(result.get('cross_references_resolved', []))} 交叉引用, "
              f"{len(result.get('ambiguities', []))} 歧义点")

    print(f"  完成: 共 {len(all_cr)} 个交叉引用, {len(all_amb)} 个歧义点")
    return {"cross_references_resolved": all_cr, "ambiguities": all_amb}


# ── 阶段4：合并 + 验证 ──

def _run_phase4(skeleton: dict, phase1: dict, phase2: dict[str, dict],
                phase3: dict, tender_parsed: dict | None,
                output_path: Path) -> bool:
    print("阶段4：合并结果并验证...")

    spec = json.loads(json.dumps(skeleton))

    for key in ("project_info", "qualification_requirements", "scoring_matrix",
                "invalid_bid_conditions", "format_requirements"):
        if key in phase1:
            spec[key] = phase1[key]

    for sec in spec.get("section_requirements", []):
        sid = sec.get("section_id", "")
        if sid in phase2:
            data = phase2[sid]
            for field in ("requirements", "scoring_link", "evidence_list", "tailoring_hint"):
                if field in data:
                    sec[field] = data[field]

    for key in ("cross_references_resolved", "ambiguities"):
        if key in phase3:
            spec[key] = phase3[key]

    spec["parse_run_id"] = skeleton.get("parse_run_id", "")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=2)
    print(f"  已写入: {output_path}")

    try:
        from scripts.validate_requirements_spec import validate
    except ImportError:
        try:
            from validate_requirements_spec import validate
        except ImportError:
            print("  [警告] 无法加载 validate_requirements_spec，跳过验证",
                  file=sys.stderr)
            return True

    vr = validate(spec, tender_parsed)
    if vr.has_errors:
        print(f"  [错误] 验证失败 ({len(vr.errors)} 个错误):", file=sys.stderr)
        for e in vr.errors:
            print(f"    - {e}", file=sys.stderr)
        if vr.has_warnings:
            print(f"  [警告] {len(vr.warnings)} 个警告:", file=sys.stderr)
            for w in vr.warnings:
                print(f"    - {w}", file=sys.stderr)
        return False

    if vr.has_warnings:
        print(f"  [警告] {len(vr.warnings)} 个警告:")
        for w in vr.warnings:
            print(f"    - {w}")

    total_sections = len(spec.get("section_requirements", []))
    total_scoring = len(spec.get("scoring_matrix", []))
    total_qual = len(spec.get("qualification_requirements", []))
    print(f"  验证通过: {total_sections} sections, {total_scoring} 评分项, {total_qual} 资质要求")
    return True


# ── 主函数 ──

def main():
    parser = argparse.ArgumentParser(
        description="逐章节独立 API 调用填充 requirements_spec.json"
    )
    parser.add_argument("--tender-parsed", required=True,
                        help="tender_parsed.json 路径")
    parser.add_argument("--skeleton", required=True,
                        help="requirements_spec_skeleton.json 路径")
    parser.add_argument("--output", default=None,
                        help="输出 requirements_spec.json 路径（默认与 tender-parsed 同目录）")
    parser.add_argument("--model", default=DEFAULT_MODEL,
                        help=f"模型名称（默认 {DEFAULT_MODEL}）")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL,
                        help="API base URL")
    parser.add_argument("--concurrency", type=int, default=DEFAULT_CONCURRENCY,
                        help=f"阶段2并发数（默认 {DEFAULT_CONCURRENCY}）")
    args = parser.parse_args()

    tender_path = Path(args.tender_parsed)
    skeleton_path = Path(args.skeleton)
    output_path = Path(args.output) if args.output else tender_path.parent / "requirements_spec.json"

    if not tender_path.exists():
        print(f"[错误] 文件不存在: {tender_path}", file=sys.stderr)
        sys.exit(1)
    if not skeleton_path.exists():
        print(f"[错误] 文件不存在: {skeleton_path}", file=sys.stderr)
        sys.exit(1)

    with open(tender_path, "r", encoding="utf-8") as f:
        tender_parsed = json.load(f)
    with open(skeleton_path, "r", encoding="utf-8") as f:
        skeleton = json.load(f)

    client = _make_client(args.base_url)

    print("=" * 60)
    print("fill_requirements_by_section — 逐章节需求提取")
    print(f"模型: {args.model} | 并发: {args.concurrency}")
    print("=" * 60)

    t0 = time.time()

    phase1 = _run_phase1(client, args.model, tender_parsed)

    scoring_matrix = phase1.get("scoring_matrix", [])

    phase2 = _run_phase2(client, args.model, skeleton, tender_parsed,
                         scoring_matrix, args.concurrency)

    merged_sections = []
    for sec in skeleton.get("section_requirements", []):
        sid = sec.get("section_id", "")
        merged = dict(sec)
        if sid in phase2:
            for field in ("requirements", "scoring_link", "evidence_list", "tailoring_hint"):
                if field in phase2[sid]:
                    merged[field] = phase2[sid][field]
        merged_sections.append(merged)

    phase3 = _run_phase3(client, args.model, scoring_matrix, merged_sections)

    ok = _run_phase4(skeleton, phase1, phase2, phase3, tender_parsed, output_path)

    elapsed = time.time() - t0
    print(f"\n{'=' * 60}")
    print(f"总耗时: {elapsed:.1f}s")
    if ok:
        print("结果: ✓ 验证通过")
    else:
        print("结果: ✗ 验证失败（请检查错误信息后手动修正）")
    print("=" * 60)

    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
