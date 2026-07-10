"""回归测试: 标题"附件5-6.经营业绩证明材料格式"应路由到 performance_cases。

历史 bug（2026-05-24 中信银行押品评估项目）：
- doc_type_classifier 的关键词表中 performance_cases 不含"经营业绩"
- 标题包含"证明材料"/"附件"匹配到了 attachment_placeholder
- 结果业绩表 table_index=7 不被 PerformanceCasesBuilder 处理，业绩 S5 12 分失分
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.generation.doc_type_classifier import DocTypeClassifier


def test_perf_证明材料_classified_as_performance_cases():
    """标题"附件5-6.经营业绩证明材料格式"必须命中 performance_cases。"""
    clf = DocTypeClassifier()
    result = clf.classify({
        "title": "附件5－6.经营业绩证明材料格式",
        "block_type": "chapter",
        "metadata": {"paragraphs": [], "tables": [], "anchors": []},
    })
    assert result["doc_type"] == "performance_cases", (
        f"Expected performance_cases, got {result['doc_type']} "
        f"(matched_keywords={result.get('matched_keywords')})"
    )


def test_经营业绩一览表_classified_as_performance_cases():
    """标题"经营业绩一览表"也必须命中 performance_cases。"""
    clf = DocTypeClassifier()
    result = clf.classify({
        "title": "经营业绩一览表",
        "block_type": "chapter",
        "metadata": {"paragraphs": [], "tables": [], "anchors": []},
    })
    assert result["doc_type"] == "performance_cases"


def test_纯证明材料_仍归_attachment_placeholder():
    """无业绩关键词的'证明材料'标题不应误归 performance_cases。"""
    clf = DocTypeClassifier()
    result = clf.classify({
        "title": "其他资格证明材料",
        "block_type": "chapter",
        "metadata": {"paragraphs": [], "tables": [], "anchors": []},
    })
    assert result["doc_type"] == "attachment_placeholder"


def test_附件6_7_业绩案例_classified_as_performance_cases():
    """标题"附件6-7 被邀请谈判人业绩案例"+ 正文含"业绩证明材料" 必须命中 performance_cases。

    历史 bug（2026-05-24 中国银行房屋在线评估项目）：
    - attachment_placeholder 在 keyword_registry 中位置过早（注释说应在具体类型后，但实际在第7位）
    - 标题"附件"(len=2) + 正文"证明材料"(len=4) 命中 attachment_placeholder
    - 标题"业绩案例"(len=4) 命中 performance_cases
    - 同 in_title=True 且 max_len 相同（4），按注册顺序先注册的 attachment_placeholder 胜出
    - 结果 section-902 (附件6-7 业绩案例) 被分到 attachment_placeholder，
      业绩表 tbl_idx=24 不被 PerformanceCasesBuilder 填充，S2 25 分全失
    - 修复：将 attachment_placeholder 移到 KEYWORD_REGISTRY 末尾
    """
    clf = DocTypeClassifier()
    result = clf.classify({
        "title": "附件6-7 被邀请谈判人业绩案例",
        "block_type": "chapter",
        "metadata": {
            "paragraphs": [
                {"raw_text": "注：1、业绩证明文件的要求..."},
                {"raw_text": "2、业绩证明材料中一般应包含合同或协议..."},
            ],
            "tables": [],
            "anchors": [],
        },
    })
    assert result["doc_type"] == "performance_cases", (
        f"Expected performance_cases, got {result['doc_type']} "
        f"(matched_keywords={result.get('matched_keywords')})"
    )


def test_服务规格偏离表_classified_as_tech_deviation():
    """标题"附件3.服务规格偏离表"应命中 tech_deviation_table。

    历史 bug（2026-05-24 中国进出口银行项目）：
    - keyword_registry 中 tech_deviation_table 不含"服务规格偏离表"
    - 招标文件用此标题时 builder 不触发，偏离表响应/偏差列空白
    """
    clf = DocTypeClassifier()
    result = clf.classify({
        "title": "附件3.服务规格偏离表",
        "block_type": "chapter",
        "metadata": {"paragraphs": [], "tables": [], "anchors": []},
    })
    assert result["doc_type"] == "tech_deviation_table", (
        f"Expected tech_deviation_table, got {result}"
    )


def test_商务条款偏离表_classified_as_contract_deviation():
    """标题"附件4.商务条款偏离表"应命中 contract_deviation_table（已在 keyword_registry 中）。"""
    clf = DocTypeClassifier()
    result = clf.classify({
        "title": "附件4.商务条款偏离表",
        "block_type": "chapter",
        "metadata": {"paragraphs": [], "tables": [], "anchors": []},
    })
    assert result["doc_type"] == "contract_deviation_table"
