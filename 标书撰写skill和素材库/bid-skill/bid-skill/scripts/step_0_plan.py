"""规划 Agent：为每个标项文件生成执行计划。

读取 tender_parsed.json 和 capability_manifest.json，调用 LLM 识别招标文件结构，
匹配系统已有 DocType，输出 execution_plan.json 和 execution_plan_report.md。

用法：
  python scripts/step_0_plan.py \
    --tender-parsed output/tender_parsed.json \
    --capability-manifest configs/capability_manifest.json \
    --output output/execution_plan.json \
    [--model deepseek-chat] \
    [--base-url https://api.deepseek.com]

环境变量：
  DEEPSEEK_API_KEY：DeepSeek API 密钥
"""

import _path_setup  # noqa: F401 — 必须第一行，注入 bid-skill 根到 sys.path

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

from openai import OpenAI

# ── 常量 ──

DEFAULT_MODEL = "deepseek-v4-pro"
DEFAULT_BASE_URL = "https://api.deepseek.com"

# ── LLM 调用 ──


def _get_api_key() -> str:
    """读取 API key：优先环境变量 → .env 文件。"""
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key

    # 手动读取 .env 文件（兜底）
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if env_path.exists():
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("DEEPSEEK_API_KEY") and "=" in line:
                    val = line.split("=", 1)[1].strip()
                    if val:
                        return val

    print("[错误] 未找到 DEEPSEEK_API_KEY。请在 .env 文件中设置或通过环境变量 export。",
          file=sys.stderr)
    sys.exit(1)


def _get_base_url() -> str:
    url = os.environ.get("DEEPSEEK_BASE_URL", "").strip()
    if url:
        return url
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if env_path.exists():
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("DEEPSEEK_BASE_URL") and "=" in line:
                    val = line.split("=", 1)[1].strip()
                    if val:
                        return val
    return DEFAULT_BASE_URL


def _make_client(base_url: str) -> OpenAI:
    api_key = _get_api_key()
    return OpenAI(api_key=api_key, base_url=base_url)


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


def _parse_json_response(text: str) -> dict:
    """从 LLM 响应中解析 JSON。

    处理常见问题：markdown 代码块包裹、字符串内未转义换行、
    尾逗号、注释等 LLM 常见的非标准 JSON 输出。
    """
    text = text.strip()

    # 1. 优先提取 ```json ... ``` 代码块内容
    m = re.search(r'```(?:json)?\s*([\s\S]+?)\s*```', text)
    if m:
        text = m.group(1).strip()

    # 2. 提取最外层 { }
    i = text.find('{')
    j = text.rfind('}')
    if i != -1 and j > i:
        text = text[i:j + 1]

    # 3. 尝试直接解析
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 4. 修复常见 LLM JSON 问题后重试
    fixed = _repair_llm_json(text)
    if fixed:
        try:
            return json.loads(fixed)
        except json.JSONDecodeError:
            pass

    raise ValueError(f"无法从 LLM 响应中解析 JSON (已尝试直接解析和修复):\n{text[:500]}")


def _repair_llm_json(text: str) -> str | None:
    """修复 LLM 输出的常见 JSON 格式问题。"""
    import re as _re

    repaired = text

    # 去除 JSON 外的 markdown 标记行
    repaired = _re.sub(r'^[^{[]*', '', repaired)
    repaired = _re.sub(r'[^}\]]*$', '', repaired)

    # 去除尾部逗号（"key": value,}  → "key": value}）
    repaired = _re.sub(r',\s*}', '}', repaired)
    repaired = _re.sub(r',\s*]', ']', repaired)

    # 去除单行 // 注释
    repaired = _re.sub(r'//[^\n]*', '', repaired)

    # 将字符串值中未转义的换行符替换为空格
    # 匹配 "key": "value containing
    # newlines" 这种情况
    def _fix_string_content(m: _re.Match) -> str:
        key_part = m.group(1)
        value_content = m.group(2)
        # 替换未转义的换行和制表符
        value_content = value_content.replace('\n', ' ').replace('\r', '').replace('\t', ' ')
        # 转义双引号
        value_content = value_content.replace('"', '\\"')
        return f'"{key_part}": "{value_content}"'

    repaired = _re.sub(
        r'"(\w+)":\s*"([^"]*(?:\n[^"]*)*)"',
        _fix_string_content,
        repaired,
        flags=_re.MULTILINE,
    )

    # 处理 Python 风格的 True/False/None → true/false/null
    repaired = _re.sub(r'\bTrue\b', 'true', repaired)
    repaired = _re.sub(r'\bFalse\b', 'false', repaired)
    repaired = _re.sub(r'\bNone\b', 'null', repaired)

    if repaired == text:
        return None
    return repaired


