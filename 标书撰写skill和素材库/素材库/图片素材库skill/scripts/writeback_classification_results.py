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


def should_write_classification(reviewed: Dict[str, Any]) -> bool:
    if bool(reviewed.get("manual_check_required")):
        return False
    confidence = float(reviewed.get("llm_confidence", 0) or 0)
    if confidence < 0.9:
        return False
    if not reviewed.get("llm_category") and not reviewed.get("llm_usage_type") and not reviewed.get("llm_subject_name"):
        return False
    return True


def merge_final_classification(base: Dict[str, Any], reviewed: Dict[str, Any]) -> Dict[str, Any]:
    if not should_write_classification(reviewed):
        return base

    base["final_category"] = str(reviewed.get("llm_category", base.get("final_category", base.get("category", ""))) or base.get("final_category", base.get("category", "")))
    base["final_usage_type"] = str(reviewed.get("llm_usage_type", base.get("final_usage_type", base.get("usage_type", ""))) or base.get("final_usage_type", base.get("usage_type", "")))
    base["final_sub_category"] = str(reviewed.get("llm_sub_category", base.get("final_sub_category", base.get("sub_category", ""))) or base.get("final_sub_category", base.get("sub_category", "")))
    base["final_subject_name"] = str(reviewed.get("llm_subject_name", base.get("final_subject_name", base.get("subject_name", ""))) or base.get("final_subject_name", base.get("subject_name", "")))
    base["final_doc_type"] = str(reviewed.get("llm_doc_type", base.get("final_doc_type", base.get("doc_type", ""))) or base.get("final_doc_type", base.get("doc_type", "")))
    base["final_recommended"] = bool(reviewed.get("llm_recommended", base.get("final_recommended", base.get("recommended", False))))
    base["classification_status"] = "llm_adjudicated"
    base["classification_source"] = "llm"
    base["classification_confidence"] = float(reviewed.get("llm_confidence", base.get("classification_confidence", 0.95)) or 0)
    base["classification_manual_check_required"] = bool(reviewed.get("manual_check_required"))
    if reviewed.get("llm_version_tag"):
        base["llm_version_tag"] = reviewed.get("llm_version_tag")
    base["needs_classification_review"] = False
    return base


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="")
    parser.add_argument("--root", default="")
    parser.add_argument("--data-root", dest="data_root", default="")
    parser.add_argument("--batch-dir", default="")
    parser.add_argument("--results", default="")
    args = parser.parse_args()

    resolved = resolve_paths(
        manifest_path=args.manifest or None,
        library_root=args.root or None,
        data_root=args.data_root or None,
    )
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
        before = json.dumps({
            "final_category": row.get("final_category"),
            "final_usage_type": row.get("final_usage_type"),
            "final_sub_category": row.get("final_sub_category"),
            "final_subject_name": row.get("final_subject_name"),
            "final_doc_type": row.get("final_doc_type"),
            "final_recommended": row.get("final_recommended"),
            "classification_status": row.get("classification_status"),
            "classification_source": row.get("classification_source"),
            "classification_confidence": row.get("classification_confidence"),
            "llm_version_tag": row.get("llm_version_tag"),
        }, ensure_ascii=False, sort_keys=True)
        merge_final_classification(row, reviewed)
        after = json.dumps({
            "final_category": row.get("final_category"),
            "final_usage_type": row.get("final_usage_type"),
            "final_sub_category": row.get("final_sub_category"),
            "final_subject_name": row.get("final_subject_name"),
            "final_doc_type": row.get("final_doc_type"),
            "final_recommended": row.get("final_recommended"),
            "classification_status": row.get("classification_status"),
            "classification_source": row.get("classification_source"),
            "classification_confidence": row.get("classification_confidence"),
            "llm_version_tag": row.get("llm_version_tag"),
        }, ensure_ascii=False, sort_keys=True)
        if before != after:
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
