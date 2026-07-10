#!/usr/bin/env python3
import argparse
import json
from pathlib import Path

from path_resolver import resolve_paths


def load_jsonl(path: Path):
    records = []
    if not path.exists():
        return records
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def resolve_record_path(record, library_root: Path) -> str:
    rel = record.get("library_relative_path") or record.get("relative_path") or ""
    if rel:
        return str(library_root / Path(rel.replace("\\", "/")))
    return record.get("path") or record.get("path_snapshot") or ""


def _structured_text(record):
    sf = record.get("structured_fields", {}) or {}
    parts = []
    for field in ["doc_title", "certificate_number", "issuer", "valid_to", "scope"]:
        field_obj = sf.get(field, {}) or {}
        parts.append(str(field_obj.get("value", "") or ""))
        parts.append(str(field_obj.get("field_status", "") or ""))
        parts.append(str(field_obj.get("extraction_source", "") or ""))
    return " ".join(parts)


def _structured_rank(record):
    sf = record.get("structured_fields", {}) or {}
    confirmed = sum(1 for k in ["doc_title", "certificate_number", "issuer", "valid_to", "scope"] if (sf.get(k, {}) or {}).get("field_status") == "confirmed")
    needs_review = sum(1 for k in ["doc_title", "certificate_number", "issuer", "valid_to", "scope"] if (sf.get(k, {}) or {}).get("field_status") == "needs_review")
    conflicted = sum(1 for k in ["doc_title", "certificate_number", "issuer", "valid_to", "scope"] if (sf.get(k, {}) or {}).get("field_status") == "conflicted")
    return confirmed, needs_review, conflicted


def _structured_summary(record):
    sf = record.get("structured_fields", {}) or {}
    summary = {}
    for field in ["doc_title", "certificate_number", "issuer", "valid_to", "scope"]:
        field_obj = sf.get(field, {}) or {}
        summary[field] = {
            "value": field_obj.get("value", ""),
            "field_status": field_obj.get("field_status", ""),
            "extraction_source": field_obj.get("extraction_source", ""),
        }
    return summary


def filter_record(record, *, categories=None, exclude_categories=None,
                  subject_name=None, usage_type=None, valid_after=None):
    """Pre-filter: return False to skip this record entirely."""
    if categories:
        rec_cat = record.get("final_category") or record.get("category") or ""
        if not any(c in rec_cat for c in categories):
            return False
    if exclude_categories:
        rec_cat = record.get("final_category") or record.get("category") or ""
        if any(c in rec_cat for c in exclude_categories):
            return False
    if subject_name:
        name_lower = subject_name.lower()
        rec_names = [
            (record.get("final_subject_name") or "").lower(),
            (record.get("subject_name") or "").lower(),
            (record.get("rule_subject_name") or "").lower(),
            (record.get("image_name") or "").lower(),
        ]
        if not any(name_lower in n for n in rec_names):
            return False
    if usage_type:
        ut_lower = usage_type.lower()
        rec_uts = [
            (record.get("final_usage_type") or "").lower(),
            (record.get("usage_type") or "").lower(),
            (record.get("rule_usage_type") or "").lower(),
        ]
        if not any(ut_lower in u for u in rec_uts):
            return False
    if valid_after:
        sf = record.get("structured_fields", {}) or {}
        vt = sf.get("valid_to", {}) or {}
        if vt.get("field_status") == "confirmed":
            val = vt.get("value", "")
            if val and val < valid_after:
                return False
    return True


