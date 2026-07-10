#!/usr/bin/env python3
"""素材内容自动分类 — OCR 文字提取 + 基于关键词的分类规则。

被 auto_ingest.py、run_llm_classification.py 依赖。

导出：
    extract_text_from_image()  — 从图片中提取 OCR 文字
    classify_by_ocr()          — 基于 OCR 文字推断分类/目录
    pdf_to_images()            — PDF 转图片（多引擎回退）
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# ── OCR 提取 ──


def extract_text_from_image(image_path: Path) -> str:
    """从图片中提取 OCR 文字。

    按优先级尝试：Tesseract → EasyOCR → 基础文件信息。
    """
    image_path = Path(image_path)

    # 方法 1: Tesseract (pytesseract)
    try:
        import pytesseract
        from PIL import Image
        img = Image.open(image_path)
        text = pytesseract.image_to_string(img, lang="chi_sim+eng")
        if text and text.strip():
            return text.strip()
    except ImportError:
        pass
    except Exception:
        pass

    # 方法 2: EasyOCR
    try:
        import easyocr
        # 懒初始化 reader（只初始化一次）
        reader = easyocr.Reader(["ch_sim", "en"], gpu=False, verbose=False)
        result = reader.readtext(str(image_path), detail=0)
        if result:
            return " ".join(result)
    except ImportError:
        pass
    except Exception:
        pass

    # 方法 3: tesseract CLI
    try:
        result = subprocess.run(
            ["tesseract", str(image_path), "stdout", "-l", "chi_sim+eng"],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    # 回退：返回文件名中的可读信息
    name = image_path.stem
    # 去掉常见无意义前缀
    for prefix in ["wechat_", "mmexport", "img_", "image_", "微信图片_"]:
        if name.lower().startswith(prefix):
            name = name[len(prefix):]
    return name.replace("_", " ").replace("-", " ")


# ── PDF 转图片 ──


def pdf_to_images(pdf_path: Path, output_dir: Path) -> List[Path]:
    """将 PDF 转换为图片序列。"""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    converted: List[Path] = []

    # 方法 1: PyMuPDF (fitz)
    try:
        import fitz
        doc = fitz.open(str(pdf_path))
        for i, page in enumerate(doc):
            mat = fitz.Matrix(150 / 72, 150 / 72)
            pix = page.get_pixmap(matrix=mat)
            out_path = output_dir / f"{pdf_path.stem}_page_{i + 1}.png"
            pix.save(str(out_path))
            converted.append(out_path)
        doc.close()
        if converted:
            return converted
    except ImportError:
        pass
    except Exception:
        pass

    # 方法 2: pdf2image
    try:
        from pdf2image import convert_from_path
        images = convert_from_path(str(pdf_path), dpi=150)
        for i, img in enumerate(images):
            out_path = output_dir / f"{pdf_path.stem}_page_{i + 1}.png"
            img.save(str(out_path), "PNG")
            converted.append(out_path)
        if converted:
            return converted
    except ImportError:
        pass
    except Exception:
        pass

    # 方法 3: pdftoppm CLI
    try:
        output_prefix = output_dir / pdf_path.stem
        result = subprocess.run(
            ["pdftoppm", "-png", "-r", "150", str(pdf_path), str(output_prefix)],
            capture_output=True, text=True, timeout=120,
        )
        if result.returncode == 0:
            for img_path in sorted(output_dir.glob(f"{pdf_path.stem}*.png")):
                converted.append(img_path)
            if converted:
                return converted
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    return converted


# ── 分类规则 ──

# 关键词 → (一级目录名, 置信度, 原因, 提取的人名)
_CLASSIFY_RULES: List[tuple[List[str], str, float, str]] = [
    # 营业执照
    (["统一社会信用代码", "营业执照", "企业法人营业执照"], "01_营业执照", 0.95, "识别到统一社会信用代码或营业执照字样"),
    # 法定代表人证件
    (["法定代表人", "居民身份证", "法人代表"], "02_法定代表人证件", 0.85, "识别到法定代表人身份"),
    # 财务报告
    (["审计报告", "财务报表", "资产负债表", "利润表", "现金流量表", "所有者权益"], "04_财务报告", 0.90, "识别到财务审计报告内容"),
    # 税收证明
    (["纳税证明", "完税证明", "税收缴款", "企业所得税", "增值税"], "05_税收证明", 0.90, "识别到纳税相关证明"),
    # 社保证明
    (["单位参加基本养老保险", "社会保险", "单位参保", "参保"], "06_社保证明", 0.85, "识别到社保相关证明"),
    # 资质证书
    (["iso9001", "iso14001", "iso45001", "认证证书", "管理体系", "备案证书", "资质证书", "执业资格", "资质等级", "房地产估价", "土地评估", "资产评估", "工程咨询"], "07_资质证书", 0.85, "识别到资质/认证相关内容"),
    # 业绩合同
    (["资产评估委托合同", "房地产估价委托合同", "委托合同", "服务合同", "合同编号", "委托方", "受托方"], "08_业绩案例", 0.80, "识别到合同相关内容"),
    # 信用截图
    (["信用中国", "政府采购网", "失信被执行人", "行政处罚", "严重违法", "信用信息"], "10_信用信息截图", 0.90, "识别到信用查询或截图"),
    # 人员类 — 身份证
    (["居民身份证", "公民身份号码", "签发机关", "有效期限"], "11_人员简历及证书", 0.85, "识别到身份证信息"),
    # 人员类 — 社保
    (["个人参保", "个人缴费", "基本养老保险"], "11_人员简历及证书", 0.85, "识别到个人社保信息"),
    # 人员类 — 资格证书
    (["注册证书", "执业证书", "资格证书", "注册房地产估价师", "注册土地估价师", "注册资产评估师"], "11_人员简历及证书", 0.85, "识别到人员资格证书"),
    # 评估报告
    (["评估报告", "估价报告", "评估结论", "评估对象", "评估基准日"], "12_评估报告案例", 0.85, "识别到评估报告内容"),
    # 制度文件
    (["管理制度", "内部控制", "操作规范", "质量控制", "风险控制", "管理规定"], "13_公司制度文件", 0.80, "识别到制度管理类文件"),
    # 保证金及银行
    (["开户许可证", "基本存款账户", "银行账户", "转账凭证", "保证金", "汇款凭证"], "14_投标保证金及银行材料", 0.85, "识别到银行/保证金相关材料"),
    # 场地租赁
    (["房屋租赁", "租赁合同", "场地证明", "经营场所"], "09_场地租赁证明", 0.80, "识别到场地/租赁相关信息"),
    # 授权代表 — 需排除法代
    (["授权代表", "委托代理人", "被授权人", "委托书", "授权委托"], "03_授权代表证件", 0.80, "识别到授权代表/委托代理信息"),
]

# 人名提取正则
_PERSON_NAME_PATTERNS = [
    re.compile(r"姓\s*名[：:\s]*([一-龥]{2,4})"),
    re.compile(r"持证人[：:\s]*([一-龥]{2,4})"),
    re.compile(r"注册人[：:\s]*([一-龥]{2,4})"),
    re.compile(r"法定代表人[：:\s]*([一-龥]{2,4})"),
    re.compile(r"负责人[：:\s]*([一-龥]{2,4})"),
    re.compile(r"授权代表[：:\s]*([一-龥]{2,4})"),
]


def _extract_person_name(text: str) -> str:
    """从 OCR 文字中提取人名。"""
    for pattern in _PERSON_NAME_PATTERNS:
        m = pattern.search(text)
        if m:
            return m.group(1)
    return ""


def classify_by_ocr(ocr_text: str, file_name: str) -> Tuple[str, float, str, str]:
    """基于 OCR 文字推断文件的分类/目录。

    Args:
        ocr_text:  OCR 提取的文字
        file_name: 原始文件名（辅助判断）

    Returns:
        (目录名, 置信度, 原因, 提取的人名)
    """
    text = ocr_text.lower() if ocr_text else ""
    name = (file_name or "").lower()

    # 优先用文件名判断
    for keywords, directory, confidence, reason in _CLASSIFY_RULES:
        for kw in keywords:
            if kw.lower() in name:
                person_name = _extract_person_name(ocr_text or "")
                return directory, confidence, reason, person_name

    # 然后用 OCR 内容判断
    for keywords, directory, confidence, reason in _CLASSIFY_RULES:
        for kw in keywords:
            if kw.lower() in text:
                person_name = _extract_person_name(ocr_text or "")
                return directory, confidence, reason, person_name

    # 无法分类
    return "_待人工确认", 0.20, "无法从文件名或 OCR 内容中识别分类关键词", ""


__all__ = [
    "extract_text_from_image",
    "classify_by_ocr",
    "pdf_to_images",
]
