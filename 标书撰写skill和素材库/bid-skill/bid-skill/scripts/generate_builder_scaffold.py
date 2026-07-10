"""Builder 脚手架生成器：从能力缺口自动生成新 Builder 脚手架。

读取 capability_gaps.jsonl 中 ready_for_development 的缺口，
基于现有 Builder 模板生成脚手架代码（builder 文件 + 测试文件 + doc_type_registry 预留位）。

用法：
  # 列出所有就绪的缺口
  python scripts/generate_builder_scaffold.py list

  # 为指定缺口生成脚手架
  python scripts/generate_builder_scaffold.py generate --gap-name "special_equipment_qualification"

  # 批量生成所有就绪缺口
  python scripts/generate_builder_scaffold.py generate --all

输出：
  - app/generation/builders/{doc_type}_builder.py  # Builder 脚手架
  - tests/test_{doc_type}_builder.py                # 测试脚手架
  - doc_type_registry 中预留的注册位（需人工确认）
"""

import _path_setup  # noqa: F401 — 必须第一行

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

# 项目根目录
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent

BUILDERS_DIR = PROJECT_ROOT / "app" / "generation" / "builders"
TESTS_DIR = PROJECT_ROOT / "tests"
REGISTRY_PATH = PROJECT_ROOT / "app" / "generation" / "doc_type_registry.py"
GAPS_PATH = PROJECT_ROOT / "configs" / "capability_gaps.jsonl"
SCAFFOLD_LOG_PATH = PROJECT_ROOT / "configs" / "gap_resolution_log.jsonl"

# ── 脚手架模板 ──

BUILDER_TEMPLATE = '''"""自动生成的 Builder 脚手架 — {display_name}

Gap 来源：{gap_description}
出现次数：{count}
创建时间：{timestamp}
"""

from __future__ import annotations

from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class {class_name}Builder(BaseDocBuilder):
    """{display_name} Builder

    数据流：
      Claude 步骤5 根据招标要求准备 {doc_type} 数据
      → 写入 instruction.json.{doc_type} → build_instruction 透传
      → 本 builder 从 context["{doc_type}"] 读取 → 生成 render_plan
    """

    doc_type = "{doc_type}"
    writer_type = "{writer_type}"
    required_fields: list[str] = []
    optional_fields: list[str] = []

    def build(
        self,
        *,
        block: dict[str, Any],
        mapped_fields: dict[str, str],
        field_packs: dict[str, dict[str, Any]],
        context: dict[str, Any],
    ):
        """渲染该章节内容。

        Args:
            block: 当前模板 block 的结构化描述
            mapped_fields: 全局映射字段（company_name, bid_no 等）
            field_packs: 素材库字段聚合包
            context: 完整指令上下文

        Returns:
            包含 render_plan 的 DocBuilderResult
        """
        data = context.get("{doc_type}", {{}})
        block_id = block.get("block_id", "")

        paragraph_actions: list[dict[str, Any]] = []
        image_insertions: list[dict[str, Any]] = []

        # ── TODO: 实现渲染逻辑 ──
        # 参考 builder_reference.md 中的 Builder 开发指南
        # 1. 从 data 中提取业务数据
        # 2. 遍历 block 的 paragraphs/tables 找到目标位置
        # 3. 构造 paragraph_actions 或 table_actions
        # 4. 如需插入图片，构造 image_insertions

        # ── 示例：段落填充 ──
        paragraphs = block.get("metadata", {{}}).get("paragraphs", [])
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if not raw_text:
                # 空段落可作为插入锚点
                paragraph_actions.append({{
                    "anchor_id": f"p-{{paragraph['paragraph_index']}}",
                    "field_name": "content",
                    "value": "【待人工填充 — {display_name}】",
                    "anchor_text": "",
                    "target_type": "paragraph",
                    "status": "ready",
                    "reason": None,
                    "metadata": {{
                        "paragraph_index": paragraph["paragraph_index"],
                        "block_type": "{doc_type}",
                        "render_mode": "fill_empty_region",
                        "routes": [f"p-{{paragraph['paragraph_index']}}"],
                        "field_route_count": 1,
                    }},
                }})
                break

        covered_fields = list({{a["field_name"] for a in paragraph_actions}})
        return self.make_result(
            render_plan={{
                "paragraph_actions": paragraph_actions,
                "image_insertions": image_insertions,
                "covered_fields": covered_fields,
            }},
            covered_fields=covered_fields,
            metadata={{"block_id": block_id, "mode": "scaffold"}},
        )


# ── TODO: 实现完成后删除此注释，并在 doc_type_registry.py 中完善注册信息 ──
'''