def score_record(record, terms):
    """Return (keyword_score, bonus_score, matched_terms)."""
    hay = " ".join([
        record.get("image_name", ""),
        record.get("content", ""),
        record.get("doc_type", ""),
        _structured_text(record),
        record.get("path", ""),
        record.get("path_snapshot", ""),
        record.get("library_relative_path", ""),
        record.get("relative_path", ""),
        record.get("category", ""),
        record.get("sub_category", ""),
        record.get("subject_type", ""),
        record.get("subject_name", ""),
        record.get("usage_type", ""),
        record.get("reference_doc", ""),
        record.get("reference_section", ""),
        record.get("rule_category", ""),
        record.get("rule_usage_type", ""),
        record.get("rule_subject_name", ""),
        record.get("final_category", ""),
        record.get("final_usage_type", ""),
        record.get("final_sub_category", ""),
        record.get("final_subject_name", ""),
        record.get("classification_status", ""),
        record.get("classification_source", ""),
        record.get("llm_version_tag", ""),
        " ".join(record.get("keywords", [])),
    ]).lower()
    keyword_score = 0.0
    matched_terms = []
    for term in terms:
        if term in hay:
            keyword_score += 1.0
            matched_terms.append(term)
    bonus_score = 0.0
    if record.get("final_recommended", record.get("recommended")):
        bonus_score += 0.8
    if record.get("status") == "active":
        bonus_score += 0.4
    if record.get("content_source") == "reference_linked":
        bonus_score += 0.3
    if record.get("evidence_group_id"):
        bonus_score += 0.1
    if record.get("classification_status") == "llm_adjudicated":
        bonus_score += 0.2
    sf = record.get("structured_fields", {}) or {}
    if any((sf.get(k, {}) or {}).get("field_status") == "confirmed" for k in ["doc_title", "certificate_number", "issuer", "valid_to", "scope"]):
        bonus_score += 0.5
    return keyword_score, bonus_score, matched_terms


