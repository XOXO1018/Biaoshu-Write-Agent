#!/usr/bin/env python3
"""扫描 11_人员简历及证书/ 目录，按人名子目录遍历证书文件，生成 personnel_cert_registry.jsonl。"""
import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List

from path_resolver import resolve_paths

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
EXCLUDE_KEYWORDS = {"劳动合同", "身份证", "社保缴费", "社保记录"}
ASSOCIATION_PATTERN = re.compile(r"协会查验截图")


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


def sha1_text(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def build_image_id_index(registry_path: Path) -> Dict[str, str]:
    index = {}
    for row in load_jsonl(registry_path):
        rel = row.get("library_relative_path") or row.get("relative_path") or ""
        if rel:
            index[rel.replace("\\", "/")] = row["image_id"]
    return index


def is_certificate_file(filename: str) -> bool:
    for kw in EXCLUDE_KEYWORDS:
        if kw in filename:
            return False
    return True


def is_association_screenshot(filename: str) -> bool:
    return bool(ASSOCIATION_PATTERN.search(filename))


def infer_cert_type_from_filename(person_name: str, filename: str) -> str:
    stem = Path(filename).stem
    name = stem.replace(f"{person_name}_", "", 1)
    name = re.sub(r"_\d+$", "", name)
    if is_association_screenshot(filename):
        name = re.sub(r"协会查验截图_?", "", name)
        return f"协会查验截图_{name}" if name else "协会查验截图"
    return name


def scan_personnel_certs(library_root: Path, image_id_index: Dict[str, str]) -> List[Dict[str, Any]]:
    personnel_dir = library_root / "11_人员简历及证书"
    if not personnel_dir.exists():
        return []
    records = []
    seq = 0
    for person_dir in sorted(personnel_dir.iterdir()):
        if not person_dir.is_dir():
            continue
        person_name = person_dir.name
        images = sorted(
            f for f in person_dir.iterdir()
            if f.suffix.lower() in IMAGE_EXTS and is_certificate_file(f.name)
        )
        for img in images:
            seq += 1
            rel_path = img.relative_to(library_root).as_posix()
            iid = image_id_index.get(rel_path, sha1_text(rel_path)[:16])
            records.append({
                "cert_id": f"cert_{seq:03d}",
                "person_name": person_name,
                "cert_type": infer_cert_type_from_filename(person_name, img.name),
                "is_association_screenshot": is_association_screenshot(img.name),
                "certificate_number": "",
                "issuer": "",
                "valid_to": "",
                "years_of_experience": None,
                "image_id": iid,
                "image_name": img.name,
                "source_dir": person_dir.relative_to(library_root).as_posix(),
                "field_status": "needs_review",
                "reviewed": False,
                "llm_confidence": 0.0,
            })
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description="构建人员证书 registry")
    parser.add_argument("--manifest", default="")
    parser.add_argument("--root", default="")
    parser.add_argument("--data-root", dest="data_root", default="")
    args = parser.parse_args()

    resolved = resolve_paths(
        manifest_path=args.manifest or None,
        library_root=args.root or None,
        data_root=args.data_root or None,
    )
    image_registry_path = resolved.indexes_root / "image_registry.jsonl"
    output_path = resolved.indexes_root / "personnel_cert_registry.jsonl"

    image_id_index = build_image_id_index(image_registry_path)
    records = scan_personnel_certs(resolved.library_root, image_id_index)
    write_jsonl(output_path, records)

    persons = set(r["person_name"] for r in records)
    print(json.dumps({
        "output": str(output_path),
        "cert_count": len(records),
        "person_count": len(persons),
        "persons": sorted(persons),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
