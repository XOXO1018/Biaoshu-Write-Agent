#!/usr/bin/env python3
from __future__ import annotations

import json
import mimetypes
import re
from pathlib import Path
from typing import Any, Dict, List

HIGH_VALUE_USAGE_TYPES = {
    "资质证书",
    "房地产估价机构备案证书",
    "资产评估机构登记备案公告",
    "资产评估机构变更备案公告",
    "土地评估机构备案函",
    "土地估价机构信用等级证书",
    "信用截图",
    "业绩合同页",
    "财务报告页",
    "人员社保证明",
    "人员身份证",
    "人员资格证书",
}

CLASSIFICATION_SCHEMA = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {
            "llm_category": {"type": "string"},
            "llm_usage_type": {"type": "string"},
            "llm_sub_category": {"type": "string"},
            "llm_subject_name": {"type": "string"},
            "llm_doc_type": {"type": "string"},
            "llm_version_tag": {"type": "string"},
            "llm_recommended": {"type": "boolean"},
            "llm_confidence": {"type": "number"},
            "manual_check_required": {"type": "boolean"},
            "llm_review_result": {"type": "string"},
            "evidence": {
                "type": "array",
                "items": {"type": "string"}
            }
        },
        "required": [
            "llm_category",
            "llm_usage_type",
            "llm_sub_category",
            "llm_subject_name",
            "llm_doc_type",
            "llm_version_tag",
            "llm_recommended",
            "llm_confidence",
            "manual_check_required",
            "llm_review_result",
            "evidence"
        ],
        "additionalProperties": False
    }
}


def image_media_type(path: Path) -> str:
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "image/png"


def build_rule_classification(record: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "rule_category": record.get("category", ""),
        "rule_usage_type": record.get("usage_type", ""),
        "rule_sub_category": record.get("sub_category", ""),
        "rule_subject_name": record.get("subject_name", ""),
        "rule_doc_type": record.get("doc_type", ""),
        "rule_recommended": record.get("recommended", False),
        "rule_confidence": float(record.get("rule_confidence", 0.95) or 0.95),
        "rule_reasons": list(record.get("rule_reasons", [])),
    }


def should_send_to_llm_classification(record: Dict[str, Any]) -> bool:
    usage_type = str(record.get("usage_type", "") or "")
    image_name = str(record.get("image_name", "") or "").lower()
    reasons = list(record.get("review_reason", []) or [])

    if record.get("category") == "_待人工确认":
        return True
    if usage_type in HIGH_VALUE_USAGE_TYPES:
        return True
    if image_name.startswith(("wechat", "img_", "image_")):
        return True
    if any("分类" in r or "待审核" in r for r in reasons):
        return True
    return False


def build_classification_prompt(item: Dict[str, Any]) -> str:
    reasons = item.get("review_reason", []) or []
    reason_text = "；".join(reasons) if isinstance(reasons, list) else str(reasons)
    return (
        "你是标书素材分类裁决助手。你根据图片内容本身和当前规则初筛结果，给出更合理的分类裁决。"
        "分类必须保守，不确定时必须要求人工确认。"
        "对于财务报告，要特别判断是否属于财务审计报告，以及是否能识别已调整/未调整版本。"
        "严禁输出 schema 之外的任何字段。"
        "若无法确定 usage_type、sub_category、subject_name，请给出最保守但合法的值，不要编造解释性字段。"
        "不要根据模糊 OCR 猜测。\n\n"
        f"当前记录：\n"
        f"- image_name: {item.get('image_name', '')}\n"
        f"- path: {item.get('path', '')}\n"
        f"- rule_category: {item.get('rule_category', item.get('category', ''))}\n"
        f"- rule_usage_type: {item.get('rule_usage_type', item.get('usage_type', ''))}\n"
        f"- rule_subject_name: {item.get('rule_subject_name', item.get('subject_name', ''))}\n"
        f"- review_reason: {reason_text}\n"
        "输出要求：\n"
        "1. llm_category：必须从给定一级类别中选择一个。\n"
        "2. llm_usage_type：必须是当前素材最合理的用途类型；若为财务报告则填‘财务报告页’。\n"
        "3. llm_sub_category：必须给出稳定子类；财务报告至少填‘财务报告分页图’或更细页面角色。\n"
        "4. llm_subject_name：必须给出主体名；财务报告优先形如‘2022年财务审计报告’。\n"
        "5. llm_doc_type：若能判断文档类型则填写，如 financial_report / qualification_certificate / credit_screenshot / contract_page；否则空字符串。\n"
        "6. llm_version_tag：只允许填‘已调整’、‘未调整’或空字符串。\n"
        "7. llm_recommended：是否推荐自动用于投标。\n"
        "8. llm_confidence：0到1的小数。\n"
        "9. manual_check_required：布尔值。\n"
        "10. llm_review_result：一句话总结，不要输出数组或对象。\n"
        "11. evidence：字符串数组，每项只写可见证据短语。\n"
        "请输出 JSON，并且只从以下一级类别中选择最合理的一项："
        "01_营业执照, 02_法定代表人证件, 03_授权代表证件, 04_财务报告, 05_税收证明, 06_社保证明, 07_资质证书, 08_业绩案例, 09_场地租赁证明, 10_信用信息截图, 11_人员简历及证书, 12_评估报告案例, 13_公司制度文件, 14_投标保证金及银行材料, _待人工确认。"
        "\n\n重要：你的回答必须是且只能是一个合法 JSON 对象，不要包含任何 markdown 标记或额外解释文字。"
    )


