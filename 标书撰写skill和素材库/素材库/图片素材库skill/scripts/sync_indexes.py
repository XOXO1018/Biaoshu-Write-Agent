#!/usr/bin/env python3
"""
索引自动同步脚本

功能：
1. 扫描素材库实际文件 vs image_registry.jsonl，自动移除已删除文件的索引条目
2. 检测新文件并调用 build_record 入库
3. 检测 references 主题分册中引用了已不存在文件的路径，输出警告
4. 同步更新 by_category 分类索引和 image_registry.csv

用法：
    # 检查模式（只报告差异，不修改）
    python sync_indexes.py --manifest "../manifest.json"

    # 执行同步
    python sync_indexes.py --manifest "../manifest.json" --apply

    # 只清理已删除文件的索引条目
    python sync_indexes.py --manifest "../manifest.json" --apply --clean-only

    # 同步后自动重建 by_category 和 csv
    python sync_indexes.py --manifest "../manifest.json" --apply --rebuild
"""
import argparse
import csv
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple

from path_resolver import resolve_paths
from build_image_registry import (
    configure_runtime,
    build_record,
    IMAGE_EXTS,
    DOCUMENT_EXTS,
    ALL_SUPPORTED_EXTS,
    EXCLUDE_PARTS,
    ROOT,
)
from enrich_personnel_info import enrich_registry_records

# ── 常量 ──────────────────────────────────────────────────────────────
REFERENCES_DIR_NAME = "references"


def load_manifest(manifest_path: str) -> dict:
    with open(manifest_path, "r", encoding="utf-8") as f:
        return json.load(f)


def setup_runtime(manifest_path: str) -> Tuple[Path, Path, Path]:
    """初始化运行时路径，返回 (library_root, indexes_dir, references_dir)"""
    paths = resolve_paths(manifest_path)
    library_root = paths.library_root
    data_root = paths.data_root
    core_info_root = paths.core_info_root
    style_root = paths.style_root
    configure_runtime(library_root, data_root, core_info_root, style_root)
    indexes_dir = paths.indexes_root
    # skill 目录下的 references
    skill_dir = library_root / "图片素材库skill"
    references_dir = skill_dir / REFERENCES_DIR_NAME
    return library_root, indexes_dir, references_dir


# ── 1. 扫描实际文件 ──────────────────────────────────────────────────
def scan_actual_files(library_root: Path) -> Set[str]:
    """扫描素材库下所有图片和文档文件，返回绝对路径集合（规范化）"""
    actual = set()
    for ext in ALL_SUPPORTED_EXTS:
        for p in library_root.rglob(f"*{ext}"):
            # 排除非素材目录
            parts_str = str(p)
            if any(ex in parts_str for ex in EXCLUDE_PARTS):
                continue
            actual.add(str(p.resolve()))
    return actual


# ── 2. 加载索引 ──────────────────────────────────────────────────────
def load_registry(registry_path: Path) -> List[dict]:
    """加载 image_registry.jsonl"""
    records = []
    if not registry_path.exists():
        return records
    with registry_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return records


def get_indexed_paths(records: List[dict], library_root: Path) -> Dict[str, dict]:
    """返回 {规范化绝对路径: record} 映射（优先用 library_relative_path 拼接，跨电脑可移植）"""
    result = {}
    for rec in records:
        rel = rec.get("library_relative_path") or rec.get("relative_path") or ""
        if rel:
            try:
                resolved = str((library_root / Path(rel.replace("\\", "/"))).resolve())
                result[resolved] = rec
                continue
            except Exception:
                pass
        p = rec.get("path", "") or rec.get("file_path", "")
        if p:
            try:
                result[str(Path(p).resolve())] = rec
            except Exception:
                result[p] = rec
    return result


# ── 3. 差异计算 ──────────────────────────────────────────────────────
def compute_diff(actual_files: Set[str], indexed_paths: Dict[str, dict]) -> Tuple[List[str], List[str]]:
    """
    返回:
        stale_paths: 索引中存在但文件已不存在的路径
        new_files: 文件存在但索引中没有的路径
    """
    indexed_set = set(indexed_paths.keys())
    stale = sorted(indexed_set - actual_files)
    new = sorted(actual_files - indexed_set)
    return stale, new


