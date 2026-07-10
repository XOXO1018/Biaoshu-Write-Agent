#!/usr/bin/env python3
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


def write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def should_write_field(field_obj: Dict[str, Any], llm_confidence: float, manual_check_required: bool) -> bool:
    if manual_check_required:
        return False
    if not field_obj:
        return False
    if field_obj.get("field_status") != "confirmed":
        return False
    if llm_confidence < 0.95:
        return False
    value = str(field_obj.get("value", "") or "")
    if value in {"", "待人工确认", "待补充", "待确认"}:
        return False
    return True


def merge_structured_fields(base: Dict[str, Any], reviewed: Dict[str, Any]) -> Dict[str, Any]:
    base_fields = dict(base.get("structured_fields", {}) or {})
    reviewed_fields = reviewed.get("structured_fields", {}) or {}
    confidence = float(reviewed.get("llm_confidence", 0) or 0)
    manual = bool(reviewed.get("manual_check_required"))

    for field_name, field_obj in reviewed_fields.items():
        if not isinstance(field_obj, dict):
            continue
        if should_write_field(field_obj, confidence, manual):
            base_fields[field_name] = field_obj
    return base_fields


def merge_top_level_fields(base: Dict[str, Any], reviewed: Dict[str, Any]) -> Dict[str, Any]:
    confidence = float(reviewed.get("llm_confidence", 0) or 0)
    manual = bool(reviewed.get("manual_check_required"))
    if manual or confidence < 0.95:
        return base

    for field in ["certificate_number", "issuer", "valid_to"]:
        value = str(reviewed.get(field, "") or "")
        if value and value not in {"待人工确认", "待补充", "待确认"}:
            base[field] = value
    llm_content = str(reviewed.get("llm_content", "") or "")
    if llm_content:
        base["content"] = llm_content
    llm_subject_name = str(reviewed.get("llm_subject_name", "") or "")
    if llm_subject_name:
        base["subject_name"] = llm_subject_name
    llm_sub_category = str(reviewed.get("llm_sub_category", "") or "")
    if llm_sub_category:
        base["sub_category"] = llm_sub_category
    if reviewed.get("llm_recommended") is not None:
        base["recommended"] = bool(reviewed.get("llm_recommended"))
    return base


def writeback_typed_results(registry_path: Path, results_path: Path, registry_type: str) -> Dict[str, Any]:
    """将 typed_results.jsonl 中的 LLM 结果安全回写到对应的 typed registry。"""
    registry = load_jsonl(registry_path)
    results = load_jsonl(results_path)

    if registry_type == "contract":
        id_field = "contract_id"
    else:
        id_field = "cert_id"

    results_by_id = {r.get(id_field): r for r in results if r.get("review_status") == "reviewed"}

    updated = 0
    skipped = 0
    for row in registry:
        rid = row.get(id_field)
        result = results_by_id.get(rid)
        if not result:
            continue
        llm = result.get("llm_result", {})
        confidence = float(llm.get("llm_confidence", 0) or 0)
        manual = bool(llm.get("manual_check_required"))

        if manual or confidence < 0.95:
            skipped += 1
            continue

        changed = False
        if registry_type == "contract":
            for field in ["client", "contract_date", "amount", "service_type"]:
                value = str(llm.get(field, "") or "")
                if value and value not in {"待人工确认", "待补充", "待确认"}:
                    row[field] = value
                    changed = True
        else:
            for field in ["cert_type", "certificate_number", "issuer", "valid_to"]:
                value = str(llm.get(field, "") or "")
                if value and value not in {"待人工确认", "待补充", "待确认"}:
                    row[field] = value
                    changed = True
            yoe = llm.get("years_of_experience")
            if yoe is not None and isinstance(yoe, (int, float)):
                row["years_of_experience"] = int(yoe)
                changed = True

        if changed:
            row["field_status"] = "confirmed"
            row["reviewed"] = True
            row["llm_confidence"] = confidence
            updated += 1
        else:
            skipped += 1

    write_jsonl(registry_path, registry)
    return {
        "registry_path": str(registry_path),
        "results_path": str(results_path),
        "registry_type": registry_type,
        "reviewed_count": len(results_by_id),
        "updated_count": updated,
        "skipped_count": skipped,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="")
    parser.add_argument("--root", default="")
    parser.add_argument("--data-root", dest="data_root", default="")
    parser.add_argument("--batch-dir", default="")
    parser.add_argument("--results", default="")
    parser.add_argument("--registry-type", default="", choices=["", "contract", "personnel_cert"],
                        help="若指定，回写到对应的 typed registry 而非 image_registry")
    args = parser.parse_args()

    resolved = resolve_paths(
        manifest_path=args.manifest or None,
        library_root=args.root or None,
        data_root=args.data_root or None,
    )

    # typed registry 回写分支
    if args.registry_type:
        if args.registry_type == "contract":
            registry_path = resolved.indexes_root / "contract_registry.jsonl"
        else:
            registry_path = resolved.indexes_root / "personnel_cert_registry.jsonl"

        if args.results:
            results_path = Path(args.results)
        elif args.batch_dir:
            results_path = Path(args.batch_dir) / "typed_results.jsonl"
        else:
            raise SystemExit("typed registry 回写必须指定 --batch-dir 或 --results")

        summary = writeback_typed_results(registry_path, results_path, args.registry_type)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return

    # 原有 image_registry 回写逻辑
    registry_path = resolved.indexes_root / "image_registry.jsonl"

    if args.results:
        results_path = Path(args.results)
    elif args.batch_dir:
        results_path = Path(args.batch_dir) / "results.jsonl"
    else:
        latest_runs = sorted([p for p in resolved.runs_root.glob("*") if p.is_dir()], key=lambda p: p.name)
        if not latest_runs:
            raise SystemExit("未找到可用的 llm_review_runs 批次目录")
        results_path = latest_runs[-1] / "results.jsonl"

    registry = load_jsonl(registry_path)
    reviewed_rows = load_jsonl(results_path)
    reviewed_by_id = {row.get("image_id"): row for row in reviewed_rows if row.get("llm_review_status") == "reviewed"}

    updated = 0
    skipped = 0
    for row in registry:
        image_id = row.get("image_id")
        reviewed = reviewed_by_id.get(image_id)
        if not reviewed:
            continue
        before_fields = json.dumps(row.get("structured_fields", {}), ensure_ascii=False, sort_keys=True)
        row["structured_fields"] = merge_structured_fields(row, reviewed)
        row = merge_top_level_fields(row, reviewed)
        after_fields = json.dumps(row.get("structured_fields", {}), ensure_ascii=False, sort_keys=True)
        if before_fields != after_fields or any(k in row for k in ["certificate_number", "issuer", "valid_to"]):
            updated += 1
        else:
            skipped += 1

    write_jsonl(registry_path, registry)
    summary = {
        "registry_path": str(registry_path),
        "results_path": str(results_path),
        "reviewed_count": len(reviewed_by_id),
        "updated_count": updated,
        "skipped_count": skipped,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
