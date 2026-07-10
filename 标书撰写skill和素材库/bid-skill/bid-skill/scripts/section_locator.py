"""Section 定位工具：帮助 Claude 准确定位 section_id 和段落索引

用法：
  python section_locator.py <tender_parsed.json>
  python section_locator.py <tender_parsed.json> --search "资质证书"
  python section_locator.py <tender_parsed.json> --section-id "section-525"

输出：
  - 所有 section 的列表（section_id、标题、段落范围）
  - 每个 section 包含的段落详情
  - 帮助 Claude 确定 anchor_paragraph_index

设计目标：
  解决"章节包含目录名称、标题和正文内容"的定位问题
"""
from __future__ import annotations

import _path_setup  # noqa: F401

import argparse
import json
import re
from pathlib import Path


def _load_template_paragraphs(parsed: dict, parsed_path: Path) -> list[dict]:
    sidecar_path = parsed_path.parent / "template_structure.json"
    if sidecar_path.exists():
        sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
        paras = sidecar.get("template_paragraphs", [])
        if paras:
            return paras
    template_structure = parsed.get("template_structure", {})
    paras = template_structure.get("template_paragraphs", [])
    if paras:
        return paras
    return parsed.get("template_paragraphs", [])


def _load_section_ranges(parsed: dict, parsed_path: Path) -> dict:
    sidecar_path = parsed_path.parent / "section_ranges.json"
    if sidecar_path.exists():
        return json.loads(sidecar_path.read_text(encoding="utf-8"))
    return parsed.get("section_ranges", {})


def extract_sections_from_parsed(parsed: dict, parsed_path: Path) -> list[dict]:
    """从 tender_parsed.json / sidecar 提取所有 section 信息"""
    template_paragraphs = _load_template_paragraphs(parsed, parsed_path)
    section_ranges_payload = _load_section_ranges(parsed, parsed_path)

    # 按 block_id 分组
    sections: dict[str, dict] = {}

    for para in template_paragraphs:
        block_id = para.get("block_id", "")
        if not block_id:
            continue

        if block_id not in sections:
            sections[block_id] = {
                "section_id": block_id,
                "title": para.get("raw_text", "").strip() if para.get("raw_text") else block_id,
                "paragraphs": [],
                "paragraph_indices": [],
                "doc_section": para.get("doc_section"),
            }

        sections[block_id]["paragraphs"].append({
            "paragraph_index": para.get("paragraph_index"),
            "raw_text": para.get("raw_text", "").strip(),
            "text": para.get("text", "").strip(),
        })
        sections[block_id]["paragraph_indices"].append(para.get("paragraph_index"))

    ranges_by_id = {
        item.get("section_id"): item
        for item in section_ranges_payload.get("sections", [])
        if item.get("section_id")
    }

    # 计算段落范围
    result = []
    for section_id, section_data in sections.items():
        explicit_range = ranges_by_id.get(section_id)
        if explicit_range:
            section_data["paragraph_range"] = {
                "start": explicit_range.get("start_paragraph_index"),
                "end": explicit_range.get("end_paragraph_index"),
                "count": len(section_data["paragraph_indices"]),
            }
            section_data["preferred_anchor_index"] = explicit_range.get("preferred_anchor_index")
            section_data["next_section_start_index"] = explicit_range.get("next_section_start_index")
        else:
            indices = section_data["paragraph_indices"]
            if indices:
                section_data["paragraph_range"] = {
                    "start": min(indices),
                    "end": max(indices),
                    "count": len(indices),
                }
            else:
                section_data["paragraph_range"] = {"start": None, "end": None, "count": 0}

        result.append(section_data)

    # 按段落起始索引排序
    result.sort(key=lambda x: x["paragraph_range"]["start"] if x["paragraph_range"]["start"] is not None else 999999)

    return result


def detect_section_structure(section: dict) -> dict:
    """检测 section 的结构类型

    返回：
    {
        "type": "title_only" | "title_with_content" | "directory_title_content",
        "title_paragraph_index": int,
        "content_start_index": int,
        "has_directory": bool,
    }
    """
    paragraphs = section["paragraphs"]
    if not paragraphs:
        return {"type": "empty", "has_directory": False}

    # 检测是否有目录名称（如"十三、资质证书"）
    section_title_pattern = re.compile(r"^(十[二三四五六七八九]|[二三四五六七八九十百]+十[一二三四五六七八九]?)、")

    has_directory = False
    title_paragraph_index = paragraphs[0]["paragraph_index"]
    content_start_index = None

    for i, para in enumerate(paragraphs):
        raw_text = para["raw_text"]

        # 检测目录名称
        if section_title_pattern.match(raw_text) and len(raw_text) < 40:
            has_directory = True
            title_paragraph_index = para["paragraph_index"]
            if i + 1 < len(paragraphs):
                content_start_index = paragraphs[i + 1]["paragraph_index"]
            break

    if not has_directory:
        # 没有目录名称，第一段是标题，后续是内容
        if len(paragraphs) > 1:
            content_start_index = paragraphs[1]["paragraph_index"]
            structure_type = "title_with_content"
        else:
            structure_type = "title_only"
    else:
        structure_type = "directory_title_content"

    return {
        "type": structure_type,
        "title_paragraph_index": title_paragraph_index,
        "content_start_index": content_start_index,
        "has_directory": has_directory,
    }