# ── 4. references 主题分册检查 ─────────────────────────────────────
def check_references(references_dir: Path) -> List[Tuple[str, int, str]]:
    """
    扫描 references 目录下所有 .md 文件，找出引用了不存在文件的路径。
    返回 [(md文件名, 行号, 失效路径), ...]
    """
    broken = []
    if not references_dir.exists():
        return broken

    # 匹配绝对路径模式: X:\...\file.png 或相对路径
    path_pattern = re.compile(r'[A-Za-z]:[\\\/](?:[^\s\r\n*?<>"|]+\.(?:png|jpg|jpeg|bmp|tif|tiff))', re.IGNORECASE)

    for md_file in references_dir.glob("*.md"):
        try:
            content = md_file.read_text(encoding="utf-8")
        except Exception:
            try:
                content = md_file.read_text(encoding="utf-8-sig")
            except Exception:
                continue

        for i, line in enumerate(content.split("\n"), 1):
            for match in path_pattern.finditer(line):
                ref_path = match.group(0).replace("\\\\", "\\")
                p = Path(ref_path)
                if not p.exists():
                    broken.append((md_file.name, i, ref_path))

    return broken


# ── 5. 应用变更 ──────────────────────────────────────────────────────
def apply_removals(records: List[dict], stale_paths: Set[str], library_root: Path) -> List[dict]:
    """从记录列表中移除已删除文件的条目"""
    kept = []
    for rec in records:
        rel = rec.get("library_relative_path") or rec.get("relative_path") or ""
        if rel:
            try:
                resolved = str((library_root / Path(rel.replace("\\", "/"))).resolve())
            except Exception:
                resolved = rel
        else:
            p = rec.get("path", "") or rec.get("file_path", "")
            try:
                resolved = str(Path(p).resolve())
            except Exception:
                resolved = p
        if resolved not in stale_paths:
            kept.append(rec)
    return kept


def apply_additions(records: List[dict], new_files: List[str], library_root: Path) -> Tuple[List[dict], int]:
    """为新文件生成索引记录并追加"""
    added = 0
    for fp in new_files:
        p = Path(fp)
        try:
            rec = build_record(p)
            records.append(rec)
            added += 1
        except Exception as e:
            print(f"  [WARN] 无法为 {p.name} 生成索引记录: {e}", file=sys.stderr)
    return records, added


def save_registry(registry_path: Path, records: List[dict]):
    """保存 image_registry.jsonl"""
    with registry_path.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def rebuild_csv(registry_path: Path, csv_path: Path):
    """从 jsonl 重建 csv"""
    records = load_registry(registry_path)
    if not records:
        return
    fieldnames = list(records[0].keys())
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for rec in records:
            # 将复杂字段序列化为字符串
            row = {}
            for k, v in rec.items():
                if isinstance(v, (dict, list)):
                    row[k] = json.dumps(v, ensure_ascii=False)
                else:
                    row[k] = v
            writer.writerow(row)


