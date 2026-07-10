#!/usr/bin/env python3
"""
素材库去重检测工具

两层检测：
  1. 文件哈希 (SHA1) — 字节完全相同的副本
  2. 感知哈希 (pHash) — 视觉内容相似的图片（捕捉不同扫描、不同格式、内容微调等）

输出报告，不自动删除任何文件。

用法:
  python dedup_check.py --manifest ../manifest.json
  python dedup_check.py --manifest ../manifest.json --threshold 80
  python dedup_check.py --manifest ../manifest.json --category 07_资质证书
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image

from path_resolver import resolve_paths


# ── 感知哈希 (pHash) ──────────────────────────────────────────────

def compute_phash(image_path: Path, hash_size: int = 16) -> Optional[int]:
    """
    计算图片的感知哈希。
    使用 DCT 的简化版本：缩放 → 灰度 → 均值比较，生成 hash_size x hash_size 位哈希。
    """
    try:
        img = Image.open(image_path).convert("L").resize(
            (hash_size, hash_size), Image.LANCZOS
        )
        pixels = list(img.getdata())
        avg = sum(pixels) / len(pixels)
        bits = 0
        for px in pixels:
            bits = (bits << 1) | (1 if px >= avg else 0)
        return bits
    except Exception:
        return None


def hamming_distance(h1: int, h2: int) -> int:
    """两个哈希之间的汉明距离（不同位的个数）。"""
    return bin(h1 ^ h2).count("1")


def phash_similarity(h1: int, h2: int, hash_size: int = 16) -> float:
    """感知哈希相似度百分比。"""
    total_bits = hash_size * hash_size
    dist = hamming_distance(h1, h2)
    return round((1 - dist / total_bits) * 100, 1)


# ── 文件哈希 (SHA1) ───────────────────────────────────────────────

def file_sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ── 主逻辑 ────────────────────────────────────────────────────────

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tiff", ".tif", ".webp"}


def collect_images(library_root: Path, category: Optional[str] = None) -> List[Path]:
    """收集素材库中所有图片文件。"""
    scan_root = library_root
    if category:
        scan_root = library_root / category
        if not scan_root.exists():
            # 尝试模糊匹配
            for d in library_root.iterdir():
                if d.is_dir() and category in d.name:
                    scan_root = d
                    break
    images = []
    for p in scan_root.rglob("*"):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            # 跳过数据目录和 skill 目录
            rel = str(p.relative_to(library_root))
            if rel.startswith("图片素材库") or rel.startswith("__"):
                continue
            images.append(p)
    return sorted(images)


def run_dedup(
    library_root: Path,
    category: Optional[str] = None,
    similarity_threshold: float = 80.0,
) -> Dict:
    images = collect_images(library_root, category)
    total = len(images)
    print(f"[INFO] 扫描到 {total} 个图片文件")

    # ── 第一层：文件哈希 ──
    print("[INFO] 第一层：计算文件哈希...")
    sha1_map: Dict[str, List[Path]] = defaultdict(list)
    for i, img in enumerate(images):
        if (i + 1) % 200 == 0:
            print(f"  哈希进度: {i + 1}/{total}")
        sha1_map[file_sha1(img)].append(img)

    exact_dupes = {h: paths for h, paths in sha1_map.items() if len(paths) > 1}
    print(f"[INFO] 第一层完成：发现 {len(exact_dupes)} 组完全相同的文件")

    # ── 第二层：感知哈希 ──
    print("[INFO] 第二层：计算感知哈希...")
    phash_data: List[Tuple[Path, int]] = []
    failed = 0
    for i, img in enumerate(images):
        if (i + 1) % 200 == 0:
            print(f"  感知哈希进度: {i + 1}/{total}")
        h = compute_phash(img)
        if h is not None:
            phash_data.append((img, h))
        else:
            failed += 1

    if failed:
        print(f"[WARN] {failed} 个文件无法计算感知哈希（可能损坏）")

    # 两两比较（大库时可以优化，当前规模够用）
    print(f"[INFO] 比较 {len(phash_data)} 个文件的视觉相似度...")
    similar_pairs: List[Dict] = []
    n = len(phash_data)

    # 先建一个精确重复的路径集合，避免重复报告
    exact_dupe_sets = []
    for paths in exact_dupes.values():
        exact_dupe_sets.append(set(str(p) for p in paths))

    def is_exact_dupe_pair(p1: Path, p2: Path) -> bool:
        s1, s2 = str(p1), str(p2)
        return any(s1 in s and s2 in s for s in exact_dupe_sets)

    checked = 0
    total_pairs = n * (n - 1) // 2
    report_interval = max(total_pairs // 10, 1)

    for i in range(n):
        for j in range(i + 1, n):
            checked += 1
            if checked % report_interval == 0:
                print(f"  比较进度: {checked}/{total_pairs}")

            path_a, hash_a = phash_data[i]
            path_b, hash_b = phash_data[j]
            sim = phash_similarity(hash_a, hash_b)

            if sim >= similarity_threshold:
                # 跳过已经在精确重复里报过的
                if is_exact_dupe_pair(path_a, path_b):
                    continue
                similar_pairs.append({
                    "similarity": sim,
                    "file_a": str(path_a),
                    "file_b": str(path_b),
                    "category": "高度相似（可能是重复扫描）" if sim >= 95 else
                                "中度相似（可能是更新版本）" if sim >= 80 else "低相似度",
                })

    similar_pairs.sort(key=lambda x: -x["similarity"])
    print(f"[INFO] 第二层完成：发现 {len(similar_pairs)} 组视觉相似的文件")

    return {
        "total_scanned": total,
        "exact_duplicates": [
            {
                "sha1": h,
                "count": len(paths),
                "files": [str(p) for p in paths],
            }
            for h, paths in exact_dupes.items()
        ],
        "similar_pairs": similar_pairs,
    }


def print_report(result: Dict, library_root: Path):
    """打印人类可读的报告。"""
    def rel(p: str) -> str:
        try:
            return str(Path(p).relative_to(library_root))
        except ValueError:
            return p

    print("\n" + "=" * 70)
    print(f"  素材库去重检测报告")
    print(f"  扫描文件数: {result['total_scanned']}")
    print("=" * 70)

    # 精确重复
    exact = result["exact_duplicates"]
    print(f"\n{'─' * 70}")
    print(f"  第一层：完全相同的文件（SHA1 一致）— {len(exact)} 组")
    print(f"{'─' * 70}")
    if exact:
        for i, group in enumerate(exact, 1):
            print(f"\n  [{i}] 共 {group['count']} 个副本:")
            for f in group["files"]:
                print(f"      {rel(f)}")
    else:
        print("  （无）")

    # 视觉相似
    similar = result["similar_pairs"]
    print(f"\n{'─' * 70}")
    print(f"  第二层：视觉相似的文件 — {len(similar)} 组")
    print(f"{'─' * 70}")
    if similar:
        for i, pair in enumerate(similar, 1):
            sim = pair["similarity"]
            cat = pair["category"]
            print(f"\n  [{i}] 相似度 {sim}% — {cat}")
            print(f"      A: {rel(pair['file_a'])}")
            print(f"      B: {rel(pair['file_b'])}")
    else:
        print("  （无）")

    print(f"\n{'=' * 70}")
    total_issues = len(exact) + len(similar)
    if total_issues == 0:
        print("  结论：未发现重复或高度相似的文件 ✓")
    else:
        print(f"  结论：发现 {len(exact)} 组完全重复 + {len(similar)} 组视觉相似，请人工确认处理")
    print("=" * 70)


def main():
    parser = argparse.ArgumentParser(description="素材库去重检测")
    parser.add_argument("--manifest", required=True, help="manifest.json 路径")
    parser.add_argument("--category", default=None, help="只扫描指定一级分类目录（如 07_资质证书）")
    parser.add_argument("--threshold", type=float, default=80.0,
                        help="视觉相似度阈值（百分比，默认 80）")
    parser.add_argument("--json", action="store_true", help="输出 JSON 格式")
    args = parser.parse_args()

    paths = resolve_paths(manifest_path=args.manifest)
    library_root = paths.library_root
    print(f"素材库目录: {library_root}")

    result = run_dedup(library_root, category=args.category, similarity_threshold=args.threshold)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_report(result, library_root)

    # 保存报告到 reports 目录
    reports_dir = paths.reports_root
    reports_dir.mkdir(parents=True, exist_ok=True)
    from datetime import datetime
    report_file = reports_dir / f"dedup_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    report_file.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n报告已保存: {report_file}")


if __name__ == "__main__":
    main()
