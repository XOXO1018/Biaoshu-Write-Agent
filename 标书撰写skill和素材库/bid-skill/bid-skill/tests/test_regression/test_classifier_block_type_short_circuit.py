"""回归测试: doc_type_classifier 不应因 block_type 短路 return 而遮蔽后续 keyword 匹配。

历史 bug（2026-05-24 中国进出口银行深圳分行项目）：
- section-750（附件 3.服务规格偏离表）的 anchor 含 block_type=legal_rep
- KEYWORD_RULES 遍历到 authorization_letter 时（block_types 含 'legal_rep'），
  旧代码 `if block_type in block_types and best_match is None: return ...` 直接返回
- 导致后面的 tech_deviation_table 关键词 '服务规格偏离表' 永远没机会被评估
- 修复：把 block_type 命中累积到 block_type_fallback，循环结束后 best_match 仍为 None 才使用
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.generation.doc_type_classifier import DocTypeClassifier


def test_keyword_wins_over_earlier_block_type():
    """block_type 在 KEYWORD_RULES 早期命中时不得短路；后面的 keyword 应优先。"""
    clf = DocTypeClassifier()
    # 模拟 section-750：title 含 tech_deviation_table 关键词，
    # block_type=legal_rep 应被 authorization_letter 的 block_types 命中
    result = clf.classify({
        "title": "附件3.服务规格偏离表",
        "block_type": "legal_rep",
        "metadata": {"paragraphs": [], "tables": [], "anchors": []},
    })
    assert result["doc_type"] == "tech_deviation_table", (
        f"Expected tech_deviation_table (keyword should win over block_type fallback), "
        f"got {result}"
    )
    assert result["matched_by"] == "keyword"


def test_block_type_fallback_only_when_no_keyword():
    """无 keyword 命中时 block_type fallback 应正常生效。"""
    clf = DocTypeClassifier()
    result = clf.classify({
        "title": "附件3.无任何已知类型的奇怪标题",
        "block_type": "legal_rep",
        "metadata": {"paragraphs": [], "tables": [], "anchors": []},
    })
    # 应返回 authorization_letter（block_types 含 'legal_rep'）或其他能命中 '附件' 的 keyword
    # 关键是确保 matched_by 为 'block_type' 或 'keyword'，不是 'fallback'
    assert result["matched_by"] in {"block_type", "keyword"}, (
        f"Expected matched_by in (block_type, keyword), got {result}"
    )


def test_first_block_type_match_takes_priority_when_no_keyword():
    """无 keyword 命中且多个 doc_type 的 block_types 都包含此 block_type 时，取第一个匹配的。"""
    clf = DocTypeClassifier()
    # 完全无 keyword 命中的 title + block_type 仅匹配 block_types
    result = clf.classify({
        "title": "完全奇怪的章节",
        "block_type": "authorization",
        "metadata": {"paragraphs": [], "tables": [], "anchors": []},
    })
    # 'authorization' 仅命中 authorization_letter.block_types
    assert result["doc_type"] == "authorization_letter"
    assert result["matched_by"] == "block_type"


def test_fallback_when_nothing_matches():
    """无任何匹配时返回 fallback_anchor_fill。"""
    clf = DocTypeClassifier()
    result = clf.classify({
        "title": "无任何关键词",
        "block_type": "unknown_block_type",
        "metadata": {"paragraphs": [], "tables": [], "anchors": []},
    })
    assert result["doc_type"] == "fallback_anchor_fill"
    assert result["matched_by"] == "fallback"