# ── Prompt 构建 ──


def _build_system_prompt() -> str:
    return """你是一个标书自动生成系统的规划器（Plan Agent）。你的任务是在系统能力边界内，为招标文件的每个章节找到最优的 DocType 匹配方案。

## 你的角色定位

你不是一个"自由创作"的 AI，而是一个"精准匹配"的规划器：
- 你只能从系统能力清单中选择已有的 DocType
- 你不能创造新的 DocType（不存在的需求应标记为 capability_gap）
- 你的价值在于：比人工更快更准地完成章节→DocType 的匹配

## 核心匹配原则

### 原则 1：语义匹配，而非关键词匹配
不要仅因为章节标题包含某个关键词就匹配。必须理解章节的实际要求。例如：
- 章节标题"投标人资格要求"可能包含营业执照、资质证书、财务报告等多个子需求 → 拆分为多个 section
- 章节标题"项目负责人要求"本质是 service_team 的特化形式 → 匹配 service_team

### 原则 2：置信度三档校准
- **confidence >= 0.85**：章节要求与 DocType 的 applicable_scenarios 高度吻合，典型场景直接命中
- **0.70 <= confidence < 0.85**：章节要求与 DocType 部分吻合，需要用户二次确认
- **confidence < 0.70**：模糊匹配，应同时考虑 capability_gap 的可能性

### 原则 3：疑者从 gap
如果不确定某个章节应该匹配什么 DocType，或者匹配的 confidence < 0.5，**宁可标记为 capability_gap**，让用户人工判断。宁可多一个 gap 让用户确认，也不能错配导致标书内容错误。

### 原则 4：注意 DocType 的细分差异
以下 DocType 容易混淆，请特别注意区分：
- **letter_of_bid（投标函）** vs **commitment_letter（承诺函）**：投标函声明投标价格和工期；承诺函承诺文件真实有效
- **qualification_certificate（资质证书）** vs **management_certification（管理体系认证）**：资质证书是行业从业资质（如房地产估价机构备案证书）；管理体系认证是 ISO 等标准认证
- **tech_deviation_table（技术偏离表）** vs **p2p_response（逐条响应）** vs **requirement_response_table（需求响应表）**：偏离表标注有无偏离；逐条响应对每一条技术要求做实质性回应；需求响应表更通用
- **service_plan（服务方案）** vs **consulting_service（咨询服务）** vs **local_service（本地化服务）**：服务方案是通用技术方案；咨询服务侧重咨询方法论；本地化服务侧重驻场/本地团队
- **integrity_commitment（诚信承诺书）** vs **commitment_letter（承诺函）**：诚信承诺书专门针对围标串标等诚信问题；承诺函更通用

## 输出要求
1. 严格按指定 JSON Schema 输出，不要添加额外字段
2. matched_doc_type 必须是能力清单中存在的 doc_type 值，或为 null
3. confidence 必须是 0-1 之间的小数，保留 2 位
4. 每个 section 的 reasoning 必须写清楚"该章节要求了什么，为什么匹配/不匹配某个 DocType"
5. capability_gaps 中的每个 gap 必须有具体的 inferred_name 和 suggested_action"""


