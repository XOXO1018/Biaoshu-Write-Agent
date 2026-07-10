from __future__ import annotations

from typing import Any

from app.generation.keyword_registry import build_keyword_rules


class DocTypeClassifier:
    _KEYWORD_RULES = build_keyword_rules()

    def classify(self, block: dict[str, Any] | Any) -> dict[str, Any]:
        title = str(self._read(block, "title") or "")
        block_type = str(self._read(block, "block_type") or "")
        metadata = self._read(block, "metadata") or {}
        body_text = self._collect_metadata_text(metadata)
        corpus = " ".join(filter(None, [title, block_type, body_text]))

        best_match = None
        best_match_len = 0
        best_match_in_title = False
        block_type_fallback = None  # 第一个命中的 block_type fallback，循环结束后 keyword 仍未命中才用

        for doc_type, keywords, block_types in self._KEYWORD_RULES:
            matched_keywords = [keyword for keyword in keywords if keyword in corpus]
            if matched_keywords:
                max_keyword_len = max(len(kw) for kw in matched_keywords)
                in_title = any(kw in title for kw in matched_keywords)
                # 标题命中优先于正文命中；同级别时选最长关键词
                if (in_title and not best_match_in_title) or \
                   (in_title == best_match_in_title and max_keyword_len > best_match_len):
                    best_match = {
                        "doc_type": doc_type,
                        "confidence": 0.98,
                        "matched_by": "keyword",
                        "matched_keywords": matched_keywords,
                    }
                    best_match_len = max_keyword_len
                    best_match_in_title = in_title
            if block_type in block_types and block_type_fallback is None:
                block_type_fallback = {
                    "doc_type": doc_type,
                    "confidence": 0.82,
                    "matched_by": "block_type",
                    "matched_keywords": [block_type],
                }

        if best_match:
            return best_match
        if block_type_fallback:
            return block_type_fallback

        return {
            "doc_type": "fallback_anchor_fill",
            "confidence": 0.2,
            "matched_by": "fallback",
            "matched_keywords": [],
        }

    def _collect_metadata_text(self, metadata: dict[str, Any]) -> str:
        parts: list[str] = []
        for paragraph in metadata.get("paragraphs", []):
            parts.append(paragraph.get("raw_text") or paragraph.get("text") or "")
        for anchor in metadata.get("anchors", []):
            parts.append(anchor.get("text") or "")
        for table in metadata.get("tables", []):
            rows = table.get("rows", [])
            parts.append(" ".join(cell for row in rows for cell in row if cell))
        return " ".join(part for part in parts if part)

    def _read(self, block: dict[str, Any] | Any, field_name: str) -> Any:
        if isinstance(block, dict):
            return block.get(field_name)
        return getattr(block, field_name, None)
