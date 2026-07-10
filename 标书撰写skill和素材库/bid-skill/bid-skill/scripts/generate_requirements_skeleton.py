"""从 tender_parsed.json 生成 requirements_spec.json 骨架。

脚本自动完成：
  1. 从 template_blocks 提取所有 section，填好 section_id + title
  2. 根据 doc_section 自动推断 doc_type
  3. 生成 8 个顶层字段的完整骨架结构
  4. 去重：同一 doc_section 的重复 section 只保留正文版本

Claude 在骨架基础上填充语义字段（requirements, scoring_link, evidence_list 等），
不需要从零构造 JSON 结构，避免遗漏 section 或字段。

用法：
  python generate_requirements_skeleton.py \
    --tender-parsed output/tender_parsed.json \
    --output output/requirements_spec_skeleton.json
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
from pathlib import Path


# ── doc_section → doc_type 映射 ──
# doc_section：tender_parser.py 解析招标文件时打上的章节标签（字符串枚举）
# doc_type：doc_type_registry.py 中注册的 builder/writer 路由键
# 当前设计 doc_section == doc_type，两者保持一一对应；若未来需要多个 section 共用同一 builder，可在此处分叉
# 新增 doc_type 时需同步更新：
#   1. 本文件 DOC_SECTION_TO_DOC_TYPE + DOC_SECTION_TO_TYPE
#   2. doc_type_registry.py _ROUTES
#   3. doc_type_classifier.py _KEYWORD_RULES
#   4. builders/ 下新建对应 builder 文件
DOC_SECTION_TO_DOC_TYPE = {
    # ── 基础文件（投标函、封面、汇总表等）──
    "bid_cover": "bid_cover",                          # 投标文件封面
    "letter_of_bid": "letter_of_bid",                  # 投标函 / 响应函
    "bid_summary_table": "bid_summary_table",          # 投标报价汇总表
    "attachment_placeholder": "attachment_placeholder", # 附件占位（营业执照、社保等扫描件）
    "bid_bond_refund_account": "bid_bond_refund_account", # 投标保证金退款账户信息
    "commitment_letter": "commitment_letter",          # 承诺书 / 声明函
    "authorization_letter": "authorization_letter",    # 法定代表人授权书
    "integrity_commitment": "integrity_commitment",    # 廉洁承诺书
    "related_party_disclosure": "related_party_disclosure", # 关联关系披露表
    # ── 团队与业绩 ──
    "service_team": "service_team",                    # 服务团队人员一览表
    "performance_cases": "performance_cases",          # 类似业绩案例表
    # ── 偏离表 ──
    "tech_deviation_table": "tech_deviation_table",    # 技术/服务需求偏离表
    "contract_deviation_table": "contract_deviation_table", # 合同条款偏离表
    # ── 方案类（content_compose，需 Claude 生成正文）──
    "local_service": "local_service",                  # 本地服务能力
    "p2p_response": "p2p_response",                    # 点对点应答表
    "confidentiality_measures": "confidentiality_measures", # 保密措施
    "consulting_service": "consulting_service",        # 专业咨询服务
    # ── 兜底：无专用 builder 时走 ContentFiller 锚点填充 ──
    "fallback_anchor_fill": "fallback_anchor_fill",
    # ── P1 新增：已有 builder 的 doc_section ──
    "financial_report": "financial_report",            # 近两年财务状况 / 审计报告
    "enterprise_credit": "enterprise_credit",          # 企业信誉 / 纳税信用等级
    "qualification_certificate": "qualification_certificate", # 资质证书
    "management_certification": "management_certification",   # 管理体系认证（ISO）
    "years_of_experience": "years_of_experience",      # 从业年限证明
    "bidder_introduction": "bidder_introduction",      # 投标人情况介绍
    "service_plan": "service_plan",                    # 服务方案 / 技术方案
    # ── P2 新增 ──
    "review_index": "review_index",                    # 评审索引表（页码对照）
    "customer_satisfaction": "customer_satisfaction",  # 客户满意度证明材料
    "pricing_table": "pricing_table",                  # 报价表
    "requirement_response_table": "requirement_response_table",  # 条款响应表（商务/技术）
}

# doc_section → 默认的 section type
# type 含义（影响 requirements_spec.json 中每个 section 的处理方式）：
#   skip           - 模板固定内容，由 builder 直接生成，Claude 无需填写 requirements
#   table_fill     - 表格填充，builder 按行列映射填入字段值
#   evidence_attach - 附件/扫描件插入，builder 从素材库检索图片
#   content_compose - 正文撰写，builder 生成段落文本（可能调用 Claude 生成内容）
DOC_SECTION_TO_TYPE = {
    # skip：模板固定，builder 自动处理，不需要 Claude 填 requirements
    "bid_cover": "skip",
    "letter_of_bid": "skip",
    "commitment_letter": "skip",
    "authorization_letter": "skip",
    "integrity_commitment": "skip",
    "bidder_introduction": "skip",
    # table_fill：表格类，按字段映射填入
    "bid_summary_table": "table_fill",
    "bid_bond_refund_account": "table_fill",
    "related_party_disclosure": "table_fill",
    "service_team": "table_fill",
    "performance_cases": "table_fill",
    "tech_deviation_table": "table_fill",
    "contract_deviation_table": "table_fill",
    "p2p_response": "table_fill",
    "requirement_response_table": "table_fill",  # 条款响应表
    "review_index": "table_fill",       # P2
    "pricing_table": "table_fill",      # P2
    # evidence_attach：附件扫描件，从素材库检索图片插入
    "attachment_placeholder": "evidence_attach",
    "financial_report": "evidence_attach",   # P1
    "enterprise_credit": "evidence_attach",  # P1
    "qualification_certificate": "evidence_attach",  # P1
    "management_certification": "evidence_attach",   # P1
    "years_of_experience": "evidence_attach",        # P1
    "customer_satisfaction": "evidence_attach",      # P2
    # content_compose：正文撰写，builder 生成段落
    "local_service": "content_compose",
    "confidentiality_measures": "content_compose",
    "consulting_service": "content_compose",
    "service_plan": "content_compose",       # P1
    "fallback_anchor_fill": "content_compose",  # 兜底，走锚点填充
}


def _extract_chapter_number(title: str) -> str | None:
    """提取中文章节编号（一、二、...二十一、等），用于去重判断。"""
    match = re.match(r"^([\u4e00-\u9fff]+)、", title)
    if match:
        return match.group(1)
    return None


def _is_toc_entry(block: dict, all_blocks: list[dict]) -> bool:
    """判断是否为目录页条目（同 doc_section 下存在段落更多的 block）。

    启发式规则：同一 doc_section 下有段落数严格大于本 block 的其他 section block，
    则本 block 为目录条目。不设段落数上限——招标文件的目录页可能有多段。
    """
    if not block.get("block_id", "").startswith("section-"):
        return False

    doc_section = block.get("doc_section", "")
    para_count = len(block.get("paragraph_indexes", []))
    for other in all_blocks:
        if other is block:
            continue
        if other.get("doc_section") == doc_section:
            if other.get("block_id", "").startswith("section-"):
                if len(other.get("paragraph_indexes", [])) > para_count:
                    return True
    return False


def _deduplicate_sections(sections: list[dict]) -> list[dict]:
    """去除目录页简要条目，保留正文版本。

    招标文件模板通常有两层结构：
    - 前半部分是目录页（每章只有标题+段落编号指引，1-2个段落）
    - 后半部分是正文（每章展开的完整内容，段落多）

    同一 doc_section 下如果有目录条目和正文条目：
    - 去掉目录条目（_is_toc_entry=True 的）
    - 保留所有正文条目（段落多的、或唯一的）
    同一 doc_section 下如果有多个不同章节的正文条目（如 attachment_placeholder 下有
    "营业执照"和"工商变更"），全部保留——它们是不同章节，不是重复。
    """
    # 只去掉被标记为 toc_entry 的条目
    result = []
    for sec in sections:
        if sec.get("_is_toc_entry"):
            continue
        result.append(sec)

    # 如果去重后某个 doc_section 完全消失（所有 section 都是 toc_entry），
    # 回退保留该 doc_section 的第一个条目
    remaining_doc_sections = {s.get("_doc_section") for s in result}
    all_doc_sections: dict[str, dict] = {}
    for sec in sections:
        ds = sec.get("_doc_section", "")
        if ds not in all_doc_sections:
            all_doc_sections[ds] = sec

    for ds, first_sec in all_doc_sections.items():
        if ds not in remaining_doc_sections:
            result.append(first_sec)

    return result


def generate_skeleton(tender_parsed: dict) -> dict:
    """从 tender_parsed.json 生成 requirements_spec.json 骨架。"""

    parse_run_id = tender_parsed.get("parse_run_id", "")
    template_blocks = tender_parsed.get("template_blocks", [])

    if not template_blocks:
        print("[错误] tender_parsed.json 中没有 template_blocks", file=sys.stderr)
        sys.exit(1)

    # ── 1. 提取顶层 section（block-* 子 block 不生成独立条目）──
    raw_sections = []
    for block in template_blocks:
        block_id = block.get("block_id", "")
        # 只处理 section-* 级别的 block
        if not block_id.startswith("section-"):
            continue

        title = block.get("title", "")
        doc_section = block.get("doc_section", "")
        doc_type = DOC_SECTION_TO_DOC_TYPE.get(doc_section, "")
        default_type = DOC_SECTION_TO_TYPE.get(doc_section, "evidence_attach")

        # fallback_anchor_fill 细分：纯分隔页（段落少且标题含"响应文件"/"其他材料"）→ skip
        if doc_section == "fallback_anchor_fill" and default_type == "content_compose":
            paragraphs = block.get("paragraph_indexes", [])
            separator_keywords = ("响应文件", "其他材料", "其他")
            if len(paragraphs) <= 6 and any(kw in title for kw in separator_keywords):
                default_type = "skip"

        section_entry = {
            "section_id": block_id,
            "title": title,
            "type": default_type,
            "doc_type": doc_type,
            "requirements": [],
            "scoring_link": [],
            "evidence_list": [],
            # 临时字段，去重用
            "_doc_section": doc_section,
            "_is_toc_entry": _is_toc_entry(block, template_blocks),
            "_paragraph_count": len(block.get("paragraph_indexes", [])),
        }
        raw_sections.append(section_entry)

    # ── 2. 去重 ──
    deduped = _deduplicate_sections(raw_sections)

    # ── 3. 清理临时字段 ──
    for sec in deduped:
        sec.pop("_doc_section", None)
        sec.pop("_is_toc_entry", None)
        sec.pop("_paragraph_count", None)

    # ── 4. 按 section_id 数字排序 ──
    def sort_key(s):
        match = re.search(r"(\d+)", s.get("section_id", ""))
        return int(match.group(1)) if match else 0

    deduped.sort(key=sort_key)

    # ── 5. 组装完整骨架 ──
    skeleton = {
        "parse_run_id": parse_run_id,
        "project_info": {
            "name": "",
            "bid_no": "",
            "deadline": "",
            "purchaser": "",
            "budget": "",
            "packages": []
        },
        "qualification_requirements": [
            {
                "id": "Q1",
                "requirement": "【待填写】",
                "source": "",
                "source_text_exact": "",
                "evidence_needed": "",
                "scoring_related": False,
                "scoring_note": ""
            }
        ],
        "scoring_matrix": [
            {
                "id": "S1",
                "category": "技术评分 / 商务评分 / 价格评分",
                "item": "【待填写】",
                "max_score": 0,
                "rule": "",
                "required_evidence": "",
                "related_section": "",
                "time_constraint": "",
                "quantity_constraint": ""
            }
        ],
        "invalid_bid_conditions": [
            {
                "id": "R1",
                "condition": "【待填写】",
                "severity": "fatal",
                "source": "",
                "source_text_exact": "",
                "our_action": "needs_check"
            }
        ],
        "format_requirements": {
            "paper_size": "A4",
            "binding": "",
            "copies": "",
            "seal_requirement": "",
            "font": "",
            "other": []
        },
        "section_requirements": deduped,
        "cross_references_resolved": [],
        "ambiguities": []
    }

    return skeleton


def main():
    parser = argparse.ArgumentParser(
        description="从 tender_parsed.json 生成 requirements_spec.json 骨架"
    )
    parser.add_argument(
        "--tender-parsed", required=True,
        help="tender_parsed.json 路径"
    )
    parser.add_argument(
        "--output", default=None,
        help="输出骨架文件路径（默认与 tender-parsed 同目录）"
    )
    args = parser.parse_args()
    if args.output is None:
        args.output = str(Path(args.tender_parsed).parent / "requirements_spec_skeleton.json")

    # 加载 tender_parsed.json
    parsed_path = Path(args.tender_parsed)
    if not parsed_path.exists():
        print(f"[错误] 文件不存在: {parsed_path}", file=sys.stderr)
        sys.exit(1)

    with open(parsed_path, "r", encoding="utf-8") as f:
        tender_parsed = json.load(f)

    # 生成骨架
    skeleton = generate_skeleton(tender_parsed)

    # 输出
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(skeleton, f, ensure_ascii=False, indent=2)

    # 统计
    sections = skeleton["section_requirements"]
    doc_types = [s["doc_type"] for s in sections if s["doc_type"]]
    print(f"骨架生成完成:")
    print(f"  section 数量: {len(sections)}")
    print(f"  已推断 doc_type: {len(doc_types)} 个")
    print(f"  doc_type 分布:")
    from collections import Counter
    for dt, count in Counter(doc_types).most_common():
        print(f"    {dt}: {count}")
    print(f"  待 Claude 填充的字段:")
    print(f"    - project_info（项目基本信息）")
    print(f"    - qualification_requirements（资质要求，替换示例条目）")
    print(f"    - scoring_matrix（评分矩阵，替换示例条目）")
    print(f"    - invalid_bid_conditions（废标条件，替换示例条目）")
    print(f"    - section_requirements[].requirements（每个section的具体要求）")
    print(f"    - section_requirements[].scoring_link（评分项关联）")
    print(f"    - section_requirements[].evidence_list（证明材料）")
    print(f"    - section_requirements[].type（可能需要调整默认值）")
    print(f"  输出: {output_path}")


if __name__ == "__main__":
    main()