def _build_user_prompt(capability_manifest: dict, tender_structure: dict) -> str:
    """构建用户 Prompt。"""
    # 提取能力清单摘要（包含完整信息以帮助 LLM 区分相似 DocType）
    manifest_summary = []
    for dt in capability_manifest.get("doc_types", []):
        summary = {
            "doc_type": dt["doc_type"],
            "display_name": dt["display_name"],
            "description": dt["description"],
            "category": dt["category_name"],
            "applicable_scenarios": dt["applicable_scenarios"],
        }
        # 有不适用场景时也纳入，帮助 LLM 做排除判断
        if dt.get("not_applicable_scenarios"):
            summary["not_applicable_scenarios"] = dt["not_applicable_scenarios"]
        # 有限制时也纳入
        if dt.get("limitations"):
            summary["limitations"] = dt["limitations"]
        manifest_summary.append(summary)

    # 提取招标文件结构
    chapters_data = tender_structure.get("chapters", [])
    template_blocks = tender_structure.get("template_blocks", [])

    prompt = f"""## 系统能力清单

以下是系统当前支持的 {len(manifest_summary)} 种文档类型（DocType），按分类排列：

```json
{json.dumps(manifest_summary, ensure_ascii=False, indent=2)}
```

## 招标文件结构

### 原文章节

"""
    for chapter in chapters_data:
        chapter_no = chapter.get("chapter_no", "")
        title = chapter.get("title", "")
        sections = chapter.get("sections", [])
        prompt += f"#### {chapter_no} {title}\n"
        for section in sections:
            section_id = section.get("section_id", "")
            section_title = section.get("title", "")
            # 包含段落文本摘要帮助语义理解
            paragraphs = section.get("paragraphs", [])
            text_preview = ""
            if paragraphs:
                # 取前 200 字作为上下文
                first_text = ""
                for p in paragraphs[:3]:
                    t = (p.get("raw_text") or p.get("text") or "").strip()
                    if t:
                        first_text += t[:100] + " "
                if first_text.strip():
                    text_preview = f"  [内容摘要: {first_text.strip()[:200]}]"
            prompt += f"- {section_id}: {section_title}{text_preview}\n"
        prompt += "\n"

    if template_blocks:
        prompt += "### 投标文件模板结构\n\n"
        prompt += "招标文件中定义的投标文件模板包含以下章节（按出现顺序），**doc_section 列标注了系统已知的 DocType 对应关系，请优先使用**：\n\n"
        for block in template_blocks[:80]:  # 限制数量避免 Prompt 过长
            block_id = block.get("block_id", "")
            block_title = block.get("title", "")
            doc_section = block.get("doc_section", "")
            if doc_section:
                prompt += f"- {block_id}: {block_title} (doc_section={doc_section}) **← 已明确标注，优先匹配此 DocType**\n"
            else:
                prompt += f"- {block_id}: {block_title}\n"
        prompt += "\n"

    prompt += """## 任务

请分析以上招标文件结构，完成以下任务：

### 任务 1：识别标项文件
识别招标文件要求提交几个标项文件（如"商务技术文件-标项一"、"价格文件"等），每个标项文件作为一个 bid_item。

### 任务 2：逐章节匹配 DocType
对每个标项文件的每个章节，匹配系统已有的 DocType。

**重要**：招标文件的原文章节（chapters）是**招标方的要求描述**，不是投标人需要提交的响应章节。
投标人真正需要响应的章节是 template_blocks 中列出的模板章节。

**匹配策略**：
- template_blocks 中已标注 doc_section 的 → 直接匹配，confidence=0.95~0.98，「章节来源」标为"投标文件模板"
- template_blocks 中未标注的 → 根据标题+内容匹配系统 DocType
- **原文章节(chapters)的标题(如项目概况/投标人资格要求/时间安排/投标文件组成/评分标准/技术评分)是招标方的说明**，这些不需要投标人提交对应章节。它们标记为 capability_gap + fallback_mode="skip"，action="capability_gap"即可

**匹配决策流程：**
1. 先看 template_blocks → 优先匹配，已标注 doc_section 的直接用
2. 原文章节不在 template_blocks 中的 → capability_gap + fallback_mode="skip"（这些是招标方说明，不需要投标响应）
3. 遍历能力清单 → 找到 applicable_scenarios 最匹配的 DocType
4. 评估 confidence → 按三档校准规则打分

**fallback_mode 取值规则：**
- `content_compose`：章节需要文字撰写，但无专用 Builder（如服务方案类）
- `skip`：章节可暂不处理，不影响标书完整性
- `manual_required`：章节需要人工准备材料，系统无法自动生成

### 任务 3：声明依赖关系
如果某个标项文件的生成依赖另一个标项文件的输出（如价格文件依赖商务技术文件中的报价数据），在 depends_on 中声明。

### 输出格式

严格按以下 JSON Schema 输出（只输出 JSON，不要输出其他内容）：

```json
{
  "execution_plan": {
    "bid_items": [
      {
        "item_id": "标项一",
        "title": "商务技术文件",
        "output_filename_prefix": "商务技术文件-标项一",
        "sections": [
          {
            "section_id": "从tender中提取的section_id",
            "title": "章节标题（原样）",
            "chapter_source": "第X章 章节名",
            "matched_doc_type": "service_team 或 null（注意：必须是能力清单中存在的 doc_type 值）",
            "confidence": 0.92,
            "action": "use_existing_builder",
            "fallback_mode": null,
            "reasoning": "该章节要求提供拟派项目团队人员名单及证书，与 service_team 的 applicable_scenarios 完全吻合"
          },
          {
            "section_id": "section-cert-xxx",
            "title": "资质证书",
            "chapter_source": "第3章 评标办法",
            "matched_doc_type": null,
            "confidence": 0,
            "action": "capability_gap",
            "fallback_mode": "manual_required",
            "reasoning": "该章节要求提供特种设备检验资质，系统目前不支持此类资质证书的自动生成"
          }
        ],
        "depends_on": []
      }
    ],
    "capability_gaps": [
      {
        "inferred_name": "special_equipment_qualification",
        "section_source": "section-cert-xxx",
        "description": "要求提供特种设备检验资质证书，系统当前无此 DocType",
        "suggested_action": "new_builder_needed"
      }
    ]
  }
}
```

**注意：**
- section_id 必须从招标文件结构中原样提取，不得编造
- 如果 template_blocks 中有对应 section，优先使用 template_blocks 中的 block_id 作为 section_id
- 每个 section 都必须出现在某个 bid_item 中，不得遗漏
- capability_gaps 中的每个条目都必须对应一个 action="capability_gap" 的 section

请开始分析并输出结果。"""

    return prompt


