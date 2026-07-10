"""Vision 审核 CLI — 对生成的标书 docx 进行视觉检查。

用法：
  python run_vision_review.py --docx <generated_bid.docx> [--output <report.json>]

依赖：
  - LibreOffice（docx → PDF）
  - PyMuPDF（PDF → 图片）
  - openai 包（调用 qwen-vl-max）
  - QWEN_API_KEY 环境变量
"""
from __future__ import annotations

import _path_setup  # noqa: F401

import argparse
import json
import os
import sys
from pathlib import Path

from app.quality.vision_review import VisionReviewer


def main():
    parser = argparse.ArgumentParser(description="标书 Vision 审核")
    parser.add_argument("--docx", required=True, help="生成的标书 docx 路径")
    parser.add_argument("--output", help="输出报告 JSON 路径")
    parser.add_argument("--model", default="qwen-vl-max", help="视觉模型名称")
    parser.add_argument("--dpi", type=int, default=200, help="页面渲染 DPI")
    parser.add_argument("--image-dir", help="页面图片输出目录（调试用）")
    args = parser.parse_args()

    docx_path = Path(args.docx)
    if not docx_path.exists():
        print(f"[ERROR] docx 文件不存在: {docx_path}")
        sys.exit(1)

    api_key = os.environ.get("QWEN_API_KEY", "")
    if not api_key:
        env_path = Path(__file__).parent.parent / ".env"
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                if line.startswith("QWEN_API_KEY="):
                    api_key = line.split("=", 1)[1].strip()
                    break

    if not api_key:
        print("[ERROR] QWEN_API_KEY 未设置")
        sys.exit(1)

    print(f"Vision 审核: {docx_path.name}")
    print(f"  模型: {args.model}, DPI: {args.dpi}")

    reviewer = VisionReviewer(api_key=api_key, model=args.model, dpi=args.dpi)
    report = reviewer.review(docx_path, output_dir=args.image_dir)

    print(f"\n{report.summary()}")

    output_path = Path(args.output) if args.output else docx_path.parent / "vision_review_report.json"
    output_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n报告已保存: {output_path}")

    if report.has_errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