def rebuild_by_category(registry_path: Path, by_category_dir: Path):
    """从 jsonl 重建 by_category 分类索引"""
    records = load_registry(registry_path)
    by_category_dir.mkdir(parents=True, exist_ok=True)
    # 清空旧分类文件
    for old in by_category_dir.glob("*.jsonl"):
        old.unlink()
    # 按 category 分组
    groups: Dict[str, List[dict]] = {}
    for rec in records:
        cat = rec.get("category", "未分类")
        groups.setdefault(cat, []).append(rec)
    for cat, recs in groups.items():
        cat_file = by_category_dir / f"{cat}.jsonl"
        with cat_file.open("w", encoding="utf-8") as f:
            for rec in recs:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ── 主流程 ───────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="素材库索引自动同步")
    parser.add_argument("--manifest", required=True, help="manifest.json 路径")
    parser.add_argument("--apply", action="store_true", help="执行同步（默认只检查报告）")
    parser.add_argument("--clean-only", action="store_true", help="只清理已删除文件，不添加新文件")
    parser.add_argument("--rebuild", action="store_true", help="同步后重建 by_category 和 csv")
    parser.add_argument("--full-pipeline", action="store_true",
                        help="同步后自动对新增 needs_review 记录跑 LLM 复判 + 回写（隐含 --rebuild）")
    args = parser.parse_args()
    if args.full_pipeline:
        args.apply = True
        args.rebuild = True

    library_root, indexes_dir, references_dir = setup_runtime(args.manifest)
    registry_path = indexes_dir / "image_registry.jsonl"
    csv_path = indexes_dir / "image_registry.csv"
    by_category_dir = indexes_dir / "by_category"

    print(f"素材库根目录: {library_root}")
    print(f"索引目录: {indexes_dir}")
    print()

    # 1. 扫描
    print("扫描素材库实际文件...")
    actual_files = scan_actual_files(library_root)
    print(f"  实际文件数: {len(actual_files)}")

    # 2. 加载索引
    records = load_registry(registry_path)
    indexed_paths = get_indexed_paths(records, library_root)
    print(f"  索引记录数: {len(records)}")

    # 3. 计算差异
    stale, new = compute_diff(actual_files, indexed_paths)
    print()
    print(f"=== 差异报告 ===")
    print(f"  已删除（索引中有，文件不存在）: {len(stale)}")
    for p in stale[:20]:
        print(f"    - {Path(p).name}")
    if len(stale) > 20:
        print(f"    ... 还有 {len(stale) - 20} 条")

    print(f"  新文件（文件存在，索引中无）: {len(new)}")
    for p in new[:20]:
        print(f"    + {Path(p).name}")
    if len(new) > 20:
        print(f"    ... 还有 {len(new) - 20} 条")

    # 4. 检查 references
    print()
    print("检查 references 主题分册中的失效路径...")
    broken_refs = check_references(references_dir)
    if broken_refs:
        print(f"  发现 {len(broken_refs)} 处失效路径引用:")
        for md_name, line_no, bad_path in broken_refs[:20]:
            print(f"    [{md_name}:{line_no}] {bad_path}")
        if len(broken_refs) > 20:
            print(f"    ... 还有 {len(broken_refs) - 20} 处")
    else:
        print("  所有路径引用均有效")

    # 5. 应用变更
    if args.apply:
        print()
        print("=== 执行同步 ===")
        changed = False

        if stale:
            stale_set = set(stale)
            records = apply_removals(records, stale_set, library_root)
            print(f"  已移除 {len(stale)} 条过期索引记录")
            changed = True

        if new and not args.clean_only:
            records, added = apply_additions(records, new, library_root)
            print(f"  已添加 {added} 条新索引记录")
            changed = True

        if changed:
            # 自动注入人员属性
            enriched_records = enrich_registry_records(records)
            p_enriched = len(enriched_records)
            p_persons = len({r.get("subject_name", "") for r in enriched_records if r.get("subject_name")})
            if p_enriched:
                records[:] = enriched_records
                print(f"  已注入人员属性: {p_enriched} 条记录（{p_persons} 人）")

            save_registry(registry_path, records)
            print(f"  已保存 image_registry.jsonl ({len(records)} 条)")

            if args.rebuild:
                rebuild_csv(registry_path, csv_path)
                print(f"  已重建 image_registry.csv")
                rebuild_by_category(registry_path, by_category_dir)
                print(f"  已重建 by_category 分类索引")
        else:
            print("  无需变更，索引已同步")
    else:
        if stale or new or broken_refs:
            print()
            print("提示：以上为检查报告，未做任何修改。加 --apply 执行同步。")
        else:
            print()
            print("索引与实际文件完全同步，无需操作。")

    # 6. 全链路：自动复判 + 回写
    review_batch_dir = None
    review_result = {}
    writeback_result = {}
    if args.full_pipeline and (stale or new):
        print()
        print("=== 全链路：LLM 复判 + 回写 ===")
        script_dir = Path(__file__).resolve().parent
        manifest_abs = str(Path(args.manifest).resolve())

        # 先重建 review queue
        print("  重建 review queue（build_image_registry.py）...")
        build_cmd = [sys.executable, str(script_dir / "build_image_registry.py"),
                     "--manifest", manifest_abs]
        build_proc = subprocess.run(build_cmd, capture_output=True, text=True, encoding="utf-8",
                                    errors="replace", cwd=str(script_dir))
        if build_proc.returncode != 0:
            print(f"  [WARN] build 失败: {build_proc.stderr[:500]}", file=sys.stderr)
        else:
            print("  build 完成")

        # 统计 needs_review 记录数
        queue_path = indexes_dir / "llm_review_queue.jsonl"
        queue_count = 0
        if queue_path.exists():
            with queue_path.open("r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        queue_count += 1
        print(f"  review queue 中共 {queue_count} 条待复判")

        if queue_count > 0:
            # 只对本次新增的记录跑复判（限制数量避免过度消耗 API）
            review_limit = min(len(new) + 10, 50) if new else 10
            print(f"  运行 LLM 复判（limit={review_limit}）...")
            review_cmd = [sys.executable, str(script_dir / "run_llm_review.py"),
                          "--manifest", manifest_abs,
                          "--priority", "high",
                          "--limit", str(review_limit)]
            review_proc = subprocess.run(review_cmd, capture_output=True, text=True, encoding="utf-8",
                                         errors="replace", cwd=str(script_dir))
            if review_proc.returncode != 0:
                print(f"  [WARN] 复判失败: {review_proc.stderr[:500]}", file=sys.stderr)
            else:
                try:
                    review_result = json.loads(review_proc.stdout)
                    review_batch_dir = review_result.get("batch_dir", "")
                    print(f"  复判完成: reviewed={review_result.get('reviewed', 0)}, "
                          f"failed={review_result.get('request_failed', 0)}, "
                          f"invalid={review_result.get('invalid_output', 0)}")
                except json.JSONDecodeError:
                    print(f"  复判输出: {review_proc.stdout[:300]}")

            # 回写
            if review_batch_dir:
                print(f"  运行回写（batch: {Path(review_batch_dir).name}）...")
                wb_cmd = [sys.executable, str(script_dir / "writeback_review_results.py"),
                          "--manifest", manifest_abs,
                          "--batch-dir", review_batch_dir]
                wb_proc = subprocess.run(wb_cmd, capture_output=True, text=True, encoding="utf-8",
                                         errors="replace", cwd=str(script_dir))
                if wb_proc.returncode != 0:
                    print(f"  [WARN] 回写失败: {wb_proc.stderr[:500]}", file=sys.stderr)
                else:
                    try:
                        writeback_result = json.loads(wb_proc.stdout)
                        print(f"  回写完成: updated={writeback_result.get('updated_count', 0)}, "
                              f"skipped={writeback_result.get('skipped_count', 0)}")
                    except json.JSONDecodeError:
                        print(f"  回写输出: {wb_proc.stdout[:300]}")

                # 回写后重建 csv 和 by_category
                records = load_registry(registry_path)
                rebuild_csv(registry_path, csv_path)
                rebuild_by_category(registry_path, by_category_dir)
                print("  已重建 CSV 和 by_category（含回写结果）")
        else:
            print("  无待复判记录，跳过 LLM 复判")

    # 输出 JSON 摘要
    summary = {
        "actual_files": len(actual_files),
        "indexed_records": len(records),
        "stale_removed": len(stale) if args.apply else 0,
        "new_added": len(new) if (args.apply and not args.clean_only) else 0,
        "broken_references": len(broken_refs),
        "applied": args.apply,
        "full_pipeline": args.full_pipeline,
        "review_reviewed": review_result.get("reviewed", 0) if args.full_pipeline else 0,
        "writeback_updated": writeback_result.get("updated_count", 0) if args.full_pipeline else 0,
    }
    print()
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