# ── 报告生成 ──


def _generate_report(execution_plan: dict) -> str:
    """生成人类可读的 Markdown 报告。"""
    lines = ["# 执行计划报告\n"]
    lines.append(f"生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}\n")

    # 统计
    bid_items = execution_plan.get("execution_plan", {}).get("bid_items", [])
    capability_gaps = execution_plan.get("execution_plan", {}).get("capability_gaps", [])

    total_sections = sum(len(item.get("sections", [])) for item in bid_items)
    # 排除 skip 的章节（原文章节中的招标方说明）
    actionable_sections = sum(
        1 for item in bid_items
        for section in item.get("sections", [])
        if section.get("fallback_mode") != "skip"
    )
    matched_count = sum(
        1 for item in bid_items
        for section in item.get("sections", [])
        if section.get("action") == "use_existing_builder"
    )
    gap_count = sum(
        1 for item in bid_items
        for section in item.get("sections", [])
        if section.get("action") == "capability_gap" and section.get("fallback_mode") != "skip"
    )
    skip_count = total_sections - actionable_sections

    lines.append("## 统计摘要\n")
    lines.append(f"- 标项文件数量：{len(bid_items)}")
    lines.append(f"- 章节总数：{total_sections}")
    if skip_count > 0:
        lines.append(f"- 招标方说明章节（已自动跳过）：{skip_count}")
    lines.append(f"- 可操作章节：{actionable_sections}")
    lines.append(f"- 已匹配 DocType：{matched_count}")
    lines.append(f"- 能力缺口：{gap_count}")
    if actionable_sections > 0:
        match_rate = matched_count / actionable_sections * 100
        lines.append(f"- 匹配率：{match_rate:.1f}% (基于可操作章节)")
    lines.append("")

    # 各标项文件详情
    for item in bid_items:
        item_id = item.get("item_id", "")
        title = item.get("title", "")
        sections = item.get("sections", [])

        lines.append(f"## {title}（{item_id}）\n")
        lines.append("| 章节 ID | 章节标题 | 来源 | 匹配 DocType | 置信度 | 动作 | 说明 |")
        lines.append("|---------|---------|------|-------------|--------|------|------|")

        for section in sections:
            section_id = section.get("section_id", "")
            section_title = section.get("title", "")
            chapter_source = section.get("chapter_source", "")
            matched_doc_type = section.get("matched_doc_type") or "—"
            confidence = section.get("confidence", 0)
            action = section.get("action", "")
            reasoning = section.get("reasoning", "")

            # 标记能力缺口
            if action == "capability_gap":
                matched_doc_type = f"⭐ {matched_doc_type}"

            lines.append(
                f"| {section_id} | {section_title} | {chapter_source} | "
                f"{matched_doc_type} | {confidence:.2f} | {action} | {reasoning} |"
            )
        lines.append("")

    # 能力缺口列表
    if capability_gaps:
        lines.append("## 能力缺口列表\n")
        lines.append("| 建议名称 | 来源章节 | 描述 | 建议动作 |")
        lines.append("|---------|---------|------|---------|")
        for gap in capability_gaps:
            inferred_name = gap.get("inferred_name", "")
            section_source = gap.get("section_source", "")
            description = gap.get("description", "")
            suggested_action = gap.get("suggested_action", "")
            lines.append(f"| ⭐ {inferred_name} | {section_source} | {description} | {suggested_action} |")
        lines.append("")

    return "\n".join(lines)