def extract_text_content(response: Any) -> str:
    texts: List[str] = []
    for block in getattr(response, "content", []) or []:
        if getattr(block, "type", None) == "text":
            texts.append(getattr(block, "text", ""))
    return "\n".join(t for t in texts if t)


def extract_json_payload(raw_text: str) -> Dict[str, Any] | None:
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
                return json.loads(raw_text[start:end + 1])
            except Exception:
                return None
    return None


def normalize_classification_payload(payload: Dict[str, Any], item: Dict[str, Any]) -> Dict[str, Any]:
    result = dict(payload)
    result["llm_category"] = str(
        result.get("llm_category")
        or result.get("final_category")
        or item.get("rule_category", item.get("category", "_待人工确认"))
    )
    result["llm_usage_type"] = str(
        result.get("llm_usage_type")
        or result.get("final_usage_type")
        or item.get("rule_usage_type", item.get("usage_type", ""))
    )
    result["llm_sub_category"] = str(
        result.get("llm_sub_category")
        or result.get("final_sub_category")
        or item.get("sub_category", "")
    )
    result["llm_subject_name"] = str(
        result.get("llm_subject_name")
        or result.get("final_subject_name")
        or item.get("rule_subject_name", item.get("subject_name", ""))
    )
    result["llm_doc_type"] = str(
        result.get("llm_doc_type")
        or result.get("doc_type")
        or item.get("doc_type", "")
    )

    version_sources = [
        result.get("llm_version_tag"),
        result.get("adjusted_status"),
        result.get("adjustment_status"),
        result.get("adjusted_version"),
        result.get("adjusted_version_judgement"),
        result.get("adjusted_status_judgment"),
    ]
    version_text = next((str(v) for v in version_sources if v), "")
    if any(k in version_text for k in ["已调整", "正数"]):
        result["llm_version_tag"] = "已调整"
    elif any(k in version_text for k in ["未调整", "未修改", "负数"]):
        result["llm_version_tag"] = "未调整"
    else:
        result["llm_version_tag"] = ""

    conf_raw = result.get("llm_confidence", result.get("confidence", 0.0))
    if isinstance(conf_raw, str):
        conf_str = conf_raw.strip().lower()
        conf_map = {"high": 0.95, "medium": 0.75, "low": 0.55, "高": 0.95, "中": 0.75, "低": 0.55}
        conf_raw = conf_map.get(conf_str, conf_map.get(conf_raw, 0.0))
    result["llm_confidence"] = float(conf_raw or 0.0)

    manual_sources = [
        result.get("manual_check_required"),
        result.get("need_manual_review"),
        result.get("manual_review_needed"),
        result.get("need_manual_confirmation"),
        result.get("need_manual_check"),
    ]
    result["manual_check_required"] = any(bool(v) for v in manual_sources)

    if "llm_recommended" not in result:
        result["llm_recommended"] = bool(item.get("recommended", False))

    summary = result.get("llm_review_result") or result.get("decision") or result.get("reason") or result.get("decision_reason") or "分类裁决完成"
    if isinstance(summary, list):
        summary = "；".join(str(x) for x in summary)
    result["llm_review_result"] = str(summary)

    evidence = result.get("evidence") or result.get("reason") or result.get("decision_reason") or []
    if isinstance(evidence, str):
        evidence = [evidence]
    elif isinstance(evidence, list):
        evidence = [str(x) for x in evidence]
    else:
        evidence = [str(evidence)] if evidence else []
    result["evidence"] = evidence

    category = result["llm_category"]
    if category == "04_财务报告" and not result["llm_usage_type"]:
        result["llm_usage_type"] = "财务报告页"
    if category == "10_信用信息截图" and not result["llm_usage_type"]:
        result["llm_usage_type"] = "信用截图"
    if category == "08_业绩案例" and not result["llm_usage_type"]:
        result["llm_usage_type"] = "业绩合同页"
    if category == "07_资质证书" and not result["llm_usage_type"]:
        result["llm_usage_type"] = "资质证书"

    if category == "04_财务报告" and not result["llm_subject_name"]:
        stem = Path(str(item.get("image_name", ""))).stem
        match = re.search(r"(20\d{2})", stem)
        result["llm_subject_name"] = f"{match.group(1)}年财务审计报告" if match else "近三年财务报告"

    if category == "04_财务报告" and not result["llm_sub_category"]:
        result["llm_sub_category"] = "财务报告分页图"

    return result


