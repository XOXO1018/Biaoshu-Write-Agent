#!/usr/bin/env python3
"""生成 capability_manifest.json

从 doc_type_registry.py 的 _ROUTES 和各 Builder 类的元数据自动生成
configs/capability_manifest.json，用于 Plan Agent 的 DocType 匹配。

用法：
    python scripts/generate_capability_manifest.py
    python scripts/generate_capability_manifest.py --output configs/capability_manifest.json
    python scripts/generate_capability_manifest.py --include-fallback
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 添加项目根目录到 sys.path
_SCRIPT_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _SCRIPT_DIR.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from app.generation.capability_manifest import (
    generate_capability_manifest,
    save_capability_manifest,
)
from app.generation.doc_type_registry import DocTypeRegistry


def main() -> int:
    parser = argparse.ArgumentParser(
        description="从 doc_type_registry 自动生成 capability_manifest.json"
    )
    parser.add_argument(
        "--output",
        "-o",
        default=str(_PROJECT_ROOT / "configs" / "capability_manifest.json"),
        help="输出文件路径（默认：configs/capability_manifest.json）",
    )
    parser.add_argument(
        "--include-fallback",
        action="store_true",
        help="包含 fallback_anchor_fill（默认排除）",
    )
    args = parser.parse_args()

    # 获取路由表
    routes = DocTypeRegistry._ROUTES
    print(f"从 doc_type_registry 读取到 {len(routes)} 个 doc_type 路由")

    # 生成 manifest
    manifest = generate_capability_manifest(
        routes=routes,
        include_fallback=args.include_fallback,
    )

    # 保存
    output_path = save_capability_manifest(manifest, args.output)
    print(f"已生成 capability_manifest.json: {output_path}")
    print(f"  - 包含 {manifest['total_count']} 个 doc_type")
    print(f"  - 分类统计：")

    # 统计各分类数量
    category_counts: dict[str, int] = {}
    for dt in manifest["doc_types"]:
        cat = dt["category"]
        category_counts[cat] = category_counts.get(cat, 0) + 1

    for cat, count in sorted(category_counts.items()):
        cat_name = manifest["categories"].get(cat, cat)
        print(f"    {cat_name}: {count}")

    # 验证
    print("\n验证结果：")
    errors = []

    # 检查每个 doc_type 是否有 description
    for dt in manifest["doc_types"]:
        if not dt.get("description"):
            errors.append(f"  {dt['doc_type']}: description 为空")

    # 检查每个 doc_type 是否有 applicable_scenarios
    for dt in manifest["doc_types"]:
        if not dt.get("applicable_scenarios"):
            errors.append(f"  {dt['doc_type']}: applicable_scenarios 为空")

    if errors:
        print("发现以下问题：")
        for error in errors:
            print(f"  - {error}")
        return 1
    else:
        print("  [OK] 所有 doc_type 的 description 非空")
        print("  [OK] 所有 doc_type 的 applicable_scenarios 非空")
        print()
        print("生成完成！")
        return 0


if __name__ == "__main__":
    sys.exit(main())
