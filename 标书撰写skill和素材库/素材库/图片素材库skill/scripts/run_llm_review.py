#!/usr/bin/env python3
import argparse
import json
import mimetypes
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from path_resolver import resolve_paths

QUEUE_PATH = Path()
RUNS_DIR = Path()
LATEST_RESULTS_PATH = Path()
LATEST_SUMMARY_PATH = Path()
LIBRARY_ROOT = Path()

DEFAULT_MODEL = "claude-sonnet-4-6"
QWEN_MODELS = {"qwen3.5-plus", "qwen-vl-plus", "qwen-vl-max", "qwen-plus", "qwen-max"}

SCHEMA = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {
            "llm_content": {"type": "string"},
            "llm_sub_category": {"type": "string"},
            "llm_subject_name": {"type": "string"},
            "llm_category": {"type": "string"},
            "llm_usage_type": {"type": "string"},
            "llm_doc_type": {"type": "string"},
            "llm_version_tag": {"type": "string"},
            "llm_recommended": {"type": "boolean"},
            "llm_confidence": {"type": "number"},
            "manual_check_required": {"type": "boolean"},
            "llm_review_result": {"type": "string"},
            "certificate_number": {"type": "string"},
            "issuer": {"type": "string"},
            "valid_to": {"type": "string"},
            "scope": {"type": "string"},
            "platform_name": {"type": "string"},
            "query_result": {"type": "string"},
            "page_role": {"type": "string"},
            "evidence": {
                "type": "array",
                "items": {"type": "string"}
            },
            "extracted_fields": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "field_name": {"type": "string"},
                        "field_label": {"type": "string"},
                        "value": {"type": "string"},
                        "confidence": {"type": "number"},
                        "source_location": {"type": "string"}
                    },
                    "required": ["field_name", "field_label", "value", "confidence"]
                }
            }
        },
        "required": [
            "llm_content",
            "llm_sub_category",
            "llm_subject_name",
            "llm_category",
            "llm_usage_type",
            "llm_doc_type",
            "llm_version_tag",
            "llm_recommended",
            "llm_confidence",
            "manual_check_required",
            "llm_review_result",
            "certificate_number",
            "issuer",
            "valid_to",
            "scope",
            "platform_name",
            "query_result",
            "page_role",
            "evidence",
            "extracted_fields"
        ],
        "additionalProperties": False
    }
}


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not path.exists():
        return rows
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def image_media_type(path: Path) -> str:
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "image/png"


def resolve_item_path(item: Dict[str, Any]) -> Path:
    rel = item.get("library_relative_path") or item.get("relative_path") or ""
    if rel:
        return LIBRARY_ROOT / Path(str(rel).replace("\\", "/"))
    fallback = item.get("path") or item.get("path_snapshot") or ""
    return Path(fallback)


def build_system_prompt() -> str:
    return (
        "你是标书图片素材复判助手。"
        "你的任务是根据图片内容本身，校正当前的图片语义。"
        "你只做结构化判断，不做长篇解释。"
        "重点判断：这张图到底是什么、当前content/sub_category/subject_name是否准确、是否推荐用于投标、是否还需要人工确认。"
        "对于证书类图片，必须采用保守策略：只有当字段在主文区或清晰打印区明确可读时才填写。"
        "如果认证机构、证书编号、有效期不清晰、被印章遮挡、靠近印章、边缘截断、或你不能高把握确认，必须填写“待人工确认”。"
        "严禁根据行业常识、历史经验、相似证书、模糊印章、半遮挡小字去猜测认证机构。"
        "如果字段可能受印章干扰，即使你觉得大概率正确，也必须写“待人工确认”。"
        "当字段存在不确定性时，应提高 manual_check_required。"
    )


