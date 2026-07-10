#!/usr/bin/env python3
"""
search_text_registry.py — 文字素材索引搜索器

搜索 text_registry.jsonl，支持关键词匹配和分类过滤。

用法:
    python search_text_registry.py --query "张三 房地产估价师"
    python search_text_registry.py --query "2024 营业收入" --type financial_year
    python search_text_registry.py --query "交通银行" --type performance
    python search_text_registry.py --query "陕西分公司" --type branch
    python search_text_registry.py --query "ISO9001" --type section
    python search_text_registry.py --query "土地估价师" --type person

支持的 --type 值:
    person          company_personnel.md 中的人员档案
    person_roster   TEAM_ROSTER.md 中的花名册行
    financial_year  按年份的财务数据
    performance     业绩合同记录
    branch          分支机构
    certificate     证书注册信息
    section         通用 md section（资质、简介等）
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from path_resolver import resolve_paths


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    records = []
    if not path.exists():
        return records
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def score_record(record: Dict[str, Any], terms: List[str]) -> float:
    """对一条记录打分。"""
    hay = (record.get("search_text", "") + " " +
           record.get("heading", "") + " " +
           record.get("name", "") + " " +
           record.get("category", "") + " " +
           record.get("section", "") + " " +
           record.get("year", "") + " " +
           record.get("source_file", "") + " " +
           " ".join(str(v) for v in record.get("fields", {}).values())
           ).lower()

    score = 0.0
    matched = 0
    for term in terms:
        if term in hay:
            score += 1.0
            matched += 1

    if matched == 0:
        return 0.0

    # 全部 term 命中加分
    if matched == len(terms):
        score += 0.5

    # 按记录类型微调（细粒度记录比通用 section 更有价值）
    rt = record.get("record_type", "")
    if rt in ("person", "person_roster"):
        score += 0.3
    elif rt in ("financial_year", "performance", "certificate"):
        score += 0.2
    elif rt == "branch":
        score += 0.1

    # 有结构化字段的记录加分
    if record.get("fields"):
        score += 0.1

    return score


def format_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """精简输出字段。"""
    out = {
        "record_id": record.get("record_id", ""),
        "record_type": record.get("record_type", ""),
        "source_file": record.get("source_file", ""),
    }
    if record.get("name"):
        out["name"] = record["name"]
    if record.get("heading"):
        out["heading"] = record["heading"]
    if record.get("year"):
        out["year"] = record["year"]
    if record.get("category"):
        out["category"] = record["category"]
    if record.get("section"):
        out["section"] = record["section"]
    if record.get("fields"):
        out["fields"] = record["fields"]
    if record.get("body"):
        # body 截断，避免输出太长
        body = record["body"]
        if len(body) > 500:
            body = body[:500] + "…"
        out["body"] = body
    return out


def main():
    parser = argparse.ArgumentParser(
        description="搜索文字素材索引 text_registry.jsonl"
    )
    parser.add_argument("--query", required=True, help="搜索关键词（空格分隔多词）")
    parser.add_argument("--type", dest="record_type", default="",
                        help="筛选记录类型: person, person_roster, financial_year, "
                             "performance, branch, certificate, section")
    parser.add_argument("--source", default="",
                        help="筛选来源文件名（部分匹配），如 personnel, financials")
    parser.add_argument("--limit", type=int, default=10, help="最多返回条数")
    parser.add_argument("--manifest", default="")
    parser.add_argument("--root", default="")
    parser.add_argument("--data-root", dest="data_root", default="")
    args = parser.parse_args()

    resolved = resolve_paths(
        manifest_path=args.manifest or None,
        library_root=args.root or None,
        data_root=args.data_root or None,
    )
    registry_path = resolved.indexes_root / "text_registry.jsonl"

    if not registry_path.exists():
        print(json.dumps({
            "error": f"索引文件不存在: {registry_path}",
            "hint": "请先运行 build_text_registry.py 构建索引",
        }, ensure_ascii=False, indent=2))
        return

    records = load_jsonl(registry_path)
    terms = [t.strip().lower() for t in args.query.split() if t.strip()]

    # 过滤
    if args.record_type:
        records = [r for r in records if r.get("record_type") == args.record_type]
    if args.source:
        src_lower = args.source.lower()
        records = [r for r in records if src_lower in r.get("source_file", "").lower()]

    # 打分排序
    scored = []
    for r in records:
        s = score_record(r, terms)
        if s > 0:
            scored.append((s, r))
    scored.sort(key=lambda x: -x[0])

    # 输出
    output = {
        "query": args.query,
        "record_type_filter": args.record_type or "(all)",
        "source_filter": args.source or "(all)",
        "total_matches": len(scored),
        "showing": min(args.limit, len(scored)),
        "results": [],
    }
    for s, r in scored[:args.limit]:
        entry = format_record(r)
        entry["score"] = round(s, 2)
        output["results"].append(entry)

    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