def classify_with_llm(client: Any, model: str, item: Dict[str, Any], image_path: Path, max_tokens: int = 800) -> Dict[str, Any]:
    import base64

    content = [
        {"type": "text", "text": build_classification_prompt(item)},
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": image_media_type(image_path),
                "data": base64.b64encode(image_path.read_bytes()).decode("utf-8"),
            },
        },
    ]
    # 不使用 output_config（千问等第三方 API 可能不支持），改用 prompt 要求 JSON
    kwargs: Dict[str, Any] = dict(
        model=model,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": content}],
    )
    response = client.messages.create(**kwargs)
    payload = extract_json_payload(extract_text_content(response))
    if not payload:
        payload = {
            "manual_check_required": True,
            "llm_confidence": 0.0,
            "llm_review_result": "分类裁决输出无效",
            "llm_category": item.get("rule_category", item.get("category", "_待人工确认")),
            "llm_usage_type": item.get("rule_usage_type", item.get("usage_type", "")),
            "llm_sub_category": item.get("sub_category", ""),
            "llm_subject_name": item.get("rule_subject_name", item.get("subject_name", "")),
            "llm_doc_type": item.get("doc_type", ""),
            "llm_version_tag": "",
            "llm_recommended": item.get("recommended", False),
            "evidence": [],
        }
    return normalize_classification_payload(payload, item)


def apply_final_classification(record: Dict[str, Any], llm_result: Dict[str, Any] | None = None) -> Dict[str, Any]:
    rule = build_rule_classification(record)
    final_category = rule["rule_category"]
    final_usage_type = rule["rule_usage_type"]
    final_sub_category = rule["rule_sub_category"]
    final_subject_name = rule["rule_subject_name"]
    final_doc_type = rule["rule_doc_type"]
    final_recommended = rule["rule_recommended"]
    classification_status = "rule_only"
    classification_source = "rule"
    classification_confidence = float(rule["rule_confidence"] or 0)
    classification_manual_check_required = False
    llm_version_tag = ""

    if llm_result:
        llm_conf = float(llm_result.get("llm_confidence", 0) or 0)
        manual = bool(llm_result.get("manual_check_required"))
        classification_manual_check_required = manual
        llm_version_tag = str(llm_result.get("llm_version_tag", "") or "")
        if not manual and llm_conf >= 0.9:
            final_category = str(llm_result.get("llm_category", final_category) or final_category)
            final_usage_type = str(llm_result.get("llm_usage_type", final_usage_type) or final_usage_type)
            final_sub_category = str(llm_result.get("llm_sub_category", final_sub_category) or final_sub_category)
            final_subject_name = str(llm_result.get("llm_subject_name", final_subject_name) or final_subject_name)
            final_doc_type = str(llm_result.get("llm_doc_type", final_doc_type) or final_doc_type)
            final_recommended = bool(llm_result.get("llm_recommended", final_recommended))
            classification_status = "llm_adjudicated"
            classification_source = "llm"
            classification_confidence = llm_conf
        else:
            classification_status = "needs_classification_review"
            classification_source = "rule"
            classification_confidence = max(classification_confidence, llm_conf)

    merged = dict(record)
    merged.update(rule)
    merged.update({
        "final_category": final_category,
        "final_usage_type": final_usage_type,
        "final_sub_category": final_sub_category,
        "final_subject_name": final_subject_name,
        "final_doc_type": final_doc_type,
        "final_recommended": final_recommended,
        "classification_status": classification_status,
        "classification_source": classification_source,
        "classification_confidence": classification_confidence,
        "classification_manual_check_required": classification_manual_check_required,
        "llm_version_tag": llm_version_tag,
        "needs_classification_review": should_send_to_llm_classification(record) or classification_status == "needs_classification_review",
    })
    return merged
