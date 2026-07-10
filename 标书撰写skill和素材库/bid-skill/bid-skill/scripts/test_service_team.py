"""单独测试 service_team builder。

从 tender_parsed.json 重建 TemplateBlock，找到 service_team block，
构造 roster 数据，调用 ServiceTeamBuilder.build()，输出 fill_actions。
"""
from __future__ import annotations

import _path_setup  # noqa: F401

import json
import sys
from pathlib import Path

from app.generation.template_builder import TemplateBuilder
from app.generation.builders.service_team_builder import ServiceTeamBuilder

sys.stdout.reconfigure(encoding="utf-8")

OUTPUT_DIR = Path(__file__).resolve().parent.parent.parent / "output"
PARSED_PATH = OUTPUT_DIR / "tender_parsed.json"
TS_PATH = OUTPUT_DIR / "template_structure.json"


def load_template_structure():
    if TS_PATH.exists():
        return json.loads(TS_PATH.read_text(encoding="utf-8"))
    return json.loads(PARSED_PATH.read_text(encoding="utf-8"))


def find_service_team_block(blocks):
    """找到 doc_type == service_team 的 block（选正文区，即段落数最多的那个）。"""
    candidates = [b for b in blocks if b.metadata.get("doc_type") == "service_team"]
    if not candidates:
        return None
    # 选段落数最多的（正文区 > 目录区）
    return max(candidates, key=lambda b: len(b.metadata.get("paragraphs", [])))


def build_roster():
    """从 TEAM_ROSTER.md 构造 roster 数据（取前 10 人用于测试）。"""
    roster_path = Path(__file__).resolve().parent.parent.parent / "素材库" / "00_公司核心信息" / "TEAM_ROSTER.md"
    base_dir = Path(__file__).resolve().parent.parent.parent / "素材库" / "11_人员简历及证书"

    # 示例花名册数据（实际使用时从 TEAM_ROSTER.md 读取）
    members = [
        {"name": "张三",   "role": "团队负责人", "education": "本科",     "years": "15年", "certs": "房地产估价师、土地估价师", "age": "45"},
        {"name": "李四",   "role": "专职估价师", "education": "本科学士", "years": "10年", "certs": "房地产估价师、土地估价师", "age": "38"},
        {"name": "王五",   "role": "专职估价师", "education": "本科学士", "years": "8年",  "certs": "房地产估价师", "age": "35"},
    ]

    # 为每人收集证书和社保图片
    for m in members:
        person_dir = base_dir / m["name"]
        images = []
        if person_dir.exists():
            for f in sorted(person_dir.iterdir()):
                fname = f.name.lower()
                if f.is_file() and ("证书" in fname or "社保" in fname or "查验" in fname):
                    images.append(str(f))
        m["images"] = images

    return members


