"""单独测试法定代表人授权书 builder。

用法：
  python test_authorization_letter.py

从已有的 tender_parsed.json 和 instruction.json 中提取授权书相关的 block，
单独运行 AuthorizationLetterBuilder，生成 fill_actions，然后渲染为独立的 docx。
"""
from __future__ import annotations

import _path_setup  # noqa: F401

import json
import sys
from dataclasses import asdict
from pathlib import Path

from app.generation.builders.authorization_letter_builder import AuthorizationLetterBuilder
from app.generation.content_filler import FillAction
from app.generation.minimal_docx_editor import MinimalDocxEditor
from app.generation.material_library_profile_loader import MaterialLibraryProfileLoader

# ── 配置 ──
OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output" / "run_user_20260410"
TENDER_PATH = OUTPUT_DIR / "招标文件正文.docx"

# 加载已有数据
parsed = json.loads((OUTPUT_DIR / "tender_parsed.json").read_text(encoding="utf-8"))
instruction = json.loads((OUTPUT_DIR / "instruction.json").read_text(encoding="utf-8"))
template_structure = json.loads((OUTPUT_DIR / "template_structure.json").read_text(encoding="utf-8"))

mapped_fields = instruction["mapped_fields"]
field_packs = instruction.get("field_packs", {})
basic_info = instruction.get("basic_info", {})

# 用修复后的 MaterialLibraryProfileLoader 重新加载企业数据（而非复用旧 instruction.json）
print("=== 重新加载企业数据（MaterialLibraryProfileLoader）===")
enterprise_profile = MaterialLibraryProfileLoader().load()
social_pages = enterprise_profile.get("attachments", {}).get("authorized_representative_social_security_pages", [])
print(f"  social_security_pages: {len(social_pages)} 条")
for p in social_pages:
    print(f"    {p}")

context = {
    "enterprise_profile": enterprise_profile,
    "basic_info": basic_info,
}

# ── 找到授权书的 block（section-1357 是正文区，section-1140/1356 是目录区标题） ──
# 正文区的 section-1357 包含子 blocks：section-1357, block-1364, block-1371, block-1378
# 总段落范围 1357-1385
target_block_id = "section-1357"
template_blocks = template_structure.get("template_blocks", [])
target_block = None
for b in template_blocks:
    if b.get("block_id") == target_block_id:
        target_block = b
        break

if target_block is None:
    print(f"[错误] 找不到 block_id={target_block_id}")
    sys.exit(1)

print(f"找到 block: {target_block['block_id']} - {target_block.get('title', '')}")
print(f"  段落范围: {target_block.get('paragraph_indexes', [])}")

# ── 构造 block dict（builder 需要的格式） ──
# 从 template_paragraphs 中提取该 block 内的段落
all_paragraphs = sorted(
    parsed.get("template_paragraphs", []),
    key=lambda p: p.get("paragraph_index", 0),
)

# section-1357 的段落范围是 1357-1385
start_idx = 1357
end_idx = 1385
block_paragraphs = [
    p for p in all_paragraphs
    if p.get("paragraph_index") is not None and start_idx <= p["paragraph_index"] <= end_idx
]

print(f"\n=== 授权书段落内容 ===")
for p in block_paragraphs:
    idx = p.get("paragraph_index")
    text = (p.get("raw_text") or "").strip()
    print(f"  [{idx:4d}] {text[:80]}")

# builder 需要的 block 格式
block_for_builder = {
    "block_id": target_block_id,
    "title": target_block.get("title", "法定代表人授权书"),
    "metadata": {
        "paragraphs": block_paragraphs,
    },
}

# ── 运行 builder ──
print(f"\n=== 运行 AuthorizationLetterBuilder ===")
builder = AuthorizationLetterBuilder()
result = builder.build(
    block=block_for_builder,
    mapped_fields=mapped_fields,
    field_packs=field_packs,
    context=context,
)

print(f"  doc_type: {result.doc_type}")
print(f"  writer_type: {result.writer_type}")
print(f"  covered_fields: {result.covered_fields}")

paragraph_actions = result.render_plan.get("paragraph_actions", [])
image_insertions = result.render_plan.get("image_insertions", [])

print(f"\n=== 文本 Actions ({len(paragraph_actions)} 个) ===")
for action in paragraph_actions:
    field = action.get("field_name", "")
    value = action.get("value", "")
    status = action.get("status", "")
    anchor = action.get("anchor_text", "")[:60]
    print(f"  [{status:7s}] {field}: {value[:100]}")
    print(f"           anchor: {anchor}")

print(f"\n=== 图片插入 ({len(image_insertions)} 个) ===")
for ins in image_insertions:
    field = ins.get("field_name", "")
    value = ins.get("value", "")
    status = ins.get("status", "")
    exists = Path(value).exists() if value else False
    print(f"  [{status:7s}] {field}: {Path(value).name} (存在: {exists})")

# ── 转换为 FillAction 并渲染 ──
print(f"\n=== 渲染授权书 docx ===")

# 将 paragraph_actions 和 image_insertions 合并为统一的 fill_actions
all_actions_dicts = []
for action in paragraph_actions:
    action.setdefault("target_type", "paragraph")
    action.setdefault("preserve_underline", True)
    all_actions_dicts.append(action)

for ins in image_insertions:
    ins.setdefault("target_type", "image_insertion")
    ins.setdefault("preserve_underline", False)
    all_actions_dicts.append(ins)

# 序列化为 JSON
test_output_dir = OUTPUT_DIR / "test_authorization"
test_output_dir.mkdir(parents=True, exist_ok=True)

fill_actions_data = {
    "fill_actions": all_actions_dicts,
    "block_reports": [
        {
            "block_id": target_block_id,
            "title": "法定代表人授权书",
            "doc_type": "authorization_letter",
            "strategy": "paragraph_compose",
            "implementation_available": True,
            "required_fields": result.required_fields,
            "optional_fields": result.optional_fields,
            "covered_fields": result.covered_fields,
            "action_count": len(all_actions_dicts),
            "fallback_reason": None,
        }
    ],
}

fill_actions_path = test_output_dir / "fill_actions_authorization.json"
fill_actions_path.write_text(
    json.dumps(fill_actions_data, ensure_ascii=False, indent=2),
    encoding="utf-8",
)
print(f"  fill_actions 已保存: {fill_actions_path}")
print(f"  总 action 数: {len(all_actions_dicts)}")

# 渲染
ordered_template_nodes = template_structure.get("ordered_template_nodes", [])
actions = []
for item in all_actions_dicts:
    actions.append(FillAction(
        anchor_id=item["anchor_id"],
        field_name=item["field_name"],
        value=item.get("value", ""),
        preserve_underline=item.get("preserve_underline", True),
        anchor_text=item.get("anchor_text"),
        target_type=item.get("target_type", "paragraph"),
        status=item.get("status", "pending"),
        reason=item.get("reason"),
        metadata=item.get("metadata", {}),
    ))

output_docx = test_output_dir / "authorization_letter_test_v2.docx"
editor = MinimalDocxEditor()
result_path = editor.render_from_source(
    source_doc_path=str(TENDER_PATH),
    output_path=str(output_docx),
    ordered_template_nodes=ordered_template_nodes,
    actions=actions,
)

size_kb = Path(result_path).stat().st_size / 1024
print(f"  标书已生成: {result_path} ({size_kb:.1f} KB)")
print(f"\n=== 完成 ===")
print(f"请打开 {output_docx} 检查授权书部分（第九节）的填写效果。")
