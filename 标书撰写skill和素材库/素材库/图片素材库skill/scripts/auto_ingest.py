#!/usr/bin/env python3
"""
新素材自动入库脚本

功能：
1. 监听素材库目录中的新文件（图片/PDF）
2. PDF 自动转换为图片
3. 增量更新 image_registry.jsonl
4. 支持手动触发和自动监听两种模式

用法：
    # 手动扫描并入库新文件
    python auto_ingest.py --manifest "path/to/manifest.json"

    # 自动监听模式（每 30 秒检查一次）
    python auto_ingest.py --manifest "path/to/manifest.json" --watch --interval 30

    # 指定目录扫描
    python auto_ingest.py --manifest "path/to/manifest.json" --scan-dir "../07_资质证书"
"""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from path_resolver import resolve_paths

# 复用 build 逻辑，补强新入库素材的语义字段
from build_image_registry import (
    configure_runtime,
    build_record,
    ALL_SUPPORTED_EXTS,
)
from classification_policy import should_send_to_llm_classification
from auto_classify_by_content import extract_text_from_image

# 图片扩展名
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
# PDF 扩展名
PDF_EXTS = {".pdf"}
# 排除目录
EXCLUDE_PARTS = {"图片素材库 skill", "图片素材库skill", "__pycache__", "图片素材库数据", ".git", ".claude", "_待入库缓冲", "_待人工确认"}

# 临时目录用于 PDF 转图片
TEMP_CONVERSION_DIR = "temp_pdf_conversion"


def file_sha1(path: Path) -> str:
    """计算文件 SHA1 哈希"""
    h = hashlib.sha1()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def get_existing_hashes(registry_path: Path) -> Set[str]:
    """读取现有索引中的所有文件哈希"""
    hashes = set()
    if not registry_path.exists():
        return hashes
    with registry_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                record = json.loads(line)
                if "hash" in record:
                    hashes.add(record["hash"])
    return hashes


def find_new_files(library_root: Path, existing_hashes: Set[str]) -> List[Path]:
    """查找素材库中尚未索引的新文件"""
    new_files = []
    for path in library_root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in ALL_SUPPORTED_EXTS:
            continue
        try:
            rel = path.relative_to(library_root)
        except ValueError:
            continue
        skip_parts = {"图片素材库skill", "图片素材库数据", "__pycache__", ".git", ".claude"}
        if any(part in skip_parts for part in rel.parts):
            continue

        # 检查是否已存在
        try:
            file_hash = file_sha1(path)
            if file_hash not in existing_hashes:
                new_files.append(path)
        except Exception as e:
            print(f"[WARN] 无法计算文件哈希 {path}: {e}")

    return new_files


