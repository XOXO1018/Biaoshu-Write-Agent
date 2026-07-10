#!/usr/bin/env python3
"""人员证书信息增强模块。

被 sync_indexes.py 调用，对索引中的人员相关记录做后处理增强：
  - 标准化人名格式
  - 从路径反推所属人员
  - 区分证书类型（身份证/社保/资格证等）
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List

# 人员相关的一级分类
_PERSONNEL_CATEGORIES = {
    "02_法定代表人证件",
    "03_授权代表证件",
    "11_人员简历及证书",
}

# 证书子类型推断
_CERT_SUB_PATTERNS: List[tuple[str, str]] = [
    (r"身份证", "身份证"),
    (r"社保证明|参保|社保", "社保证明"),
    (r"注册证|执业证|资格证|注册房地产|注册土地|注册资产|估价师", "执业资格证书"),
    (r"毕业证|学历|学位", "学历证书"),
    (r"职称证|工程师|高级|中级|初级", "职称证书"),
    (r"简历|履历", "个人简历"),
    (r"协会查验|查验截图", "协会查验截图"),
]

_REMOVE_SUFFIX = re.compile(r"(_\d{2,3}|_page_\d{1,3}|_副本|_copy|\(\d+\))\b", re.IGNORECASE)


def _clean_name(name: str) -> str:
    """清理和标准化人名。"""
    name = _REMOVE_SUFFIX.sub("", name).strip("_ -.")
    # 如果是形如 "张三_房地产估价师" 的格式，取前半段
    if "_" in name and not name.startswith("分公司"):
        parts = name.split("_", 1)
        first = parts[0]
        # 如果前半段像是人名（2-4个汉字）
        if 2 <= len(first) <= 4 and all("一" <= c <= "鿿" for c in first):
            return first
    return name


def _infer_cert_sub_type(record: Dict[str, Any]) -> str:
    """推断证书子类型。"""
    image_name = (record.get("image_name", "") or "").lower()
    sub_category = (record.get("sub_category", "") or "").lower()
    combined = f"{image_name} {sub_category}"

    for pattern, sub_type in _CERT_SUB_PATTERNS:
        if re.search(pattern, combined):
            return sub_type

    return "其他"


def enrich_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """对单条人员相关记录做增强。

    Returns:
        增强后的记录 dict
    """
    category = record.get("category", "")
    if category not in _PERSONNEL_CATEGORIES:
        return record

    result = dict(record)

    # 标准化主体名
    subject_name = record.get("subject_name", "") or ""
    result["subject_name"] = _clean_name(subject_name)

    # 推断证书子类型
    if "cert_sub_type" not in result:
        result["cert_sub_type"] = _infer_cert_sub_type(result)

    return result


def enrich_registry_records(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """对索引中的所有记录做批量人员信息增强。

    Args:
        records: image_registry.jsonl 解析后的记录列表

    Returns:
        增强后的记录列表
    """
    enriched: List[Dict[str, Any]] = []
    for rec in records:
        enriched.append(enrich_record(rec))
    return enriched


__all__ = ["enrich_registry_records", "enrich_record"]
