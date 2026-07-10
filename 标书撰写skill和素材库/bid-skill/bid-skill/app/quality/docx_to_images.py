"""docx → PDF → 逐页图片转换。

依赖：
  - LibreOffice（命令行转 PDF）
  - PyMuPDF (fitz) 或 pdf2image（PDF 转图片）
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any


class DocxToImages:
    """将 docx 转为逐页 PNG 图片。"""

    def __init__(self, dpi: int = 200):
        self.dpi = dpi

    def convert(self, docx_path: str | Path, output_dir: str | Path | None = None) -> list[Path]:
        docx_path = Path(docx_path)
        if not docx_path.exists():
            raise FileNotFoundError(f"docx 文件不存在: {docx_path}")

        if output_dir is None:
            output_dir = Path(tempfile.mkdtemp(prefix="vision_review_"))
        else:
            output_dir = Path(output_dir)
            output_dir.mkdir(parents=True, exist_ok=True)

        pdf_path = self._docx_to_pdf(docx_path, output_dir)
        pages = self._pdf_to_images(pdf_path, output_dir)
        return pages

    def _docx_to_pdf(self, docx_path: Path, output_dir: Path) -> Path:
        """用 LibreOffice 将 docx 转为 PDF。"""
        try:
            subprocess.run(
                [
                    "soffice",
                    "--headless",
                    "--convert-to", "pdf",
                    "--outdir", str(output_dir),
                    str(docx_path),
                ],
                check=True,
                capture_output=True,
                timeout=120,
            )
        except FileNotFoundError:
            raise RuntimeError(
                "LibreOffice 未安装或不在 PATH 中。"
                "请安装 LibreOffice: https://www.libreoffice.org/download/"
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("LibreOffice 转换超时（120s）")

        pdf_path = output_dir / f"{docx_path.stem}.pdf"
        if not pdf_path.exists():
            raise RuntimeError(f"PDF 转换失败，输出文件不存在: {pdf_path}")
        return pdf_path

    def _pdf_to_images(self, pdf_path: Path, output_dir: Path) -> list[Path]:
        """用 PyMuPDF 将 PDF 逐页转为 PNG。"""
        try:
            import fitz  # PyMuPDF
        except ImportError:
            raise RuntimeError("PyMuPDF 未安装。请运行: pip install pymupdf")

        doc = fitz.open(str(pdf_path))
        pages: list[Path] = []
        zoom = self.dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)

        for page_num in range(len(doc)):
            page = doc[page_num]
            pix = page.get_pixmap(matrix=matrix)
            img_path = output_dir / f"page_{page_num + 1:03d}.png"
            pix.save(str(img_path))
            pages.append(img_path)

        doc.close()
        return pages
