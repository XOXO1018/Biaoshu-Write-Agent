#!/usr/bin/env python3
"""构建图片索引记录 — 素材库入库链路的底层核心模块。

被 auto_ingest.py、sync_indexes.py、run_llm_classification.py 等模块依赖。

导出：
    IMAGE_EXTS      — 支持的图片扩展名集合
    EXCLUDE_PARTS   — 排除目录关键词
    ROOT            — 运行时注入的素材库根目录
    configure_runtime() — 初始化全局路径
    build_record()  — 为单个文件生成完整的 image_registry 记录
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

# ── 常量 ──
IMAGE_EXTS: Set[str] = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
PDF_EXTS: Set[str] = {".pdf"}
DOCUMENT_EXTS: Set[str] = {".doc", ".docx"}
ALL_SUPPORTED_EXTS: Set[str] = IMAGE_EXTS | PDF_EXTS | DOCUMENT_EXTS
EXCLUDE_PARTS: Set[str] = {
    "图片素材库skill", "__pycache__", "图片素材库数据",
    ".git", ".claude", "_待入库缓冲",
}

# ── 全局运行时状态（由 configure_runtime 注入）──
ROOT: Optional[Path] = None
DATA_ROOT: Optional[Path] = None
CORE_INFO_ROOT: Optional[Path] = None
STYLE_ROOT: Optional[Path] = None


def configure_runtime(
    root: Path,
    data_root: Optional[Path] = None,
    core_info_root: Optional[Path] = None,
    style_root: Optional[Path] = None,
) -> None:
    """初始化全局路径。"""
    global ROOT, DATA_ROOT, CORE_INFO_ROOT, STYLE_ROOT
    ROOT = Path(root)
    DATA_ROOT = Path(data_root) if data_root else ROOT / "图片素材库数据"
    CORE_INFO_ROOT = Path(core_info_root) if core_info_root else ROOT / "00_公司核心信息"
    STYLE_ROOT = Path(style_root) if style_root else ROOT / "14_投标保证金及银行材料"


# ── 一级分类推断 ──
_FIRST_LEVEL_DIR_MAP: Dict[str, str] = {
    "01_营业执照": "01_营业执照",
    "02_法定代表人证件": "02_法定代表人证件",
    "03_授权代表证件": "03_授权代表证件",
    "04_财务报告": "04_财务报告",
    "05_税收证明": "05_税收证明",
    "06_社保证明": "06_社保证明",
    "07_资质证书": "07_资质证书",
    "08_业绩案例": "08_业绩案例",
    "09_场地租赁证明": "09_场地租赁证明",
    "10_信用信息截图": "10_信用信息截图",
    "11_人员简历及证书": "11_人员简历及证书",
    "12_评估报告案例": "12_评估报告案例",
    "13_公司制度文件": "13_公司制度文件",
    "14_投标保证金及银行材料": "14_投标保证金及银行材料",
}

_USAGE_TYPE_BY_CATEGORY: Dict[str, str] = {
    "01_营业执照": "营业执照",
    "02_法定代表人证件": "法定代表人证件",
    "03_授权代表证件": "授权代表证件",
    "04_财务报告": "财务报告页",
    "05_税收证明": "税收证明",
    "06_社保证明": "单位社保证明",
    "07_资质证书": "资质证书",
    "08_业绩案例": "业绩合同页",
    "09_场地租赁证明": "场地租赁证明",
    "10_信用信息截图": "信用截图",
    "11_人员简历及证书": "人员资格证书",
    "12_评估报告案例": "评估报告案例",
    "13_公司制度文件": "公司制度文件",
    "14_投标保证金及银行材料": "投标保证金及银行材料",
}

# 资质证书类 doc_type 推断映射
_CERT_DOC_TYPE_PATTERNS: List[tuple[str, str]] = [
    ("评估机构备案", "qualification_certificate"),
    ("房地产估价", "qualification_certificate"),
    ("土地评估", "qualification_certificate"),
    ("资产评估", "qualification_certificate"),
    ("工程咨询", "qualification_certificate"),
    ("iso", "management_certification"),
    ("认证", "management_certification"),
    ("软著", "software_copyright_certificate"),
    ("软件著作权", "software_copyright_certificate"),
    ("信用等级", "honor_credit_certificate"),
    ("荣誉", "honor_credit_certificate"),
    ("质量", "management_certification"),
    ("环境", "management_certification"),
    ("职业健康", "management_certification"),
]


def _infer_category(relative_path: Path) -> str:
    """从文件相对路径推断一级分类。"""
    parts = relative_path.parts
    for p in parts:
        if p in _FIRST_LEVEL_DIR_MAP:
            return _FIRST_LEVEL_DIR_MAP[p]
    return "_待人工确认"


def _infer_usage_type(category: str) -> str:
    """从一级分类推断用途类型。"""
    return _USAGE_TYPE_BY_CATEGORY.get(category, "其他")


def _infer_sub_category(relative_path: Path, category: str, image_name: str) -> str:
    """从路径和文件名推断子分类。"""
    parts = list(relative_path.parts)
    # 找到一级分类目录之后的部分作为子分类来源
    try:
        idx = next(i for i, p in enumerate(parts) if p == category) if category in parts else -1
    except (ValueError, StopIteration):
        idx = -1
    if idx >= 0 and idx + 1 < len(parts):
        return parts[idx + 1]
    # 回退：从文件名提取
    name_clean = image_name.rsplit(".", 1)[0]
    # 去掉常见后缀
    for suffix in ["_01", "_02", "_03", "_page_1", "_page_2", " 的副本"]:
        name_clean = name_clean.replace(suffix, "")
    return name_clean.strip("_ -")[:40]


def _infer_subject_name(relative_path: Path, category: str, image_name: str) -> str:
    """推断主体名。"""
    # 人员类从路径中提取人名
    if category == "11_人员简历及证书":
        parts = list(relative_path.parts)
        try:
            idx = parts.index(category) if category in parts else -1
        except ValueError:
            idx = -1
        if idx >= 0 and idx + 1 < len(parts):
            return parts[idx + 1]
    # 分公司
    for p in relative_path.parts:
        if "分公司" in str(p) and "_" in str(p):
            # 形如 "分公司_XX" 的目录
            return str(p).split("分公司_", 1)[-1]
    return ""


def _infer_doc_type(category: str, image_name: str) -> str:
    """推断文档类型。"""
    name_lower = image_name.lower()
    if category == "07_资质证书":
        for pattern, doc_type in _CERT_DOC_TYPE_PATTERNS:
            if pattern.lower() in name_lower:
                return doc_type
        return "unknown_qualification"
    if category == "01_营业执照":
        return "business_license"
    if category == "02_法定代表人证件" or category == "03_授权代表证件":
        return "id_document"
    if category == "04_财务报告":
        return "financial_report"
    if category == "05_税收证明":
        return "tax_certificate"
    if category == "06_社保证明":
        return "social_security_certificate"
    if category == "10_信用信息截图":
        return "credit_screenshot"
    if category == "11_人员简历及证书":
        if "身份证" in name_lower:
            return "id_document"
        if "社保" in name_lower:
            return "social_security_certificate"
        return "qualification_certificate"
    return "unknown"


def _infer_recommended(category: str, relative_path: Path) -> bool:
    """推断是否推荐用于投标。"""
    path_str = str(relative_path).lower()
    if "_待人工确认" in path_str:
        return False
    if "旧文件" in path_str or "旧_" in path_str:
        return False
    if "备份" in path_str:
        return False
    # 默认推荐直接可用的主要证件
    main_categories = {
        "01_营业执照", "02_法定代表人证件",
        "07_资质证书", "06_社保证明",
    }
    if category in main_categories:
        return True
    return False


def _infer_status(relative_path: Path) -> str:
    """推断记录状态。"""
    path_str = str(relative_path)
    if "_待人工确认" in path_str:
        return "pending"
    if "旧文件" in path_str or "旧_" in path_str:
        return "backup"
    if "备份" in path_str:
        return "backup"
    return "active"


def _infer_needs_review(category: str, image_name: str) -> List[str]:
    """判断是否需要人工/LLM 复核。"""
    reasons: List[str] = []
    if category == "_待人工确认":
        reasons.append("分类不确定")
    name_lower = image_name.lower()
    if name_lower.startswith(("wechat", "img_", "image_", "微信图片", "mmexport", "screenshot")):
        reasons.append("原始文件名信息量不足")
    if category == "07_资质证书":
        reasons.append("资质证书字段待提取")
    if category == "10_信用信息截图":
        reasons.append("信用截图内容待核验")
    return reasons


def _init_structured_fields(doc_type: str) -> Dict[str, Any]:
    """初始化结构化字段（占位符）。"""
    fields = {}
    for field_name in ["doc_title", "certificate_number", "issuer", "valid_to"]:
        if doc_type in ("qualification_certificate", "management_certification",
                        "software_copyright_certificate", "honor_credit_certificate",
                        "unknown_qualification"):
            fields[field_name] = {
                "value": "待补充",
                "field_status": "needs_review",
                "extraction_source": "seed",
            }
    return fields


def file_sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def normalize_rel(rel: Path) -> str:
    return str(rel).replace("/", "\\")


_DOC_DOC_TYPE_PATTERNS: List[tuple[str, str]] = [
    ("投标文件", "bid_document"),
    ("技术方案", "technical_proposal"),
    ("服务方案", "service_plan_document"),
    ("制度", "institutional_document"),
    ("合同", "contract_document"),
    ("简介", "company_profile_document"),
    ("简历", "resume_document"),
    ("报告", "report_document"),
    ("评估", "evaluation_document"),
]


def _infer_doc_doc_type(category: str, file_name: str) -> str:
    """推断文档类型。"""
    name_lower = file_name.lower()
    for pattern, doc_type in _DOC_DOC_TYPE_PATTERNS:
        if pattern.lower() in name_lower:
            return doc_type
    return "document"


def build_record(file_path: Path) -> Dict[str, Any]:
    """为单个图片文件生成完整的索引记录。

    Args:
        file_path: 图片文件的绝对路径

    Returns:
        完整的 image_registry.jsonl 记录 dict
    """
    if ROOT is None:
        raise RuntimeError("build_image_registry 未初始化，请先调用 configure_runtime()")

    file_path = Path(file_path)
    try:
        relative_path = file_path.relative_to(ROOT)
    except ValueError:
        relative_path = file_path

    image_name = file_path.name
    file_hash = file_sha1(file_path)
    file_size = file_path.stat().st_size
    file_ext = file_path.suffix.lower()
    is_document = file_ext in DOCUMENT_EXTS
    category = _infer_category(relative_path)
    usage_type = _infer_usage_type(category)
    sub_category = _infer_sub_category(relative_path, category, image_name)
    subject_name = _infer_subject_name(relative_path, category, image_name)
    doc_type = _infer_doc_doc_type(category, image_name) if is_document else _infer_doc_type(category, image_name)
    recommended = _infer_recommended(category, relative_path)
    status = _infer_status(relative_path)
    review_reasons = _infer_needs_review(category, image_name)

    record: Dict[str, Any] = {
        "image_id": file_hash[:16],
        "hash": file_hash,
        "image_name": image_name,
        "file_type": "document" if is_document else "image",
        "file_ext": file_ext,
        "file_size": file_size,
        "path": str(file_path),
        "library_relative_path": normalize_rel(relative_path),
        "category": category,
        "usage_type": usage_type,
        "sub_category": sub_category,
        "subject_name": subject_name,
        "doc_type": doc_type,
        "recommended": recommended,
        "status": status,
        "content": f"{usage_type} — {sub_category}".strip(" — "),
        "needs_review": bool(review_reasons),
        "needs_llm_review": bool(review_reasons),
        "needs_classification_review": category == "_待人工确认" or len(review_reasons) >= 2,
        "review_reason": review_reasons,
        "review_priority": "high" if usage_type in (
            "资质证书", "信用截图", "业绩合同页", "人员社保证明",
            "人员身份证", "人员资格证书", "财务报告页",
        ) else "medium",
        "structured_fields": _init_structured_fields(doc_type),
        "rule_confidence": 0.85 if category != "_待人工确认" else 0.30,
        "created_at": datetime.now().isoformat(),
        "updated_at": datetime.now().isoformat(),
    }

    return record


__all__ = [
    "IMAGE_EXTS", "PDF_EXTS", "DOCUMENT_EXTS", "ALL_SUPPORTED_EXTS", "EXCLUDE_PARTS", "ROOT",
    "configure_runtime", "build_record", "file_sha1",
]