def main():
    print("=" * 60)
    print("服务团队 Builder 单独测试")
    print("=" * 60)

    # 1. 加载 template_structure 并重建 blocks
    ts = load_template_structure()
    blocks = TemplateBuilder().build(
        ts.get("template_outline", []),
        ts.get("anchor_candidates", []),
        ts.get("template_paragraphs", []),
        ts.get("template_tables", []),
        ts.get("template_blocks", []),
    )
    print(f"\n重建 blocks: {len(blocks)} 个")

    # 2. 找 service_team block
    st_block = find_service_team_block(blocks)
    if not st_block:
        print("\n[错误] 未找到 doc_type=service_team 的 block！")
        print("所有 block 的 doc_type:")
        for b in blocks:
            dt = b.metadata.get("doc_type", "N/A")
            print(f"  {b.block_id}: doc_type={dt}, title={b.title[:50]}")
        sys.exit(1)

    print(f"\n找到 service_team block:")
    print(f"  block_id: {st_block.block_id}")
    print(f"  title: {st_block.title}")
    paras = st_block.metadata.get("paragraphs", [])
    tables = st_block.metadata.get("tables", [])
    print(f"  paragraphs: {len(paras)}")
    print(f"  tables: {len(tables)}")
    for t in tables:
        rows = t.get("rows", [])
        print(f"    table_index={t.get('table_index')}, rows={len(rows)}")
        if rows:
            print(f"    header: {[str(c)[:20] for c in rows[0]]}")

    # 3. 构造 roster
    roster = build_roster()
    print(f"\n构造 roster: {len(roster)} 人")
    for m in roster:
        print(f"  {m['name']}: {m['role']}, {m['certs']}, images={len(m.get('images', []))}")

    # 4. 构造 context 并调用 builder
    block_dict = {
        "block_id": st_block.block_id,
        "title": st_block.title,
        "metadata": st_block.metadata,
    }

    # 找到人员表格的 table_index（从全局 template_tables 中查找）
    all_tables = ts.get("template_tables", [])
    team_table_index = None
    for t in all_tables:
        rows = t.get("rows", [])
        if rows:
            header = " ".join(str(c) for c in rows[0])
            if "姓" in header and ("资" in header or "工作经验" in header):
                team_table_index = t.get("table_index")
                print(f"\n从全局 template_tables 找到人员表格 table_index={team_table_index}")
                print(f"  header: {[str(c)[:20] for c in rows[0]]}")
                print(f"  rows: {len(rows)}")
                break

    if team_table_index is None:
        print("\n[警告] 未在 template_tables 中找到人员表格！")

    # 找签章和日期段落
    stamp_idx = None
    date_idx = None
    for p in paras:
        raw = (p.get("raw_text") or "").strip()
        pidx = p.get("paragraph_index")
        if raw.startswith("投标人电子印章"):
            stamp_idx = pidx
            print(f"  签章段落: paragraph_index={pidx}, text={raw[:40]}")
        if raw.startswith("日期") and raw.endswith("："):
            date_idx = pidx
            print(f"  日期段落: paragraph_index={pidx}, text={raw[:40]}")

    # 找图片锚点（与 builder fallback 逻辑一致：短文本 + 关键字）
    proof_anchors = []
    for p in paras:
        raw = (p.get("raw_text") or "").strip()
        if len(raw) < 40 and any(kw in raw for kw in ["资质文件", "资质证明", "证书", "人员资质", "证明材料"]):
            proof_anchors.append(p.get("paragraph_index"))
            print(f"  图片锚点: paragraph_index={p.get('paragraph_index')}, text={raw[:40]}")

    service_team_config = {
        "roster": roster,
    }
    if team_table_index is not None:
        service_team_config["table_index"] = team_table_index
    if stamp_idx is not None:
        service_team_config["stamp_paragraph_index"] = stamp_idx
    if date_idx is not None:
        service_team_config["date_paragraph_index"] = date_idx
    if proof_anchors:
        service_team_config["proof_anchor_indexes"] = proof_anchors

    context = {
        "service_team": service_team_config,
        "basic_info": {
            "sign_date": {
                "display_default": "2026年2月17日",
            },
        },
        "template_tables": ts.get("template_tables", []),
    }

    mapped_fields = {
        "company_name": "XX土地房地产资产评估咨询有限公司",
    }

    builder = ServiceTeamBuilder()
    print("\n调用 ServiceTeamBuilder.build()...")
    result = builder.build(
        block=block_dict,
        mapped_fields=mapped_fields,
        field_packs={},
        context=context,
    )

    # 5. 输出结果
    print(f"\n{'=' * 60}")
    print("Builder 产出结果")
    print(f"{'=' * 60}")
    print(f"  doc_type: {result.doc_type}")
    print(f"  writer_type: {result.writer_type}")
    print(f"  covered_fields: {result.covered_fields}")
    print(f"  metadata: {json.dumps(result.metadata, ensure_ascii=False)}")

    rp = result.render_plan
    para_actions = rp.get("paragraph_actions", [])
    table_actions = rp.get("table_actions", [])
    image_insertions = rp.get("image_insertions", [])

    print(f"\n  paragraph_actions: {len(para_actions)}")
    for a in para_actions:
        print(f"    [{a['field_name']}] value={a['value'][:60]}  status={a['status']}")

    print(f"\n  table_actions: {len(table_actions)}")
    for a in table_actions[:20]:
        print(f"    [{a['field_name']}] value={a['value'][:40]}  cell=({a['metadata']['row_index']},{a['metadata']['col_index']})")
    if len(table_actions) > 20:
        print(f"    ... 共 {len(table_actions)} 个")

    print(f"\n  image_insertions: {len(image_insertions)}")
    for a in image_insertions[:10]:
        print(f"    [{a['field_name']}] path={Path(a['value']).name}  status={a['status']}")
    if len(image_insertions) > 10:
        print(f"    ... 共 {len(image_insertions)} 个")

    # 6. 保存完整结果
    output_path = OUTPUT_DIR / "test_service_team_result.json"
    from dataclasses import asdict
    output_path.write_text(
        json.dumps(asdict(result), ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\n完整结果已保存: {output_path}")

    # 7. 质量检查
    print(f"\n{'=' * 60}")
    print("质量检查")
    print(f"{'=' * 60}")
    issues = []
    if not para_actions:
        issues.append("签章/日期 paragraph_actions 为空")
    if not table_actions:
        issues.append("人员表格 table_actions 为空")
    if not image_insertions:
        issues.append("图片插入 image_insertions 为空（可能是图片路径不存在）")

    # 检查占位符
    placeholder_count = sum(1 for a in table_actions if "待" in a.get("value", ""))
    if placeholder_count:
        issues.append(f"表格中有 {placeholder_count} 个占位符值")

    # 检查签章
    stamp_found = any("company_name" in a.get("field_name", "") for a in para_actions)
    date_found = any("service_date" in a.get("field_name", "") for a in para_actions)
    if not stamp_found:
        issues.append("未找到签章 action")
    if not date_found:
        issues.append("未找到日期 action")

    if issues:
        print("  发现问题:")
        for issue in issues:
            print(f"    - {issue}")
    else:
        print("  所有检查通过")


if __name__ == "__main__":
    main()