def build_user_text(item: Dict[str, Any]) -> str:
    reasons = item.get("review_reason", [])
    if isinstance(reasons, list):
        reason_text = "；".join(reasons)
    else:
        reason_text = str(reasons)
    return (
        "请复判这张图片，并输出 JSON。\n\n"
        f"当前记录：\n"
        f"- image_id: {item.get('image_id', '')}\n"
        f"- image_name: {item.get('image_name', '')}\n"
        f"- path: {item.get('path', '')}\n"
        f"- category: {item.get('category', '')}\n"
        f"- rule_category: {item.get('rule_category', '')}\n"
        f"- sub_category: {item.get('sub_category', '')}\n"
        f"- rule_usage_type: {item.get('rule_usage_type', item.get('usage_type', ''))}\n"
        f"- subject_name: {item.get('subject_name', '')}\n"
        f"- rule_subject_name: {item.get('rule_subject_name', item.get('subject_name', ''))}\n"
        f"- usage_type: {item.get('usage_type', '')}\n"
        f"- content: {item.get('content', '')}\n"
        f"- reference_doc: {item.get('reference_doc', '')}\n"
        f"- review_priority: {item.get('review_priority', '')}\n"
        f"- review_reason: {reason_text}\n\n"
        "输出要求：\n"
        "1. llm_content：给出更准确、简洁、可直接入索引的内容描述。\n"
        "2. llm_sub_category：给出更准确的子类。\n"
        "3. llm_subject_name：给出更准确的主体名。\n"
        "4. llm_category：给出更合理的一级类别目录。\n"
        "5. llm_usage_type：给出更合理的用途类型。\n"
        "6. llm_doc_type：若能判断文档类型则填写，否则空字符串。\n"
        "7. llm_version_tag：如能判断已调整/未调整/待确认则填写，否则空字符串。\n"
        "8. llm_recommended：是否推荐自动用于投标。\n"
        "9. llm_confidence：0到1。\n"
        "10. manual_check_required：是否仍需人工确认。\n"
        "11. llm_review_result：一句话总结。\n"
        "12. certificate_number：若在主文区或清晰打印区明确可见则填写；否则必须写“待人工确认”。\n"
        "13. issuer：只有在主文区或清晰打印区明确可见且不受印章干扰时才填写；否则必须写“待人工确认”。\n"
        "14. valid_to：若在主文区或清晰打印区明确可见则填写；否则必须写”待人工确认”。\n"
        "15. scope：若为认证证书，请填写认证范围/覆盖范围；否则写空字符串。\n"
        "16. platform_name：若为信用截图，请填写平台名；否则写”待人工确认”。\n"
        "17. query_result：若为信用截图，请填写无记录/生效中/待人工确认等；否则写”待人工确认”。\n"
        "18. page_role：若为合同页，请填写封面或首页/关键条款页/签章页/补充页；否则写”待人工确认”。\n"
        "19. evidence：列出图片中能支撑你判断的关键词或可见证据。\n"
        "20. extracted_fields：提取图片中所有可见的结构化信息字段，返回数组，每个元素包含：\n"
        "   - field_name：英文字段名（如 education, school, major, position, initial_practice_date, registration_number, valid_to, gender, ethnicity, birthplace, political_status, degree, title_level, practice_registration_number 等）\n"
        "   - field_label：中文标签（如 最高学历, 毕业院校, 所学专业, 职务, 初始执业时间）\n"
        "   - value：字段值（必须严格照抄图片原文，禁止推测或补充不存在的信息）\n"
        "   - confidence：该字段提取的置信度 0-1\n"
        "   - source_location：该信息在图片中的位置描述\n"
        "   重要规则：\n"
        "   - 只提取图片中明确可见、可读的信息，看不到或字段为空的不要编造\n"
        "   - 如果图片是协会查验截图/注册信息页面，通常包含姓名、性别、籍贯、民族、政治面貌、毕业院校、最高学历、学位、所学专业、职务、职称级别、初始执业时间、资格证书号、执业登记号等字段，请逐一提取\n"
        "   - 如果图片是身份证，提取姓名、性别、民族、出生日期、住址\n"
        "   - 如果图片是资格证书，提取证书名称、证书编号、持证人、发证日期等\n"
        "   - 如果某个字段在图片中存在但值为空白，field_name 仍然填写，value 填空字符串，confidence 填 0.5\n"
    )


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def build_writeback_suggestions(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    suggestions: List[Dict[str, Any]] = []
    compare_fields = [
        ("content", "llm_content"),
        ("sub_category", "llm_sub_category"),
        ("subject_name", "llm_subject_name"),
        ("recommended", "llm_recommended"),
        ("certificate_number", "certificate_number"),
        ("issuer", "issuer"),
        ("valid_to", "valid_to"),
        ("platform_name", "platform_name"),
        ("query_result", "query_result"),
        ("page_role", "page_role"),
    ]

    structured_defaults = {
        "certificate_number": "待人工确认",
        "issuer": "待人工确认",
        "valid_to": "待人工确认",
        "platform_name": "待人工确认",
        "query_result": "待人工确认",
        "page_role": "待人工确认",
    }

    for row in results:
        field_suggestions = []
        manual = bool(row.get("manual_check_required"))
        confidence = float(row.get("llm_confidence", 0) or 0)
        for old_key, new_key in compare_fields:
            old_value = row.get(old_key, structured_defaults.get(new_key))
            new_value = row.get(new_key)
            if new_value is None:
                continue
            if old_value == new_value:
                continue

            decision = "manual_review"
            reason = "默认人工确认"
            if new_key in structured_defaults:
                if manual:
                    decision = "manual_review"
                    reason = "结构化字段需人工确认"
                elif confidence >= 0.95 and new_value not in {"待人工确认", ""}:
                    decision = "safe_writeback"
                    reason = "结构化字段且置信度高"
                elif new_value in {"待人工确认", ""}:
                    decision = "skip"
                    reason = "新值仍不确定，不建议回写"
            else:
                if not manual and confidence >= 0.95:
                    decision = "safe_writeback"
                    reason = "语义字段置信度高"
                elif confidence >= 0.85:
                    decision = "manual_review"
                    reason = "语义字段有价值但建议人工确认"
                else:
                    decision = "skip"
                    reason = "置信度偏低"

            field_suggestions.append({
                "field": new_key,
                "old": old_value,
                "new": new_value,
                "decision": decision,
                "reason": reason,
            })

        suggestions.append({
            "image_id": row.get("image_id"),
            "image_name": row.get("image_name"),
            "path": row.get("path"),
            "resolved_path": row.get("resolved_path") or row.get("path"),
            "library_relative_path": row.get("library_relative_path") or row.get("relative_path", ""),
            "manual_check_required": manual,
            "llm_confidence": confidence,
            "llm_review_status": row.get("llm_review_status"),
            "field_suggestions": field_suggestions,
        })
    return suggestions


def render_writeback_markdown(suggestions: List[Dict[str, Any]], batch_name: str) -> str:
    lines = [
        f"# 安全回写建议 - {batch_name}",
        "",
        "> 本文件用于决定哪些复判字段可以回写、哪些必须人工确认。",
        "",
    ]
    for item in suggestions:
        lines.extend([
            f"## {item.get('image_name', '')}",
            f"- 路径：{item.get('resolved_path') or item.get('path', '')}",
            f"- 复判状态：{item.get('llm_review_status', '')}",
            f"- manual_check_required：{item.get('manual_check_required', '')}",
            f"- llm_confidence：{item.get('llm_confidence', '')}",
        ])
        field_suggestions = item.get("field_suggestions", [])
        if not field_suggestions:
            lines.append("- 回写建议：无变化")
        else:
            lines.append("- 回写建议：")
            for fs in field_suggestions:
                lines.append(f"  - {fs['field']}: {fs['old']} -> {fs['new']} [{fs['decision']}] ({fs['reason']})")
        lines.append("")
    return "\n".join(lines)


def build_batch_paths(batch_name: str) -> Dict[str, Path]:
    batch_dir = RUNS_DIR / batch_name
    return {
        "dir": batch_dir,
        "results": batch_dir / "results.jsonl",
        "summary": batch_dir / "summary.json",
        "diff_json": batch_dir / "diff_report.json",
        "diff_md": batch_dir / "diff_report.md",
        "writeback_json": batch_dir / "writeback_suggestions.json",
        "writeback_md": batch_dir / "writeback_suggestions.md",
    }


def build_diff_report(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    diffs: List[Dict[str, Any]] = []
    compare_fields = [
        ("content", "llm_content"),
        ("sub_category", "llm_sub_category"),
        ("subject_name", "llm_subject_name"),
        ("recommended", "llm_recommended"),
        ("certificate_number", "certificate_number"),
        ("issuer", "issuer"),
        ("valid_to", "valid_to"),
        ("platform_name", "platform_name"),
        ("query_result", "query_result"),
        ("page_role", "page_role"),
    ]
    for row in results:
        field_changes = []
        for old_key, new_key in compare_fields:
            old_value = row.get(old_key, "待人工确认" if new_key in {"certificate_number", "issuer", "valid_to", "platform_name", "query_result", "page_role"} else None)
            new_value = row.get(new_key)
            if new_value is None:
                continue
            if old_value != new_value:
                field_changes.append({
                    "field": new_key,
                    "old": old_value,
                    "new": new_value,
                })
        diffs.append({
            "image_id": row.get("image_id"),
            "image_name": row.get("image_name"),
            "path": row.get("path"),
            "resolved_path": row.get("resolved_path") or row.get("path"),
            "library_relative_path": row.get("library_relative_path") or row.get("relative_path", ""),
            "llm_review_status": row.get("llm_review_status"),
            "manual_check_required": row.get("manual_check_required"),
            "llm_confidence": row.get("llm_confidence"),
            "changes": field_changes,
        })
    return diffs


def render_diff_markdown(diffs: List[Dict[str, Any]], batch_name: str) -> str:
    lines = [
        f"# 复判差异报告 - {batch_name}",
        "",
        "> 对比原始索引字段与大模型复判字段，供人工审核与后续安全回写。",
        "",
    ]
    for item in diffs:
        lines.extend([
            f"## {item.get('image_name', '')}",
            f"- 路径：{item.get('resolved_path') or item.get('path', '')}",
            f"- 复判状态：{item.get('llm_review_status', '')}",
            f"- manual_check_required：{item.get('manual_check_required', '')}",
            f"- llm_confidence：{item.get('llm_confidence', '')}",
        ])
        changes = item.get("changes", [])
        if not changes:
            lines.append("- 字段变化：无")
        else:
            lines.append("- 字段变化：")
            for change in changes:
                lines.append(f"  - {change['field']}: {change['old']} -> {change['new']}")
        lines.append("")
    return "\n".join(lines)


def load_image_block(path: Path) -> Dict[str, Any]:
    data = path.read_bytes()
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": image_media_type(path),
            "data": data.encode("base64") if False else None,
        },
    }


