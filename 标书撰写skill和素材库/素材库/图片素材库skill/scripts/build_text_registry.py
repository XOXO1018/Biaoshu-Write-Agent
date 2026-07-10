#!/usr/bin/env python3
"""
build_text_registry.py — 文字素材索引构建器

扫描 00_公司核心信息/ 下的 md 文件，按 section 拆成可搜索的记录，
输出 text_registry.jsonl 供 search_text_registry.py 使用。

用法:
    python build_text_registry.py --manifest ../manifest.json
    python build_text_registry.py --root ".."
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from path_resolver import resolve_paths

# ---------------------------------------------------------------------------
# 解析器：把一个 md 文件拆成 section 列表
# ---------------------------------------------------------------------------

_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+)$")
_KV_RE = re.compile(r"^-\s+(\w[\w_]*)\s*[:：]\s*(.+)$")
_TABLE_SEP_RE = re.compile(r"^\|[-\s|:]+\|$")


def _parse_md_sections(text: str, source_file: str) -> List[Dict[str, Any]]:
    """将 md 文件按 heading 切分，每段提取 kv 字段和全文。"""
    lines = text.splitlines()
    sections: List[Dict[str, Any]] = []
    current: Optional[Dict[str, Any]] = None

    def _flush():
        nonlocal current
        if current is None:
            return
        body = "\n".join(current["_lines"]).strip()
        if body:
            current["body"] = body
            current["search_text"] = _build_search_text(current)
            del current["_lines"]
            sections.append(current)
        current = None

    for line in lines:
        m = _HEADING_RE.match(line.strip())
        if m:
            _flush()
            level = len(m.group(1))
            title = m.group(2).strip()
            current = {
                "source_file": source_file,
                "heading_level": level,
                "heading": title,
                "fields": {},
                "_lines": [],
            }
            continue
        if current is None:
            # 文件头部、frontmatter 等，作为 meta section
            if current is None and line.strip() and not line.startswith(">"):
                current = {
                    "source_file": source_file,
                    "heading_level": 0,
                    "heading": "(文件头)",
                    "fields": {},
                    "_lines": [],
                }
        if current is not None:
            current["_lines"].append(line)
            kv = _KV_RE.match(line.strip())
            if kv:
                current["fields"][kv.group(1)] = kv.group(2).strip()

    _flush()
    return sections


def _build_search_text(section: Dict[str, Any]) -> str:
    """拼接用于搜索的文本：heading + field values + body 关键行。"""
    parts = [section.get("heading", "")]
    for k, v in section.get("fields", {}).items():
        parts.append(f"{k}={v}")
    body = section.get("body", "")
    for line in body.splitlines():
        line = line.strip()
        if not line or line.startswith(">") or _TABLE_SEP_RE.match(line):
            continue
        parts.append(line)
    return " ".join(parts)


# ---------------------------------------------------------------------------
# 特化解析器：针对特定文件提取更细粒度的记录
# ---------------------------------------------------------------------------

def _parse_personnel_records(text: str, source_file: str) -> List[Dict[str, Any]]:
    """从 company_personnel.md 逐人解析出记录。"""
    records = []
    sections = _parse_md_sections(text, source_file)
    for sec in sections:
        heading = sec.get("heading", "")
        fields = sec.get("fields", {})
        # 识别人员 section: heading 包含 "3.N 姓名"
        if re.match(r"^3\.\d+\s+", heading) and "role" in fields:
            name = re.sub(r"^3\.\d+\s+", "", heading).strip()
            # 也去掉 "--- 以下..." 之类
            if name.startswith("---"):
                continue
            person = {
                "record_type": "person",
                "source_file": source_file,
                "name": name,
                "fields": fields,
                "search_text": _person_search_text(name, fields),
            }
            records.append(person)
    return records


def _person_search_text(name: str, fields: dict) -> str:
    parts = [name]
    for k, v in fields.items():
        parts.append(v)
    return " ".join(parts)


def _parse_team_roster(text: str, source_file: str) -> List[Dict[str, Any]]:
    """从 TEAM_ROSTER.md 的表格行解析出人员记录。"""
    records = []
    lines = text.splitlines()
    for line in lines:
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.split("|")]
        cells = [c for c in cells if c]
        if len(cells) < 7:
            continue
        # 跳过表头行和分隔行
        if cells[0] in ("序号",) or _TABLE_SEP_RE.match(line):
            continue
        try:
            int(cells[0])
        except ValueError:
            continue
        name = cells[1]
        records.append({
            "record_type": "person_roster",
            "source_file": source_file,
            "name": name,
            "fields": {
                "seq": cells[0],
                "role": cells[2],
                "education": cells[3],
                "work_years": cells[4],
                "eval_years": cells[5],
                "certificates": cells[6],
                "note": cells[7] if len(cells) > 7 else "",
            },
            "search_text": " ".join([name] + cells[2:]),
        })
    return records


def _parse_performance_records(text: str, source_file: str) -> List[Dict[str, Any]]:
    """从 PERFORMANCE_RECORDS.md 的表格行解析业绩记录。"""
    records = []
    lines = text.splitlines()
    current_category = ""
    for line in lines:
        line_s = line.strip()
        m = _HEADING_RE.match(line_s)
        if m:
            current_category = m.group(2).strip()
            continue
        if not line_s.startswith("|"):
            continue
        cells = [c.strip() for c in line_s.split("|")]
        cells = [c for c in cells if c]
        if len(cells) < 4:
            continue
        if cells[0] in ("序号",) or _TABLE_SEP_RE.match(line_s):
            continue
        try:
            int(cells[0])
        except ValueError:
            continue
        records.append({
            "record_type": "performance",
            "source_file": source_file,
            "category": current_category,
            "fields": {
                "seq": cells[0],
                "client": cells[1],
                "agreement": cells[2],
                "sign_date": cells[3],
                "contact": cells[4] if len(cells) > 4 else "",
                "industry": cells[5] if len(cells) > 5 else "",
                "level": cells[6] if len(cells) > 6 else "",
                "service_content": cells[7] if len(cells) > 7 else "",
            },
            "search_text": " ".join([current_category] + cells[1:]),
        })
    return records


def _parse_financials(text: str, source_file: str) -> List[Dict[str, Any]]:
    """从 company_financials.md 按年份解析财务记录。"""
    records = []
    sections = _parse_md_sections(text, source_file)
    for sec in sections:
        heading = sec.get("heading", "")
        fields = sec.get("fields", {})
        # 识别年份 section
        year_match = re.search(r"(20\d{2})年", heading)
        if year_match and fields:
            year = year_match.group(1)
            records.append({
                "record_type": "financial_year",
                "source_file": source_file,
                "year": year,
                "heading": heading,
                "fields": fields,
                "search_text": f"{year} 财务 " + " ".join(
                    f"{k}={v}" for k, v in fields.items()
                ),
            })
    return records


def _parse_branches(text: str, source_file: str) -> List[Dict[str, Any]]:
    """从 company_branches.md 的表格行解析分支机构。"""
    records = []
    lines = text.splitlines()
    for line in lines:
        line_s = line.strip()
        if not line_s.startswith("|"):
            continue
        cells = [c.strip() for c in line_s.split("|")]
        cells = [c for c in cells if c]
        if len(cells) < 4:
            continue
        if cells[0] in ("序号",) or _TABLE_SEP_RE.match(line_s):
            continue
        try:
            int(cells[0].split("-")[0])
        except ValueError:
            continue
        records.append({
            "record_type": "branch",
            "source_file": source_file,
            "name": cells[1],
            "fields": {
                "seq": cells[0],
                "region": cells[1],
                "address": cells[2],
                "manager": cells[3],
                "tech_staff": cells[4] if len(cells) > 4 else "",
                "biz_staff": cells[5] if len(cells) > 5 else "",
            },
            "search_text": " ".join(["分支机构"] + cells[1:]),
        })
    return records


def _parse_cert_registry(text: str, source_file: str) -> List[Dict[str, Any]]:
    """从 CERT_REGISTRY.md 的表格行解析证书注册信息。"""
    records = []
    lines = text.splitlines()
    current_section = ""
    for line in lines:
        line_s = line.strip()
        m = _HEADING_RE.match(line_s)
        if m:
            current_section = m.group(2).strip()
            continue
        if not line_s.startswith("|"):
            continue
        cells = [c.strip() for c in line_s.split("|")]
        cells = [c for c in cells if c]
        if len(cells) < 4:
            continue
        if _TABLE_SEP_RE.match(line_s):
            continue
        # 跳过表头
        if cells[0] in ("证书类型", "姓名", "紧急程度"):
            continue
        records.append({
            "record_type": "certificate",
            "source_file": source_file,
            "section": current_section,
            "fields": dict(zip(
                [f"col{i}" for i in range(len(cells))],
                cells,
            )),
            "search_text": " ".join([current_section] + cells),
        })
    return records


# ---------------------------------------------------------------------------
# 主构建逻辑
# ---------------------------------------------------------------------------

# 文件 → 特化解析器映射
SPECIALIZED_PARSERS = {
    "company_personnel.md": _parse_personnel_records,
    "TEAM_ROSTER.md": _parse_team_roster,
    "PERFORMANCE_RECORDS.md": _parse_performance_records,
    "company_financials.md": _parse_financials,
    "company_branches.md": _parse_branches,
    "CERT_REGISTRY.md": _parse_cert_registry,
}

# 跳过的文件（索引自身、规范文档等）
SKIP_FILES = {
    "00_机器优先索引.md",
    "00_总索引_给标书智能体.md",
    "COMPANY_INFO.md",  # 旧版汇总，仅交叉核对用
}


def _record_id(rec: Dict[str, Any]) -> str:
    """为每条记录生成稳定 ID。"""
    raw = json.dumps(rec, ensure_ascii=False, sort_keys=True)
    return hashlib.md5(raw.encode()).hexdigest()[:12]


def build_registry(core_info_root: Path) -> List[Dict[str, Any]]:
    """扫描 core_info_root 下所有 md 文件，生成记录列表。"""
    all_records: List[Dict[str, Any]] = []

    md_files = sorted(core_info_root.glob("*.md"))
    for md_path in md_files:
        fname = md_path.name
        if fname in SKIP_FILES:
            continue

        text = md_path.read_text(encoding="utf-8")
        rel_path = fname

        # 1. 特化解析器 —— 提取细粒度记录
        if fname in SPECIALIZED_PARSERS:
            specialized = SPECIALIZED_PARSERS[fname](text, rel_path)
            all_records.extend(specialized)

        # 2. 通用 section 解析 —— 提取每个 heading 段落
        sections = _parse_md_sections(text, rel_path)
        for sec in sections:
            # 跳过空段、纯规则段
            if not sec.get("fields") and len(sec.get("body", "")) < 20:
                continue
            sec["record_type"] = "section"
            all_records.append(sec)

    # 分配 ID
    for rec in all_records:
        rec["record_id"] = _record_id(rec)

    return all_records


def main():
    parser = argparse.ArgumentParser(
        description="构建文字素材索引 text_registry.jsonl"
    )
    parser.add_argument("--manifest", default="")
    parser.add_argument("--root", default="")
    parser.add_argument("--data-root", dest="data_root", default="")
    args = parser.parse_args()

    resolved = resolve_paths(
        manifest_path=args.manifest or None,
        library_root=args.root or None,
        data_root=args.data_root or None,
    )
    core_info_root = resolved.core_info_root
    indexes_root = resolved.indexes_root

    print(f"[build_text_registry] 扫描: {core_info_root}")
    records = build_registry(core_info_root)

    indexes_root.mkdir(parents=True, exist_ok=True)
    out_path = indexes_root / "text_registry.jsonl"
    with out_path.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # 统计
    by_type: Dict[str, int] = {}
    for rec in records:
        rt = rec.get("record_type", "unknown")
        by_type[rt] = by_type.get(rt, 0) + 1

    print(f"[build_text_registry] 产出: {out_path}")
    print(f"[build_text_registry] 记录总数: {len(records)}")
    for rt, cnt in sorted(by_type.items()):
        print(f"  - {rt}: {cnt}")


if __name__ == "__main__":
    main()