TEST_TEMPLATE = '''"""自动生成的测试脚手架 — {display_name} Builder"""

from __future__ import annotations

import pytest
from app.generation.builders.{doc_type}_builder import {class_name}Builder


class Test{class_name}Builder:
    """{display_name} Builder 单元测试"""

    def test_instantiate(self):
        builder = {class_name}Builder()
        assert builder.doc_type == "{doc_type}"

    def test_build_empty_data(self):
        """空数据输入时不应崩溃。"""
        builder = {class_name}Builder()
        block = {{
            "block_id": "test-block",
            "metadata": {{"paragraphs": []}},
        }}
        result = builder.build(
            block=block,
            mapped_fields={{}},
            field_packs={{}},
            context={{}},
        )
        assert result is not None
        # TODO: 添加业务断言

    # TODO: 添加更多测试用例
    # def test_build_with_data(self):
    #     ...
'''


# ── 核心逻辑 ──

def _load_gaps() -> list[dict]:
    """加载就绪的缺口记录。"""
    if not GAPS_PATH.exists():
        return []
    gaps = []
    with open(GAPS_PATH, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                gap = json.loads(line)
                if gap.get("status") == "ready_for_development":
                    gaps.append(gap)
    return gaps


def _snake_case(name: str) -> str:
    """将 inferred_name 转为 snake_case。"""
    return name.lower().replace(" ", "_").replace("-", "_")


def _pascal_case(name: str) -> str:
    """将 snake_case 转为 PascalCase。"""
    return "".join(word.capitalize() for word in name.split("_"))


def _generate_display_name(doc_type: str) -> str:
    """从 doc_type 生成中文显示名。"""
    parts = doc_type.split("_")
    return "".join(parts)


def _infer_writer_type(doc_type: str, gap: dict) -> str:
    """根据缺口描述推断 writer 类型。"""
    desc = gap.get("description", "") + gap.get("suggested_action", "")
    if any(kw in desc for kw in ("表", "表格", "偏离", "响应", "汇总")):
        return "table_form"
    if any(kw in desc for kw in ("附件", "图片", "证书", "扫描")):
        return "attachment_compose"
    return "paragraph_compose"


def _generate_builder_file(gap: dict) -> Path:
    """生成 Builder 脚手架文件。"""
    inferred_name = gap.get("inferred_name", "")
    doc_type = _snake_case(inferred_name)
    display_name = gap.get("inferred_name", doc_type)
    class_name = _pascal_case(doc_type)
    writer_type = _infer_writer_type(doc_type, gap)

    content = BUILDER_TEMPLATE.format(
        doc_type=doc_type,
        display_name=display_name,
        class_name=class_name,
        writer_type=writer_type,
        gap_description=gap.get("description", ""),
        count=gap.get("count", 0),
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
    )

    file_path = BUILDERS_DIR / f"{doc_type}_builder.py"
    if file_path.exists():
        print(f"  [跳过] 文件已存在: {file_path}")
        return file_path

    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(content, encoding="utf-8")
    print(f"  [创建] Builder: {file_path}")
    return file_path


def _generate_test_file(gap: dict) -> Path:
    """生成测试脚手架文件。"""
    inferred_name = gap.get("inferred_name", "")
    doc_type = _snake_case(inferred_name)
    display_name = gap.get("inferred_name", doc_type)
    class_name = _pascal_case(doc_type)

    content = TEST_TEMPLATE.format(
        doc_type=doc_type,
        display_name=display_name,
        class_name=class_name,
    )

    file_path = TESTS_DIR / f"test_{doc_type}_builder.py"
    if file_path.exists():
        print(f"  [跳过] 测试文件已存在: {file_path}")
        return file_path

    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(content, encoding="utf-8")
    print(f"  [创建] 测试: {file_path}")
    return file_path


def _generate_registry_placeholder(gap: dict) -> str:
    """生成 doc_type_registry 预留注册位代码。"""
    inferred_name = gap.get("inferred_name", "")
    doc_type = _snake_case(inferred_name)
    class_name = _pascal_case(doc_type)
    writer_type = _infer_writer_type(doc_type, gap)

    if writer_type == "table_form":
        writer_class = "TableFormWriter"
    elif writer_type == "attachment_compose":
        writer_class = "AttachmentComposeWriter"
    else:
        writer_class = "ParagraphComposeWriter"

    return f'''        "{doc_type}": {{
            "builder": "app.generation.builders.{doc_type}_builder:{class_name}Builder",
            "writer": "app.generation.writers.{writer_type}_writer:{writer_class}",
        }},'''


def _log_action(gap: dict, action: str, files: list[str]) -> None:
    """记录操作日志。"""
    SCAFFOLD_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "inferred_name": gap.get("inferred_name", ""),
        "action": action,
        "files": files,
        "gap_status": gap.get("status", ""),
    }
    with open(SCAFFOLD_LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def list_ready_gaps() -> list[dict]:
    """列出就绪的缺口。"""
    gaps = _load_gaps()
    if not gaps:
        print("[信息] 没有 ready_for_development 的缺口")
        return gaps

    print(f"[信息] {len(gaps)} 个就绪缺口:")
    for gap in gaps:
        print(f"  - {gap.get('inferred_name')}")
        print(f"    描述: {gap.get('description', 'N/A')}")
        print(f"    出现次数: {gap.get('count', 0)}")
        print(f"    建议动作: {gap.get('suggested_action', 'N/A')}")
        print()
    return gaps


def generate_scaffold(gap_name: str | None = None, generate_all: bool = False) -> dict[str, Any]:
    """生成 Builder 脚手架。

    Args:
        gap_name: 指定缺口名称。None 时与 generate_all=True 配合使用
        generate_all: 为所有就绪缺口生成脚手架

    Returns:
        生成结果统计
    """
    all_gaps = _load_gaps()

    if generate_all:
        targets = all_gaps
    elif gap_name:
        targets = [g for g in all_gaps if g.get("inferred_name") == gap_name]
        if not targets:
            print(f"[错误] 未找到缺口: {gap_name}", file=sys.stderr)
            alt = [g.get("inferred_name") for g in all_gaps]
            if alt:
                print(f"[提示] 可用的就绪缺口: {', '.join(alt)}", file=sys.stderr)
            return {"error": f"未找到缺口: {gap_name}"}
    else:
        print("[错误] 请指定 --gap-name 或 --all", file=sys.stderr)
        return {"error": "请指定 --gap-name 或 --all"}

    results = []
    for gap in targets:
        inferred_name = gap.get("inferred_name", "")
        print(f"\n[处理] {inferred_name}")

        files = []
        try:
            builder_path = _generate_builder_file(gap)
            files.append(str(builder_path))
        except Exception as e:
            print(f"  [错误] Builder 生成失败: {e}")

        try:
            test_path = _generate_test_file(gap)
            files.append(str(test_path))
        except Exception as e:
            print(f"  [错误] 测试生成失败: {e}")

        # 生成注册位代码
        placeholder = _generate_registry_placeholder(gap)
        print(f"  [注册位] 请将以下代码添加到 doc_type_registry.py 的 _ROUTES 字典中:")
        print(placeholder)

        _log_action(gap, "scaffold_generated", files)
        results.append({
            "inferred_name": inferred_name,
            "files": files,
            "registry_placeholder": placeholder,
        })

    return {
        "generated": len(results),
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Builder 脚手架生成器：从能力缺口自动生成新 Builder 脚手架"
    )
    subparsers = parser.add_subparsers(dest="command", help="子命令")

    # list 命令
    subparsers.add_parser("list", help="列出所有就绪的缺口")

    # generate 命令
    gen_parser = subparsers.add_parser("generate", help="生成 Builder 脚手架")
    gen_parser.add_argument("--gap-name", help="指定缺口名称")
    gen_parser.add_argument("--all", action="store_true", help="为所有就绪缺口生成")

    args = parser.parse_args()

    if args.command == "list":
        list_ready_gaps()

    elif args.command == "generate":
        if not args.gap_name and not args.all:
            print("[错误] 请指定 --gap-name 或 --all", file=sys.stderr)
            return 1

        result = generate_scaffold(
            gap_name=args.gap_name,
            generate_all=args.all,
        )

        if "error" in result:
            return 1

        print(f"\n[完成] 生成了 {result['generated']} 个 Builder 脚手架")
        print()
        print("后续步骤：")
        print("  1. 将注册位代码添加到 app/generation/doc_type_registry.py 的 _ROUTES 中")
        print("  2. 实现 Builder 的 build() 方法")
        print("  3. 在 capability_manifest.py 中添加描述和适用场景")
        print("  4. 运行 tests/ 中的测试用例")

    else:
        parser.print_help()

    return 0


if __name__ == "__main__":
    sys.exit(main())