def encode_image_source(path: Path) -> Dict[str, Any]:
    import base64
    data = base64.b64encode(path.read_bytes()).decode("utf-8")
    return {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": image_media_type(path),
            "data": data,
        },
    }


def extract_text_content(response: Any) -> str:
    texts: List[str] = []
    for block in getattr(response, "content", []) or []:
        if getattr(block, "type", None) == "text":
            texts.append(getattr(block, "text", ""))
    return "\n".join(t for t in texts if t)


def extract_json_payload(raw_text: str) -> Optional[Dict[str, Any]]:
    raw_text = (raw_text or "").strip()
    if not raw_text:
        return None
    try:
        return json.loads(raw_text)
    except Exception:
        start = raw_text.find("{")
        end = raw_text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(raw_text[start : end + 1])
            except Exception:
                return None
    return None


def normalize_certificate_fields(payload: Dict[str, Any], item: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(payload)
    evidence = " ".join(result.get("evidence", []) or [])
    usage_type = str(item.get("usage_type", "") or "")
    qualification_usage_types = {"资质证书", "房地产估价机构备案证书", "资产评估机构登记备案公告", "资产评估机构变更备案公告", "土地评估机构备案函", "土地估价机构信用等级证书"}
    if usage_type not in qualification_usage_types:
        return result

    def clear_if_untrusted(field_name: str, markers: List[str]) -> None:
        value = str(result.get(field_name, "") or "").strip()
        if not value:
            result[field_name] = "待人工确认"
            return
        lowered_evidence = evidence.lower()
        if field_name == "issuer" and any(marker in lowered_evidence for marker in ["印章", "盖章", "章", "二维码旁", "底部左侧"]):
            result[field_name] = "待人工确认"
            return
        if value != "待人工确认" and not any(marker in evidence for marker in markers):
            result[field_name] = "待人工确认"

    clear_if_untrusted("certificate_number", ["注册号", "证书编号", "编号"])
    clear_if_untrusted("issuer", ["认证有限公司", "认证机构", "发证机关", "颁发"])
    clear_if_untrusted("valid_to", ["有效期", "有效期至", "至20", "有效日期"])
    return result


def normalize_credit_fields(payload: Dict[str, Any], item: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(payload)
    evidence = " ".join(result.get("evidence", []) or [])
    usage_type = str(item.get("usage_type", "") or "")
    if usage_type != "信用截图":
        result["platform_name"] = result.get("platform_name", "待人工确认") or "待人工确认"
        result["query_result"] = result.get("query_result", "待人工确认") or "待人工确认"
        return result

    platform = str(result.get("platform_name", "") or "").strip()
    if not platform or not any(k in evidence for k in ["信用中国", "政府采购网", "企业信用公示", "中介超市"]):
        result["platform_name"] = "待人工确认"

    query_result = str(result.get("query_result", "") or "").strip()
    if not query_result or not any(k in evidence for k in ["无记录", "生效中", "异常", "严重违法"]):
        result["query_result"] = "待人工确认"

    return result


def normalize_contract_fields(payload: Dict[str, Any], item: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(payload)
    evidence = " ".join(result.get("evidence", []) or [])
    usage_type = str(item.get("usage_type", "") or "")
    if usage_type != "业绩合同页":
        result["page_role"] = result.get("page_role", "待人工确认") or "待人工确认"
        return result

    page_role = str(result.get("page_role", "") or "").strip()
    if not page_role:
        result["page_role"] = "待人工确认"
    elif page_role != "待人工确认":
        supported = ["封面", "首页", "条款", "签章", "补充"]
        if not any(k in page_role for k in supported):
            result["page_role"] = "待人工确认"
        elif ("签章" in page_role or "补充" in page_role) and not any(k in evidence for k in ["盖章", "签字", "双方", "公章", "签章"]):
            result["page_role"] = "待人工确认"
    return result


def normalize_defaults(payload: Dict[str, Any], item: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(payload)
    usage_type = str(item.get("usage_type", "") or "")
    qualification_usage_types = {"资质证书", "房地产估价机构备案证书", "资产评估机构登记备案公告", "资产评估机构变更备案公告", "土地评估机构备案函", "土地估价机构信用等级证书"}
    if usage_type not in qualification_usage_types:
        result["certificate_number"] = result.get("certificate_number", "待人工确认") or "待人工确认"
        result["issuer"] = result.get("issuer", "待人工确认") or "待人工确认"
        result["valid_to"] = result.get("valid_to", "待人工确认") or "待人工确认"
    if usage_type != "信用截图":
        result["platform_name"] = result.get("platform_name", "待人工确认") or "待人工确认"
        result["query_result"] = result.get("query_result", "待人工确认") or "待人工确认"
    if usage_type != "业绩合同页":
        result["page_role"] = result.get("page_role", "待人工确认") or "待人工确认"
    return result


def build_structured_review_fields(item: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    usage_type = str(item.get("usage_type", "") or "")
    seed_fields = item.get("structured_fields", {}) or {}
    review_required = bool(payload.get("manual_check_required"))
    is_qualification = usage_type in {"资质证书", "房地产估价机构备案证书", "资产评估机构登记备案公告", "资产评估机构变更备案公告", "土地评估机构备案函", "土地估价机构信用等级证书"}

    def merge_field(field_name: str, fallback_value: str = "") -> Dict[str, Any]:
        seed = seed_fields.get(field_name, {}) or {}
        value = str(payload.get(field_name, "") or fallback_value or "")
        if field_name == "doc_title":
            value = str(seed.get("value", item.get("sub_category", item.get("subject_name", usage_type))) or "")
        status = "confirmed"
        source = "llm_visual"
        if field_name == "doc_title":
            status = seed.get("field_status", "seeded") or "seeded"
            source = seed.get("extraction_source", "rule_seed") or "rule_seed"
        elif not value or value in {"待人工确认", "待补充", ""}:
            status = "needs_review"
            source = "manual_pending"
        elif review_required:
            status = "needs_review"
            source = "llm_visual"
        elif seed and seed.get("value") and seed.get("value") != value and seed.get("field_status") in {"seeded", "confirmed"}:
            status = "conflicted"
            source = "llm_visual"
        elif seed and seed.get("value") == value and seed.get("field_status") in {"seeded", "confirmed"}:
            status = "confirmed"
            source = "rule_seed_verified_by_llm"
        evidence = payload.get("evidence", []) or []
        return {
            "value": value,
            "field_status": status,
            "extraction_source": source,
            "evidence": evidence,
        }

    # 资质证书类：保留原有固定字段逻辑
    if is_qualification:
        result = {
            "doc_title": merge_field("doc_title"),
            "certificate_number": merge_field("certificate_number"),
            "issuer": merge_field("issuer"),
            "valid_to": merge_field("valid_to"),
            "scope": merge_field("scope"),
        }
    else:
        result = dict(seed_fields)

    # 所有类型：处理 extracted_fields 动态字段
    for ef in payload.get("extracted_fields", []):
        fname = ef.get("field_name", "")
        if not fname or fname in result:
            continue
        conf = float(ef.get("confidence", 0))
        val = str(ef.get("value", ""))
        if not val or val in {"待人工确认", "待补充", ""}:
            status = "needs_review"
        elif conf >= 0.9 and not review_required:
            status = "confirmed"
        else:
            status = "needs_review"
        result[fname] = {
            "value": val,
            "field_status": status,
            "extraction_source": "llm_visual",
            "evidence": [ef.get("source_location", "")],
        }

    return result


def review_one(client: Any, model: str, item: Dict[str, Any], max_tokens: int, use_openai: bool = False) -> Dict[str, Any]:
    image_path = resolve_item_path(item)
    if not image_path.exists():
        return {
            **item,
            "resolved_path": str(image_path),
            "llm_review_status": "missing_file",
            "llm_review_result": "图片文件不存在，无法复判",
        }

    if use_openai:
        # OpenAI SDK 路径（千问等兼容端点）
        import base64
        img_data = base64.b64encode(image_path.read_bytes()).decode("utf-8")
        media = image_media_type(image_path)
        data_url = f"data:{media};base64,{img_data}"
        messages = [
            {"role": "system", "content": build_system_prompt()},
            {"role": "user", "content": [
                {"type": "text", "text": build_user_text(item)},
                {"type": "image_url", "image_url": {"url": data_url}},
            ]},
        ]
        response = client.chat.completions.create(
            model=model,
            max_tokens=max_tokens,
            messages=messages,
            response_format={"type": "json_object"},
        )
        raw_text = response.choices[0].message.content or ""
    else:
        # Anthropic SDK 路径
        content = [
            {"type": "text", "text": build_user_text(item)},
            encode_image_source(image_path),
        ]
        response = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=build_system_prompt(),
            messages=[{"role": "user", "content": content}],
        )
        raw_text = extract_text_content(response)
    payload = extract_json_payload(raw_text)
    if not payload:
        return {
            **item,
            "llm_review_status": "invalid_output",
            "llm_review_result": raw_text[:500],
        }

    payload = normalize_defaults(payload, item)
    payload = normalize_certificate_fields(payload, item)
    payload = normalize_credit_fields(payload, item)
    payload = normalize_contract_fields(payload, item)
    structured_fields = build_structured_review_fields(item, payload)
    needs_review = bool(payload.get("manual_check_required")) or any(
        (structured_fields.get(k, {}) or {}).get("field_status") in {"needs_review", "conflicted", "missing"}
        for k in structured_fields
    )

    return {
        **item,
        "resolved_path": str(image_path),
        "llm_review_status": "reviewed",
        "needs_review": needs_review,
        "structured_fields": structured_fields,
        **payload,
    }


def match_filters(item: Dict[str, Any], args: argparse.Namespace) -> bool:
    def text(value: Any) -> str:
        return str(value or "")

    if args.priority != "all" and item.get("review_priority") != args.priority:
        return False
    if args.category and text(item.get("category")) != args.category:
        return False
    if args.usage_type and text(item.get("usage_type")) != args.usage_type:
        return False
    if args.reference_doc and text(item.get("reference_doc")) != args.reference_doc:
        return False
    if args.subject_name and args.subject_name not in text(item.get("subject_name")):
        return False
    if args.image_name_keyword and args.image_name_keyword not in text(item.get("image_name")):
        return False
    return True


def main() -> None:
    global QUEUE_PATH, RUNS_DIR, LATEST_RESULTS_PATH, LATEST_SUMMARY_PATH, LIBRARY_ROOT

    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--priority", choices=["high", "medium", "low", "all"], default="high")
    parser.add_argument("--batch-name", dest="batch_name", default="")
    parser.add_argument("--category", default="")
    parser.add_argument("--usage-type", dest="usage_type", default="")
    parser.add_argument("--reference-doc", dest="reference_doc", default="")
    parser.add_argument("--subject-name", dest="subject_name", default="")
    parser.add_argument("--image-name-keyword", dest="image_name_keyword", default="")
    parser.add_argument("--source", choices=["queue", "registry"], default="queue",
                        help="数据来源：queue 从 review queue 读取，registry 从主索引读取（适用于 queue 中没有的记录）")
    parser.add_argument("--max-tokens", type=int, default=0)
    parser.add_argument("--base-url", default="")
    parser.add_argument("--manifest", default="")
    parser.add_argument("--root", default="")
    parser.add_argument("--data-root", dest="data_root", default="")
    args = parser.parse_args()

    resolved = resolve_paths(
        manifest_path=args.manifest or None,
        library_root=args.root or None,
        data_root=args.data_root or None,
    )

    # 从 manifest 读取 llm_classification 配置
    llm_config = {}
    if resolved.manifest_path and resolved.manifest_path.exists():
        _manifest = json.loads(resolved.manifest_path.read_text(encoding="utf-8"))
        llm_config = _manifest.get("llm_classification", {})

    LIBRARY_ROOT = resolved.library_root
    QUEUE_PATH = resolved.indexes_root / "llm_review_queue.jsonl"
    RUNS_DIR = resolved.runs_root
    LATEST_RESULTS_PATH = resolved.indexes_root / "llm_review_results.jsonl"
    LATEST_SUMMARY_PATH = resolved.indexes_root / "llm_review_results_summary.json"

    # 优先级：命令行参数 > manifest 配置 > 环境变量
    model = (
        args.model.strip()
        or llm_config.get("model", "").strip()
        or os.environ.get("ANTHROPIC_MODEL", "").strip()
        or "claude-sonnet-4-6"
    )

    # 判断是否使用 OpenAI SDK（千问等兼容端点）
    use_openai = any(model.startswith(prefix) for prefix in ("qwen", ))

    api_key = (
        llm_config.get("api_key", "").strip()
        or os.environ.get("ANTHROPIC_API_KEY", "").strip()
        or os.environ.get("ANTHROPIC_AUTH_TOKEN", "").strip()
    )
    if not api_key:
        raise SystemExit("未检测到 API Key：请在 manifest.json 的 llm_classification.api_key 中配置，或设置 ANTHROPIC_API_KEY 环境变量")

    base_url = (
        args.base_url.strip()
        or llm_config.get("base_url", "").strip()
        or os.environ.get("ANTHROPIC_BASE_URL", "").strip()
    )

    max_tokens = args.max_tokens or llm_config.get("max_tokens", 1200)

    if args.source == "registry":
        registry_path = resolved.indexes_root / "image_registry.jsonl"
        queue = load_jsonl(registry_path)
    else:
        queue = load_jsonl(QUEUE_PATH)
    queue = [item for item in queue if match_filters(item, args)]
    queue = queue[: args.limit]

    batch_name = args.batch_name.strip() or datetime.now().strftime("%Y%m%d_%H%M%S")
    batch_paths = build_batch_paths(batch_name)

    if use_openai:
        from openai import OpenAI
        client_kwargs: Dict[str, Any] = {"api_key": api_key}
        if base_url:
            client_kwargs["base_url"] = base_url
        client = OpenAI(**client_kwargs)
    else:
        import anthropic
        client_kwargs: Dict[str, Any] = {"api_key": api_key}
        if base_url:
            client_kwargs["base_url"] = base_url
        client = anthropic.Anthropic(**client_kwargs)

    results: List[Dict[str, Any]] = []
    for item in queue:
        try:
            result = review_one(client, model, item, max_tokens, use_openai=use_openai)
        except Exception as exc:
            result = {
                **item,
                "llm_review_status": "request_failed",
                "llm_review_result": str(exc),
            }
        results.append(result)

    diffs = build_diff_report(results)
    writeback_suggestions = build_writeback_suggestions(results)
    summary = {
        "batch_name": batch_name,
        "batch_dir": str(batch_paths["dir"]),
        "manifest_path": str(resolved.manifest_path) if resolved.manifest_path else "",
        "library_root": str(LIBRARY_ROOT),
        "queue_path": str(QUEUE_PATH),
        "model": model,
        "processed": len(results),
        "priority": args.priority,
        "category": args.category,
        "usage_type": args.usage_type,
        "reference_doc": args.reference_doc,
        "subject_name": args.subject_name,
        "image_name_keyword": args.image_name_keyword,
        "reviewed": sum(1 for r in results if r.get("llm_review_status") == "reviewed"),
        "invalid_output": sum(1 for r in results if r.get("llm_review_status") == "invalid_output"),
        "request_failed": sum(1 for r in results if r.get("llm_review_status") == "request_failed"),
        "missing_file": sum(1 for r in results if r.get("llm_review_status") == "missing_file"),
        "changed_items": sum(1 for d in diffs if d.get("changes")),
    }

    write_jsonl(batch_paths["results"], results)
    write_jsonl(LATEST_RESULTS_PATH, results)
    batch_paths["summary"].write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    LATEST_SUMMARY_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    batch_paths["diff_json"].write_text(json.dumps(diffs, ensure_ascii=False, indent=2), encoding="utf-8")
    write_text(batch_paths["diff_md"], render_diff_markdown(diffs, batch_name))
    batch_paths["writeback_json"].write_text(json.dumps(writeback_suggestions, ensure_ascii=False, indent=2), encoding="utf-8")
    write_text(batch_paths["writeback_md"], render_writeback_markdown(writeback_suggestions, batch_name))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