def pdf_to_images(pdf_path: Path, output_dir: Path) -> List[Path]:
    """
    将 PDF 转换为图片序列

    使用 pdf2image 或 系统工具，如果都不可用则返回空列表
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    converted_images = []

    # 方法 1: 尝试使用 pdf2image 库
    try:
        from pdf2image import convert_from_path

        images = convert_from_path(str(pdf_path), dpi=150)
        for i, img in enumerate(images):
            out_path = output_dir / f"{pdf_path.stem}_page_{i+1}.png"
            img.save(str(out_path), "PNG")
            converted_images.append(out_path)
        print(f"[INFO] 使用 pdf2image 转换 PDF: {len(converted_images)} 页")
        return converted_images
    except ImportError:
        pass
    except Exception as e:
        print(f"[WARN] pdf2image 转换失败：{e}，尝试其他方法...")

    # 方法 2: 尝试使用 Magick（ImageMagick）
    try:
        import wand.image
        with wand.image.Image(filename=str(pdf_path), resolution=150) as pdf:
            for i, page in enumerate(pdf.sequence):
                with wand.image.Image(page) as img:
                    out_path = output_dir / f"{pdf_path.stem}_page_{i+1}.png"
                    img.save(filename=str(out_path))
                    converted_images.append(out_path)
        print(f"[INFO] 使用 wand (ImageMagick) 转换 PDF: {len(converted_images)} 页")
        return converted_images
    except ImportError:
        pass
    except Exception as e:
        print(f"[WARN] wand 转换失败：{e}，尝试其他方法...")

    # 方法 3: 尝试使用 poppler 命令行工具 (pdftoppm)
    try:
        output_prefix = output_dir / pdf_path.stem
        cmd = ["pdftoppm", "-png", "-r", "150", str(pdf_path), str(output_prefix)]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode == 0:
            for img_path in output_dir.glob(f"{pdf_path.stem}*.png"):
                converted_images.append(img_path)
            print(f"[INFO] 使用 pdftoppm 转换 PDF: {len(converted_images)} 页")
            return converted_images
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"[WARN] pdftoppm 转换失败：{e}，尝试其他方法...")

    # 方法 4: 尝试使用 Python 的 fitz (PyMuPDF)
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(pdf_path)
        for i, page in enumerate(doc):
            mat = fitz.Matrix(150/72, 150/72)  # 150 DPI
            pix = page.get_pixmap(matrix=mat)
            out_path = output_dir / f"{pdf_path.stem}_page_{i+1}.png"
            pix.save(str(out_path))
            converted_images.append(out_path)
        doc.close()
        print(f"[INFO] 使用 PyMuPDF 转换 PDF: {len(converted_images)} 页")
        return converted_images
    except ImportError:
        pass
    except Exception as e:
        print(f"[WARN] PyMuPDF 转换失败：{e}")

    print(f"[ERROR] 所有 PDF 转换方法都不可用，请安装：pip install pdf2image 或 PyMuPDF")
    return []


def normalize_rel(rel: Path) -> str:
    """规范化相对路径格式"""
    return str(rel).replace("/", "\\")


def infer_status(path: Path) -> str:
    """推断文件状态"""
    s = str(path)
    if "_待人工确认" in s:
        return "pending"
    if "旧文件" in s or path.name.startswith("旧_"):
        return "backup"
    if "备份" in s:
        return "backup"
    return "active"


def build_ingest_record(path: Path, library_root: Path) -> Dict:
    """
    为新文件构建索引记录。

    优先复用 build_image_registry.py 的正式建模逻辑，
    让新入库素材尽量拥有和全量 build 一致的语义字段，
    提高标书智能体按业务语义命中的稳定性。
    """
    configure_runtime(
        root=library_root,
        data_root=library_root / "图片素材库数据",
        core_info_root=library_root / "00_公司核心信息",
        style_root=library_root / "14_投标保证金及银行材料",
    )

    record = build_record(path)
    record["content_source"] = "auto_ingested"

    # OCR 内容提取：对图片进行 OCR，存入索引以供 skill 检索
    try:
        ocr_text = extract_text_from_image(path)
        if ocr_text:
            # 截取前 500 字作为内容摘要
            record["ocr_text_summary"] = ocr_text[:500].strip()
    except Exception:
        pass

    record["review_reason"] = list(record.get("review_reason", [])) + ["新入库素材待审核"]
    record["review_priority"] = "high" if record.get("usage_type") in {"资质证书", "信用截图", "业绩合同页", "人员社保证明", "人员身份证", "人员资格证书", "财务报告页"} else "medium"
    record["needs_llm_review"] = True
    record["needs_classification_review"] = should_send_to_llm_classification(record)
    record["ingest_time"] = datetime.now().isoformat()
    record["ingest_source"] = "auto_ingest"
    return record


def load_existing_records(registry_path: Path) -> List[Dict]:
    """加载现有索引记录"""
    records = []
    if not registry_path.exists():
        return records
    with registry_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def write_jsonl(path: Path, records: List[Dict]):
    """写入 JSONL 文件"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def ingest_files(
    new_files: List[Path],
    library_root: Path,
    registry_path: Path,
    temp_dir: Optional[Path] = None
) -> Tuple[int, int]:
    """
    将新文件入库

    返回：(新增数量，失败数量)
    """
    existing_records = load_existing_records(registry_path)
    existing_hashes = {r["hash"] for r in existing_records}

    added = 0
    failed = 0

    for path in new_files:
        print(f"\n[INGEST] 处理文件：{path}")

        # doc/docx 直接入库（不转换）
        if path.suffix.lower() in {".doc", ".docx"}:
            try:
                file_hash = file_sha1(path)
                if file_hash in existing_hashes:
                    print(f"[SKIP] 文件已存在：{path}")
                    continue

                record = build_ingest_record(path, library_root)
                existing_records.append(record)
                existing_hashes.add(file_hash)
                added += 1
                print(f"[OK] 入库文档：{path.name}")
            except Exception as e:
                print(f"[ERROR] 入库失败 {path}: {e}")
                failed += 1
            continue

        # 如果是 PDF，先转换
        if path.suffix.lower() in PDF_EXTS:
            # 临时目录使用素材库根目录下的绝对路径
            conversion_dir = temp_dir or (library_root / "temp_pdf_conversion")
            conversion_dir.mkdir(parents=True, exist_ok=True)
            converted = pdf_to_images(path, conversion_dir)

            if not converted:
                print(f"[ERROR] PDF 转换失败，跳过：{path}")
                failed += 1
                continue

            # 将转换后的图片入库
            for img_path in converted:
                try:
                    img_hash = file_sha1(img_path)
                    if img_hash in existing_hashes:
                        print(f"[SKIP] 图片已存在：{img_path}")
                        continue

                    record = build_ingest_record(img_path, library_root)
                    record["source_pdf"] = str(path)  # 记录来源 PDF
                    existing_records.append(record)
                    existing_hashes.add(img_hash)
                    added += 1
                    print(f"[OK] 入库图片 (来自 PDF): {img_path.name}")
                except Exception as e:
                    print(f"[ERROR] 入库失败 {img_path}: {e}")
                    failed += 1

            # 清理临时转换目录
            try:
                shutil.rmtree(conversion_dir)
            except:
                pass
        else:
            # 直接是图片
            try:
                file_hash = file_sha1(path)
                if file_hash in existing_hashes:
                    print(f"[SKIP] 文件已存在：{path}")
                    continue

                record = build_ingest_record(path, library_root)
                existing_records.append(record)
                existing_hashes.add(file_hash)
                added += 1
                print(f"[OK] 入库图片：{path.name}")
            except Exception as e:
                print(f"[ERROR] 入库失败 {path}: {e}")
                failed += 1

    # 重新排序并写入
    existing_records.sort(key=lambda r: (r["category"], r["library_relative_path"]))
    write_jsonl(registry_path, existing_records)

    return added, failed


