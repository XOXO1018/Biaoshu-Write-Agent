#!/usr/bin/env python3
"""按 client/service_type/date/tier/bank_category/bank_level 搜索 contract_registry.jsonl。"""
import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

from path_resolver import resolve_paths


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not path.exists():
        return rows
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def matches(record: Dict[str, Any], *, client: str, service_type: str,
            standard_service_type: str, tier: str,
            bank_category: str, bank_level: str,
            date_from: str, date_to: str, confirmed_only: bool) -> bool:
    if confirmed_only and record.get("field_status") != "confirmed":
        return False
    if client and client.lower() not in (record.get("client") or "").lower():
        return False
    # service_type：优先用 standard_service_type 精确匹配，降级到原始 service_type 子串匹配
    if standard_service_type:
        rec_sst = record.get("standard_service_type") or ""
        if standard_service_type != rec_sst:
            return False
    elif service_type:
        if service_type not in (record.get("service_type") or ""):
            return False
    if tier and tier not in (record.get("client_tier") or ""):
        return False
    # bank_category：支持逗号分隔多值（如 "六大行,股份制银行"）
    if bank_category:
        cats = [c.strip() for c in bank_category.split(",")]
        rec_cat = record.get("bank_category") or ""
        if rec_cat not in cats:
            return False
    # bank_level：支持逗号分隔多值（如 "总行级,省分行级"）
    if bank_level:
        levels = [lv.strip() for lv in bank_level.split(",")]
        rec_lv = record.get("bank_level") or ""
        if rec_lv not in levels:
            return False
    contract_date = record.get("contract_date") or ""
    if date_from and contract_date and contract_date < date_from:
        return False
    if date_to and contract_date and contract_date > date_to:
        return False
    return True


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}


def resolve_image_paths(record: Dict[str, Any], library_root: Path) -> List[str]:
    """从 record.source_dir 直接扫描合同图片，返回 resolved_path 列表。

    不依赖 image_ids 关联（因为 contract_registry 和 image_registry 的 id
    可能不同步），直接读文件系统确保路径准确。
    """
    source_dir = record.get("source_dir", "")
    if not source_dir:
        return []
    full_dir = library_root / Path(source_dir.replace("\\", "/"))
    if not full_dir.exists():
        return []
    paths = []
    for f in sorted(full_dir.iterdir()):
        if f.suffix.lower() in IMAGE_EXTS:
            paths.append(str(f))
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description="搜索业绩合同 registry")
    parser.add_argument("--manifest", default="")
    parser.add_argument("--root", default="")
    parser.add_argument("--data-root", dest="data_root", default="")
    parser.add_argument("--client", default="", help="按甲方名称模糊搜索")
    parser.add_argument("--service-type", default="", help="按原始服务类型过滤（子串匹配）")
    parser.add_argument("--standard-service-type", default="", dest="standard_service_type",
                        help="按标准化服务类型精确过滤（房地产评估服务/土地评估服务/...）")
    parser.add_argument("--tier", default="", help="按目录层级过滤 (A/B/C/...)")
    parser.add_argument("--bank-category", default="", dest="bank_category",
                        help="按银行分类过滤，逗号分隔多值 (六大行,股份制银行,农商行,...)")
    parser.add_argument("--bank-level", default="", dest="bank_level",
                        help="按银行层级过滤，逗号分隔多值 (总行级,省分行级,地市行级)")
    parser.add_argument("--date-from", default="", help="合同日期起始 (YYYY-MM-DD)")
    parser.add_argument("--date-to", default="", help="合同日期截止 (YYYY-MM-DD)")
    parser.add_argument("--confirmed-only", action="store_true", help="只返回已确认的记录")
    parser.add_argument("--with-images", action="store_true", dest="with_images",
                        help="在结果中返回每个合同图片的 resolved_path 列表")
    parser.add_argument("--sort-by", default="", dest="sort_by",
                        choices=["", "date", "date_desc", "tier", "page_count"],
                        help="排序方式")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()

    resolved = resolve_paths(
        manifest_path=args.manifest or None,
        library_root=args.root or None,
        data_root=args.data_root or None,
    )
    registry_path = resolved.indexes_root / "contract_registry.jsonl"
    registry = load_jsonl(registry_path)

    results = [
        r for r in registry
        if matches(r, client=args.client, service_type=args.service_type,
                   standard_service_type=args.standard_service_type,
                   tier=args.tier, bank_category=args.bank_category,
                   bank_level=args.bank_level,
                   date_from=args.date_from, date_to=args.date_to,
                   confirmed_only=args.confirmed_only)
    ]

    # 排序
    if args.sort_by == "date":
        results.sort(key=lambda r: r.get("contract_date") or "")
    elif args.sort_by == "date_desc":
        results.sort(key=lambda r: r.get("contract_date") or "", reverse=True)
    elif args.sort_by == "tier":
        results.sort(key=lambda r: r.get("client_tier") or "")
    elif args.sort_by == "page_count":
        results.sort(key=lambda r: r.get("page_count") or 0, reverse=True)

    results = results[:args.limit]

    # --with-images：从 source_dir 扫描合同图片 resolved_path
    if args.with_images:
        for r in results:
            r["resolved_image_paths"] = resolve_image_paths(r, resolved.library_root)

    output = {
        "query": {
            "client": args.client,
            "service_type": args.service_type,
            "standard_service_type": args.standard_service_type,
            "tier": args.tier,
            "bank_category": args.bank_category,
            "bank_level": args.bank_level,
            "date_from": args.date_from,
            "date_to": args.date_to,
            "confirmed_only": args.confirmed_only,
            "with_images": args.with_images,
            "sort_by": args.sort_by,
        },
        "total_in_registry": len(registry),
        "matched": len(results),
        "results": results,
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
