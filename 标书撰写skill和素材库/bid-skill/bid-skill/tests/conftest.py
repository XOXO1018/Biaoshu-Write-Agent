"""公共 pytest fixtures。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest


FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture
def sample_block_service_team() -> dict[str, Any]:
    """ServiceTeamBuilder 的最小化 block 数据。"""
    return {
        "block_id": "section-service-team",
        "title": "服务团队",
        "metadata": {
            "doc_type": "service_team",
            "paragraphs": [
                {"paragraph_index": 100, "raw_text": "服务团队", "block_type": "heading"},
                {"paragraph_index": 101, "raw_text": "", "block_type": "body"},
                {"paragraph_index": 102, "raw_text": "投标人（盖章）：", "block_type": "body"},
                {"paragraph_index": 103, "raw_text": "日期：    年  月  日", "block_type": "body"},
            ],
            "tables": [
                {
                    "table_index": 5,
                    "rows": [
                        ["序号", "姓名", "职务", "学历", "专业", "证书"],
                        ["1", "", "", "", "", ""],
                        ["2", "", "", "", "", ""],
                        ["3", "", "", "", "", ""],
                    ],
                }
            ],
        },
    }


@pytest.fixture
def sample_block_p2p() -> dict[str, Any]:
    """P2pResponseBuilder 的最小化 block 数据。"""
    return {
        "block_id": "section-p2p-response",
        "title": "技术要求与服务内容",
        "metadata": {
            "doc_type": "p2p_response",
            "paragraphs": [
                {"paragraph_index": 200, "raw_text": "技术要求与服务内容", "block_type": "heading"},
                {"paragraph_index": 201, "raw_text": "投标人（盖章）：", "block_type": "body"},
                {"paragraph_index": 202, "raw_text": "日期：    年  月  日", "block_type": "body"},
            ],
            "tables": [
                {
                    "table_index": 10,
                    "rows": [
                        ["序号", "招标要求", "投标响应"],
                        ["1", "", ""],
                        ["2", "", ""],
                    ],
                }
            ],
        },
    }


@pytest.fixture
def sample_context_service_team() -> dict[str, Any]:
    """ServiceTeamBuilder 的最小化 context。"""
    return {
        "service_team": {
            "roster": [
                {
                    "name": "张三",
                    "role": "项目负责人",
                    "title": "高级估价师",
                    "education": "硕士",
                    "major": "房地产经济",
                    "cert_name": "房地产估价师",
                    "cert_images": [],
                },
                {
                    "name": "李四",
                    "role": "技术负责人",
                    "title": "估价师",
                    "education": "本科",
                    "major": "土地管理",
                    "cert_name": "土地估价师",
                    "cert_images": [],
                },
            ],
            "table_index": 5,
            "column_mapping": {"name": 1, "role": 2, "education": 3, "major": 4, "cert_name": 5},
        },
        "enterprise_profile": {"company_name": "XX土地房地产资产评估咨询有限公司"},
    }


@pytest.fixture
def sample_context_p2p() -> dict[str, Any]:
    """P2pResponseBuilder 的最小化 context。"""
    return {
        "p2p_response": {
            "rows": [
                {"clause_no": "1.1", "requirement": "提供房地产评估服务", "response": "完全响应"},
                {"clause_no": "1.2", "requirement": "评估报告5个工作日内出具", "response": "完全响应，承诺3个工作日"},
            ],
            "table_index": 10,
        },
        "enterprise_profile": {"company_name": "XX土地房地产资产评估咨询有限公司"},
    }


@pytest.fixture
def sample_tender_parsed() -> dict[str, Any]:
    """最小化 tender_parsed 数据（用于预演测试）。"""
    paragraphs = []
    for i in range(300):
        text = ""
        if i == 0:
            text = "目录"
        elif i == 1:
            text = "第一章 投标函......1"
        elif i == 100:
            text = "服务团队"
        elif i == 200:
            text = "技术要求与服务内容"
        paragraphs.append({"paragraph_index": i, "raw_text": text, "text": text})

    return {
        "template_paragraphs": paragraphs,
        "template_tables": [
            {"table_index": 5, "rows": [[""] * 6 for _ in range(4)]},
            {"table_index": 10, "rows": [[""] * 3 for _ in range(3)]},
        ],
    }
