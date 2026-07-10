#!/usr/bin/env python3
"""按 person/cert_type/valid_to 搜索 personnel_cert_registry.jsonl。"""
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


def matches(record: Dict[str, Any], person: str, cert_type: str,
            valid_after: str, confirmed_only: bool) -> bool:
    if confirmed_only and record.get("field_status") != "confirmed":
        return False
    if person and person not in (record.get("person_name") or ""):
        return False
    if cert_type and cert_type not in (record.get("cert_type") or ""):
        return False
    if valid_after:
        vt = record.get("valid_to") or ""
        if vt and vt != "无期限" and vt < valid_after:
            return False
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="搜索人员证书 registry")
    parser.add_argument("--manifest", default="")
    parser.add_argument("--root", default="")
    parser.add_argument("--data-root", dest="data_root", default="")
    parser.add_argument("--person", default="", help="按人名搜索")
    parser.add_argument("--cert-type", default="", help="按证书类型过滤")
    parser.add_argument("--valid-after", default="", help="证书在此日期后仍有效 (YYYY-MM-DD)")
    parser.add_argument("--confirmed-only", action="store_true", help="只返回已确认的记录")
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args()

    resolved = resolve_paths(
        manifest_path=args.manifest or None,
        library_root=args.root or None,
        data_root=args.data_root or None,
    )
    registry_path = resolved.indexes_root / "personnel_cert_registry.jsonl"
    registry = load_jsonl(registry_path)

    results = [
        r for r in registry
        if matches(r, args.person, args.cert_type, args.valid_after, args.confirmed_only)
    ][:args.limit]

    output = {
        "query": {
            "person": args.person, "cert_type": args.cert_type,
            "valid_after": args.valid_after, "confirmed_only": args.confirmed_only,
        },
        "total_in_registry": len(registry),
        "matched": len(results),
        "results": results,
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