# ── 主函数 ──


def main() -> int:
    parser = argparse.ArgumentParser(
        description="规划 Agent：为每个标项文件生成执行计划"
    )
    parser.add_argument(
        "--tender-parsed",
        required=True,
        help="tender_parsed.json 文件路径",
    )
    parser.add_argument(
        "--capability-manifest",
        default=str(Path(__file__).resolve().parent.parent / "configs" / "capability_manifest.json"),
        help="capability_manifest.json 文件路径（默认：configs/capability_manifest.json）",
    )
    parser.add_argument(
        "--output",
        "-o",
        help="execution_plan.json 输出路径（默认：与 tender-parsed 同目录）",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"LLM 模型（默认：{DEFAULT_MODEL}）",
    )
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"LLM API 地址（默认：{DEFAULT_BASE_URL}）",
    )
    args = parser.parse_args()

    # 读取输入文件
    tender_parsed_path = Path(args.tender_parsed)
    if not tender_parsed_path.exists():
        print(f"[错误] tender_parsed.json 不存在: {tender_parsed_path}", file=sys.stderr)
        return 1

    capability_manifest_path = Path(args.capability_manifest)
    if not capability_manifest_path.exists():
        print(f"[错误] capability_manifest.json 不存在: {capability_manifest_path}", file=sys.stderr)
        return 1

    print(f"[输入] tender_parsed: {tender_parsed_path}")
    print(f"[输入] capability_manifest: {capability_manifest_path}")

    # 读取文件内容
    with open(tender_parsed_path, "r", encoding="utf-8") as f:
        tender_parsed = json.load(f)

    with open(capability_manifest_path, "r", encoding="utf-8") as f:
        capability_manifest = json.load(f)

    # 准备招标文件结构摘要
    tender_structure = {
        "chapters": tender_parsed.get("chapters", []),
        "template_blocks": tender_parsed.get("template_blocks", []),
    }

    print(f"[信息] 招标文件包含 {len(tender_structure['chapters'])} 个章节")
    print(f"[信息] 系统支持 {len(capability_manifest.get('doc_types', []))} 种 DocType")

    # 调用 LLM
    print("\n[步骤 1/3] 调用 LLM 生成执行计划...")
    client = _make_client(args.base_url)
    system_prompt = _build_system_prompt()
    user_prompt = _build_user_prompt(capability_manifest, tender_structure)

    try:
        response = _call_llm(client, args.model, system_prompt, user_prompt)
        execution_plan = _parse_json_response(response)
    except Exception as e:
        print(f"[错误] LLM 调用失败: {e}", file=sys.stderr)
        return 1

    # 验证输出结构
    if "execution_plan" not in execution_plan:
        print("[错误] LLM 输出缺少 execution_plan 字段", file=sys.stderr)
        return 1

    plan = execution_plan["execution_plan"]
    bid_items = plan.get("bid_items", [])
    capability_gaps = plan.get("capability_gaps", [])

    print(f"[信息] 识别到 {len(bid_items)} 个标项文件")
    print(f"[信息] 识别到 {len(capability_gaps)} 个能力缺口")

    # 确定输出路径
    if args.output:
        output_path = Path(args.output)
    else:
        output_path = tender_parsed_path.parent / "execution_plan.json"

    output_path.parent.mkdir(parents=True, exist_ok=True)

    # 保存 execution_plan.json
    print(f"\n[步骤 2/3] 保存执行计划...")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(execution_plan, f, ensure_ascii=False, indent=2)
    print(f"[输出] execution_plan.json: {output_path}")

    # 生成并保存报告
    report_path = output_path.with_suffix(".md")
    report_content = _generate_report(execution_plan)
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(report_content)
    print(f"[输出] execution_plan_report.md: {report_path}")

    # 统计匹配结果
    print(f"\n[步骤 3/3] 统计结果...")
    total_sections = sum(len(item.get("sections", [])) for item in bid_items)
    matched_count = sum(
        1 for item in bid_items
        for section in item.get("sections", [])
        if section.get("action") == "use_existing_builder"
    )
    skip_count = sum(
        1 for item in bid_items
        for section in item.get("sections", [])
        if section.get("fallback_mode") == "skip"
    )
    actionable = total_sections - skip_count
    real_gaps = sum(
        1 for item in bid_items
        for section in item.get("sections", [])
        if section.get("action") == "capability_gap" and section.get("fallback_mode") != "skip"
    )

    if actionable > 0:
        match_rate = matched_count / actionable * 100
        print(f"  - 章节总数: {total_sections}")
        if skip_count > 0:
            print(f"  - 招标方说明章节（已自动跳过）: {skip_count}")
        print(f"  - 可操作章节: {actionable}")
        print(f"  - 已匹配: {matched_count}")
        print(f"  - 能力缺口: {real_gaps}")
        print(f"  - 匹配率: {match_rate:.1f}% (基于可操作章节)")

        if match_rate < 90:
            print(f"\n[警告] 匹配率 {match_rate:.1f}% < 90%，建议检查 Prompt 或扩展能力清单")
    else:
        print("[警告] 未识别到任何可操作章节")
        if skip_count > 0:
            print(f"  (全部 {total_sections} 个章节被标记为 skip — 招标方说明章节)")

    print("\n规划完成！")
    return 0


if __name__ == "__main__":
    sys.exit(main())
