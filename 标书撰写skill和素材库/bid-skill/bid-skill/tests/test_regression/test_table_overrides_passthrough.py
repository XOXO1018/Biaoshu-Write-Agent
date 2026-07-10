"""回归测试: build_instruction 必须把 materials.table_overrides 透传到 instruction。

历史 bug（2026-05-24 中信银行押品评估项目）：
- 投标人需要批量填报价表 16 行单元格
- materials.json 中加入 table_overrides 字段，但 build_instruction 不在白名单内
- 结果 instruction.json 无 table_overrides，template_filler 也无 actions 产出
- 修复后：build_instruction 的透传列表加入 "table_overrides"
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).parent.parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent.parent / "scripts"))

from build_instruction import build_instruction


def _make_inputs_with_table_overrides() -> tuple[dict, dict, dict]:
    company_info = {
        "company_name": "测试公司",
        "legal_representative": "张三",
        "contacts": {"phone": "13800000000", "email": "test@example.com"},
        "address": "测试地址",
        "attachments": {},
    }
    basic_info = {
        "project_name": "测试项目",
        "bid_no": "TEST-001",
        "purchaser": "测试采购人",
        "deadline": "2026-01-01",
    }
    materials = {
        "table_overrides": [
            {
                "table_index": 2,
                "cells": [
                    {"row": 1, "col": 4, "value": "480元/份（含税）", "field_name": "bid_price_r1"},
                    {"row": 2, "col": 4, "value": "640元/份（含税）", "field_name": "bid_price_r2"},
                ],
            }
        ],
    }
    return company_info, basic_info, materials


def test_table_overrides_in_instruction():
    """materials.table_overrides 必须出现在 instruction.json 顶层。"""
    company_info, basic_info, materials = _make_inputs_with_table_overrides()
    instruction = build_instruction(company_info, basic_info, materials)

    assert "table_overrides" in instruction, (
        f"table_overrides missing from instruction. keys={list(instruction.keys())}"
    )
    overrides = instruction["table_overrides"]
    assert isinstance(overrides, list) and len(overrides) == 1
    assert overrides[0]["table_index"] == 2
    assert len(overrides[0]["cells"]) == 2


def test_table_overrides_omitted_when_not_in_materials():
    """materials 不传 table_overrides 时 instruction 也不应有该字段（防止凭空注入）。"""
    company_info, basic_info, materials = _make_inputs_with_table_overrides()
    del materials["table_overrides"]
    instruction = build_instruction(company_info, basic_info, materials)

    assert "table_overrides" not in instruction, (
        f"table_overrides should not be auto-generated; got {instruction.get('table_overrides')}"
    )
