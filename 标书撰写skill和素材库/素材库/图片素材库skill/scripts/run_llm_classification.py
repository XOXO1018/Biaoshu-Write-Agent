#!/usr/bin/env python3
import argparse
import json
import os
from pathlib import Path
from typing import Any, Dict, List

from path_resolver import resolve_paths
from classification_policy import classify_with_llm
from auto_classify_by_content import pdf_to_images, extract_text_from_image, classify_by_ocr
from auto_ingest import build_ingest_record
from build_image_registry import configure_runtime


def choose_models(requested_model: str) -> List[str]:
    requested_model = (requested_model or "").strip()
    # 只使用用户指定的模型，不 fallback 到其他模型（避免不同 API 端点不兼容）
    if requested_model:
        return [requested_model]
    return ["claude-sonnet-4-6"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="")
    parser.add_argument("--root", default="")
    parser.add_argument("--model", default="")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--max-tokens", type=int, default=0)
    parser.add_argument("--base-url", default="")
    parser.add_argument("--output-results", dest="output_results", default="")
    args = parser.parse_args()

    resolved = resolve_paths(
        manifest_path=args.manifest or None,
        library_root=args.root or None,
    )

    # 从 manifest 读取 llm_classification 配置
    llm_config = {}
    if resolved.manifest_path and resolved.manifest_path.exists():
        import json as _json
        _manifest = _json.loads(resolved.manifest_path.read_text(encoding="utf-8"))
        llm_config = _manifest.get("llm_classification", {})

    try:
        import anthropic
    except ImportError as exc:
        raise SystemExit("缺少 anthropic SDK，请先安装：pip install anthropic") from exc

    # 优先级：命令行参数 > manifest 配置 > 环境变量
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

    model = (
        args.model.strip()
        or llm_config.get("model", "").strip()
        or os.environ.get("ANTHROPIC_MODEL", "").strip()
        or "claude-sonnet-4-6"
    )

    max_tokens = args.max_tokens or llm_config.get("max_tokens", 800)

    client_kwargs: Dict[str, Any] = {"api_key": api_key}
    if base_url:
        client_kwargs["base_url"] = base_url
    client = anthropic.Anthropic(**client_kwargs)

    buffer_dir = resolved.library_root / "_待入库缓冲"
    pdfs = [p for p in sorted(buffer_dir.iterdir()) if p.is_file() and p.suffix.lower() == ".pdf"][: args.limit]
    if not pdfs:
        print(json.dumps({"buffer_dir": str(buffer_dir), "count": 0, "results": []}, ensure_ascii=False, indent=2))
        return

    temp_dir = resolved.library_root / "temp_classify_preview"
    temp_dir.mkdir(parents=True, exist_ok=True)

    configure_runtime(
        root=resolved.library_root,
        data_root=resolved.data_root,
        core_info_root=resolved.core_info_root,
        style_root=resolved.style_root,
    )

    results: List[Dict[str, Any]] = []
    try:
        for pdf_path in pdfs:
            pages = pdf_to_images(pdf_path, temp_dir)
            if not pages:
                results.append({
                    "file": pdf_path.name,
                    "status": "pdf_convert_failed",
                })
                continue
            first_page = pages[0]
            predicted_record = build_ingest_record(first_page, resolved.library_root)
            ocr_text = extract_text_from_image(first_page)
            rule_category, rule_confidence, rule_reason, person_name = classify_by_ocr(ocr_text, pdf_path.name)
            item = {
                "image_id": predicted_record.get("image_id", ""),
                "image_name": first_page.name,
                "path": str(first_page),
                "category": rule_category,
                "rule_category": rule_category,
                "usage_type": predicted_record.get("usage_type", ""),
                "rule_usage_type": predicted_record.get("rule_usage_type", predicted_record.get("usage_type", "")),
                "subject_name": predicted_record.get("subject_name", person_name or ""),
                "rule_subject_name": predicted_record.get("rule_subject_name", predicted_record.get("subject_name", person_name or "")),
                "sub_category": predicted_record.get("sub_category", ""),
                "recommended": predicted_record.get("recommended", False),
                "review_reason": [rule_reason, "财报PDF分类试点"],
            }
            llm = None
            last_error = ""
            for model_name in choose_models(model):
                try:
                    llm = classify_with_llm(client, model_name, item, first_page, max_tokens=max_tokens)
                    llm["classification_model"] = model_name
                    break
                except Exception as exc:
                    last_error = str(exc)
            if llm is None:
                llm = {
                    "llm_category": rule_category,
                    "llm_usage_type": predicted_record.get("usage_type", ""),
                    "llm_sub_category": predicted_record.get("sub_category", ""),
                    "llm_subject_name": predicted_record.get("subject_name", person_name or ""),
                    "llm_doc_type": predicted_record.get("doc_type", ""),
                    "llm_version_tag": "",
                    "llm_recommended": predicted_record.get("recommended", False),
                    "llm_confidence": 0.0,
                    "manual_check_required": True,
                    "llm_review_result": last_error or "分类裁决失败",
                    "evidence": [],
                    "classification_model": "",
                }
            results.append({
                "image_id": predicted_record.get("image_id", ""),
                "image_name": predicted_record.get("image_name", first_page.name),
                "path": predicted_record.get("path", str(first_page)),
                "library_relative_path": predicted_record.get("library_relative_path", ""),
                "llm_review_status": "reviewed",
                "rule_category": rule_category,
                "rule_confidence": rule_confidence,
                "rule_reason": rule_reason,
                **llm,
            })
    finally:
        for p in temp_dir.glob("*"):
            try:
                p.unlink()
            except Exception:
                pass
        try:
            temp_dir.rmdir()
        except Exception:
            pass

    payload = {
        "buffer_dir": str(buffer_dir),
        "count": len(results),
        "results": results,
    }
    if args.output_results:
        out_path = Path(args.output_results)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as f:
            for row in results:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        summary_path = out_path.with_name("summary.json")
        summary_path.write_text(json.dumps({
            "buffer_dir": str(buffer_dir),
            "count": len(results),
            "model": results[0].get("classification_model", "") if results else "",
            "kind": "classification_trial",
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