def watch_mode(
    library_root: Path,
    registry_path: Path,
    interval: int = 30
):
    """监听模式：定期检查新文件"""
    print(f"[WATCH] 开始监听素材库：{library_root}")
    print(f"[WATCH] 检查间隔：{interval} 秒")
    print(f"[WATCH] 按 Ctrl+C 停止")

    existing_hashes = get_existing_hashes(registry_path)

    try:
        while True:
            new_files = find_new_files(library_root, existing_hashes)

            if new_files:
                print(f"\n[{datetime.now().isoformat()}] 发现 {len(new_files)} 个新文件:")
                for f in new_files:
                    print(f"  - {f}")

                added, failed = ingest_files(new_files, library_root, registry_path)
                existing_hashes = get_existing_hashes(registry_path)

                print(f"\n[RESULT] 新增：{added}, 失败：{failed}")
            else:
                print(f"[{datetime.now().isoformat()}] 无新文件")

            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n[WATCH] 监听已停止")


def write_by_category(records: List[Dict], by_category_dir: Path):
    """按类别写入索引文件"""
    from pathlib import Path

    grouped: Dict[str, List[Dict]] = {}
    for r in records:
        grouped.setdefault(r["category"], []).append(r)
    for category, items in grouped.items():
        out = by_category_dir / f"{category}.jsonl"
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8") as f:
            for record in items:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description="新素材自动入库脚本")
    parser.add_argument("--manifest", default="", help="素材库 manifest 文件路径")
    parser.add_argument("--root", default="", help="素材库根目录")
    parser.add_argument("--data-root", dest="data_root", default="", help="数据目录")
    parser.add_argument("--scan-dir", dest="scan_dir", default="", help="指定扫描目录")
    parser.add_argument("--watch", action="store_true", help="启用监听模式")
    parser.add_argument("--interval", type=int, default=30, help="监听间隔 (秒)")
    parser.add_argument("--dry-run", action="store_true", help="空跑模式，不实际写入")

    args = parser.parse_args()

    # 解析路径
    resolved = resolve_paths(
        manifest_path=args.manifest or None,
        library_root=args.root or None,
        data_root=args.data_root or None,
    )

    library_root = resolved.library_root
    configure_runtime(
        root=resolved.library_root,
        data_root=resolved.data_root,
        core_info_root=resolved.core_info_root,
        style_root=resolved.style_root,
    )
    registry_path = resolved.indexes_root / "image_registry.jsonl"
    by_category_dir = resolved.indexes_root / "by_category"

    print(f"[INFO] 素材库根目录：{library_root}")
    print(f"[INFO] 索引文件：{registry_path}")

    # 获取现有哈希
    existing_hashes = get_existing_hashes(registry_path)
    print(f"[INFO] 现有索引文件数：{len(existing_hashes)}")

    # 查找新文件
    if args.scan_dir:
        scan_root = Path(args.scan_dir)
        # 如果是子目录，需要重新计算相对路径
        print(f"[INFO] 扫描指定目录：{scan_root}")
    else:
        scan_root = library_root

    new_files = find_new_files(scan_root, existing_hashes)

    if not new_files:
        print("\n[INFO] 未发现新文件")
        return

    print(f"\n[INFO] 发现 {len(new_files)} 个新文件:")
    for f in new_files:
        print(f"  - {f}")

    if args.dry_run:
        print("\n[DRY-RUN] 空跑模式，不执行入库")
        return

    if args.watch:
        watch_mode(library_root, registry_path, args.interval)
    else:
        # 执行入库
        print(f"\n[INGEST] 开始入库 {len(new_files)} 个文件...")
        added, failed = ingest_files(new_files, library_root, registry_path)

        print(f"\n===== 入库完成 =====")
        print(f"新增：{added}")
        print(f"失败：{failed}")

        # 更新分类索引
        records = load_existing_records(registry_path)
        write_by_category(records, by_category_dir)

        print(f"\n[INFO] 已更新 by_category 索引")


if __name__ == "__main__":
    main()