def print_section_summary(sections: list[dict]) -> None:
    """打印 section 摘要列表"""
    print("=" * 100)
    print("Section 摘要列表")
    print("=" * 100)
    print(f"{'Section ID':<30} {'标题':<40} {'段落范围':<15} {'段落数':<8}")
    print("-" * 100)

    for section in sections:
        section_id = section["section_id"]
        title = section["title"][:38] + ".." if len(section["title"]) > 40 else section["title"]
        para_range = section["paragraph_range"]
        range_str = f"{para_range['start']}-{para_range['end']}" if para_range["start"] is not None else "N/A"
        count = para_range["count"]

        print(f"{section_id:<30} {title:<40} {range_str:<15} {count:<8}")

    print()


def print_section_detail(section: dict, show_all_paragraphs: bool = False) -> None:
    """打印 section 详细信息"""
    print("=" * 100)
    print(f"Section 详情: {section['section_id']}")
    print("=" * 100)
    print(f"标题: {section['title']}")
    print(f"段落范围: {section['paragraph_range']['start']} - {section['paragraph_range']['end']}")
    print(f"段落数: {section['paragraph_range']['count']}")
    print(f"doc_section: {section.get('doc_section', 'N/A')}")
    print()

    # 检测结构
    structure = detect_section_structure(section)
    print(f"结构类型: {structure['type']}")
    print(f"包含目录名称: {'是' if structure['has_directory'] else '否'}")
    print(f"标题段落索引: {structure['title_paragraph_index']}")
    print(f"内容起始索引: {structure['content_start_index']}")
    print()

    # 显示段落
    print("段落列表:")
    print("-" * 100)

    paragraphs = section["paragraphs"]
    display_count = len(paragraphs) if show_all_paragraphs else min(10, len(paragraphs))

    for i, para in enumerate(paragraphs[:display_count]):
        idx = para["paragraph_index"]
        raw_text = para["raw_text"][:80] + "..." if len(para["raw_text"]) > 80 else para["raw_text"]

        # 标记特殊段落
        marker = ""
        if idx == structure["title_paragraph_index"]:
            marker = " [标题]"
        elif idx == structure["content_start_index"]:
            marker = " [内容起始]"

        print(f"  [{idx:4d}] {raw_text}{marker}")

    if len(paragraphs) > display_count:
        print(f"  ... (还有 {len(paragraphs) - display_count} 段未显示，使用 --show-all 查看全部)")

    print()

    # 给出 section_overrides 建议
    print("section_overrides 建议:")
    print("-" * 100)
    if structure["content_start_index"] is not None:
        print(f"  anchor_paragraph_index: {structure['content_start_index']}  # 内容起始位置")
    else:
        print(f"  anchor_paragraph_index: {structure['title_paragraph_index']}  # 标题位置（无内容区域）")

    if structure["has_directory"]:
        print(f"  # 注意：此 section 包含目录名称（如'十三、资质证书'），内容从 {structure['content_start_index']} 开始")

    print()


def search_sections(sections: list[dict], keyword: str) -> list[dict]:
    """搜索包含关键词的 section"""
    results = []
    for section in sections:
        if keyword in section["title"] or keyword in section["section_id"]:
            results.append(section)
            continue

        # 搜索段落内容
        for para in section["paragraphs"]:
            if keyword in para["raw_text"]:
                results.append(section)
                break

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Section 定位工具")
    parser.add_argument("parsed", help="tender_parsed.json 路径")
    parser.add_argument("--search", "-s", default=None, help="搜索关键词")
    parser.add_argument("--section-id", default=None, help="查看指定 section 的详情")
    parser.add_argument("--show-all", action="store_true", help="显示所有段落（默认只显示前10段）")
    parser.add_argument("--output", "-o", default=None, help="输出 section 列表到 JSON 文件")
    args = parser.parse_args()

    parsed_path = Path(args.parsed)
    if not parsed_path.exists():
        print(f"错误：文件不存在 {parsed_path}")
        return

    parsed = json.loads(parsed_path.read_text(encoding="utf-8"))
    sections = extract_sections_from_parsed(parsed, parsed_path)

    if args.output:
        # 输出到 JSON 文件
        output_data = {
            "total_sections": len(sections),
            "sections": [
                {
                    "section_id": s["section_id"],
                    "title": s["title"],
                    "paragraph_range": s["paragraph_range"],
                    "doc_section": s.get("doc_section"),
                    "structure": detect_section_structure(s),
                }
                for s in sections
            ],
        }
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(output_data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Section 列表已保存: {out_path}")
        return

    if args.search:
        # 搜索模式
        results = search_sections(sections, args.search)
        print(f"搜索关键词: {args.search}")
        print(f"找到 {len(results)} 个匹配的 section")
        print()

        if results:
            print_section_summary(results)

            # 显示第一个匹配的详情
            if len(results) == 1:
                print_section_detail(results[0], args.show_all)
            else:
                print(f"提示：使用 --section-id <section_id> 查看具体 section 的详情")

        return

    if args.section_id:
        # 详情模式
        target = None
        for section in sections:
            if section["section_id"] == args.section_id:
                target = section
                break

        if target:
            print_section_detail(target, args.show_all)
        else:
            print(f"错误：未找到 section_id = {args.section_id}")
            print()
            print("可用的 section_id:")
            for section in sections:
                print(f"  - {section['section_id']}")

        return

    # 默认：显示摘要列表
    print_section_summary(sections)
    print(f"总计 {len(sections)} 个 section")
    print()
    print("使用方式:")
    print("  --search <关键词>        搜索包含关键词的 section")
    print("  --section-id <id>        查看指定 section 的详情")
    print("  --show-all               显示所有段落（默认只显示前10段）")
    print("  --output <path>          输出 section 列表到 JSON 文件")


if __name__ == "__main__":
    main()