def score_group(group, terms):
    hay = " ".join([
        group.get("evidence_group_id", ""),
        group.get("group_type", ""),
        group.get("group_name", ""),
        group.get("subject_type", ""),
        group.get("subject_name", ""),
        group.get("usage_scene", ""),
        group.get("selection_rule", ""),
        " ".join(item.get("image_name", "") for item in group.get("items", [])),
        " ".join(item.get("role", "") for item in group.get("items", [])),
    ]).lower()
    s = 0.0
    for term in terms:
        if term in hay:
            s += 1.0
    if group.get("recommended"):
        s += 1.0
    if group.get("status") == "active":
        s += 0.5
    return s


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--query", required=True)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--mode", choices=["auto", "images", "groups"], default="auto")
    parser.add_argument("--manifest", default="")
    parser.add_argument("--root", default="")
    parser.add_argument("--data-root", dest="data_root", default="")
    # P0: category filter & min-score
    parser.add_argument("--category", action="append", default=None,
                        help="Only search within these categories (repeatable)")
    parser.add_argument("--min-score", type=float, default=0,
                        dest="min_score",
                        help="Minimum total score threshold")
    # P1: subject-name & usage-type
    parser.add_argument("--subject-name", default=None, dest="subject_name",
                        help="Filter by subject/person name")
    parser.add_argument("--usage-type", default=None, dest="usage_type",
                        help="Filter by usage_type / final_usage_type")
    # P2: valid-after & exclude-category
    parser.add_argument("--valid-after", default=None, dest="valid_after",
                        help="Filter out records with valid_to before this date (YYYY-MM-DD)")
    parser.add_argument("--exclude-category", action="append", default=None,
                        dest="exclude_category",
                        help="Exclude these categories (repeatable, mutually exclusive with --category)")
    args = parser.parse_args()

    if args.category and args.exclude_category:
        parser.error("--category and --exclude-category are mutually exclusive")

    resolved = resolve_paths(
        manifest_path=args.manifest or None,
        library_root=args.root or None,
        data_root=args.data_root or None,
    )
    registry = resolved.indexes_root / "image_registry.jsonl"
    evidence_groups = resolved.indexes_root / "evidence_groups.jsonl"

    terms = [t.strip().lower() for t in args.query.split() if t.strip()]
    records = load_jsonl(registry)
    groups = load_jsonl(evidence_groups)

    wants_group = args.mode == "groups" or any(k in args.query for k in ["一组", "整组", "正反面", "关键页", "附件", "成套"])

    output = {
        "query": args.query,
        "mode": args.mode,
        "filters": {
            "category": args.category,
            "exclude_category": args.exclude_category,
            "min_score": args.min_score,
            "subject_name": args.subject_name,
            "usage_type": args.usage_type,
            "valid_after": args.valid_after,
        },
        "library_root": str(resolved.library_root),
        "indexes_root": str(resolved.indexes_root),
        "groups": [],
        "images": [],
    }

    if args.mode in {"auto", "groups"} and wants_group:
        ranked_groups = []
        for g in groups:
            s = score_group(g, terms)
            if s > 0:
                ranked_groups.append((s, g))
        ranked_groups.sort(key=lambda x: (-x[0], x[1]["evidence_group_id"]))
        for s, g in ranked_groups[: args.limit]:
            items = []
            for item in g.get("items", []):
                item_copy = dict(item)
                item_copy["resolved_path"] = resolve_record_path(item_copy, resolved.library_root)
                items.append(item_copy)
            output["groups"].append({
                "score": s,
                "evidence_group_id": g["evidence_group_id"],
                "group_type": g["group_type"],
                "group_name": g["group_name"],
                "subject_name": g["subject_name"],
                "usage_scene": g["usage_scene"],
                "recommended": g["recommended"],
                "status": g["status"],
                "items": items,
            })

    if args.mode in {"auto", "images"}:
        ranked = []
        for r in records:
            if not filter_record(r,
                                 categories=args.category,
                                 exclude_categories=args.exclude_category,
                                 subject_name=args.subject_name,
                                 usage_type=args.usage_type,
                                 valid_after=args.valid_after):
                continue
            kw_score, bonus, matched = score_record(r, terms)
            if kw_score == 0:
                continue
            total = kw_score + bonus
            if total < args.min_score:
                continue
            ranked.append((total, kw_score, bonus, matched, r))
        ranked.sort(key=lambda x: (
            -x[0],
            -_structured_rank(x[4])[0],
            _structured_rank(x[4])[1],
            _structured_rank(x[4])[2],
            x[4].get("needs_review", False),
            x[4].get("library_relative_path", x[4].get("relative_path", ""))
        ))
        for total, kw_score, bonus, matched, r in ranked[: args.limit]:
            output["images"].append({
                "score": total,
                "keyword_match_score": kw_score,
                "bonus_score": bonus,
                "matched_terms": matched,
                "image_id": r["image_id"],
                "image_name": r["image_name"],
                "content": r["content"],
                "doc_type": r.get("doc_type", ""),
                "needs_review": r.get("needs_review", False),
                "structured_fields": r.get("structured_fields", {}),
                "structured_summary": _structured_summary(r),
                "path": r.get("path", ""),
                "path_snapshot": r.get("path_snapshot", r.get("path", "")),
                "library_relative_path": r.get("library_relative_path", r.get("relative_path", "")),
                "resolved_path": resolve_record_path(r, resolved.library_root),
                "category": r["category"],
                "sub_category": r.get("sub_category"),
                "subject_name": r.get("subject_name"),
                "usage_type": r["usage_type"],
                "reference_doc": r.get("reference_doc"),
                "evidence_group_id": r.get("evidence_group_id"),
                "recommended": r["recommended"],
                "status": r["status"],
                "rule_category": r.get("rule_category", r["category"]),
                "rule_usage_type": r.get("rule_usage_type", r["usage_type"]),
                "rule_subject_name": r.get("rule_subject_name", r.get("subject_name")),
                "final_category": r.get("final_category", r["category"]),
                "final_usage_type": r.get("final_usage_type", r["usage_type"]),
                "final_sub_category": r.get("final_sub_category", r.get("sub_category")),
                "final_subject_name": r.get("final_subject_name", r.get("subject_name")),
                "final_recommended": r.get("final_recommended", r.get("recommended")),
                "classification_status": r.get("classification_status", "rule_only"),
                "classification_source": r.get("classification_source", "rule"),
                "classification_confidence": r.get("classification_confidence", 0.95),
                "llm_version_tag": r.get("llm_version_tag", ""),
            })

    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
