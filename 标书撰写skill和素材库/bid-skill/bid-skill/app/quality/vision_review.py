"""Vision 审核编排器 — 调用视觉模型逐页检查 docx 渲染结果。

用法：
    reviewer = VisionReviewer(api_key=os.environ["QWEN_API_KEY"])
    report = reviewer.review("output/generated_bid.docx")
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

from app.quality.docx_to_images import DocxToImages
from app.quality.vision_prompts import SYSTEM_PROMPT, PAGE_PROMPT_TEMPLATE
from app.quality.vision_report import VisionIssue, VisionReport


class PageSampler:
    """选择需要审核的页面。"""

    def __init__(
        self,
        *,
        must_review_first: int = 3,
        must_review_last: int = 2,
        sample_every: int = 5,
        max_pages: int = 20,
    ):
        self.must_review_first = must_review_first
        self.must_review_last = must_review_last
        self.sample_every = sample_every
        self.max_pages = max_pages

    def select(self, total_pages: int) -> list[int]:
        if total_pages <= self.max_pages:
            return list(range(total_pages))

        selected: set[int] = set()
        for i in range(min(self.must_review_first, total_pages)):
            selected.add(i)
        for i in range(max(0, total_pages - self.must_review_last), total_pages):
            selected.add(i)
        for i in range(0, total_pages, self.sample_every):
            selected.add(i)
            if len(selected) >= self.max_pages:
                break

        return sorted(selected)[:self.max_pages]


class VisionReviewer:
    """调用视觉模型审核标书页面。"""

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "qwen-vl-max",
        base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1",
        dpi: int = 200,
    ):
        self.api_key = api_key or os.environ.get("QWEN_API_KEY", "")
        self.model = model
        self.base_url = base_url
        self.converter = DocxToImages(dpi=dpi)
        self.sampler = PageSampler()

    def review(self, docx_path: str | Path, output_dir: str | Path | None = None) -> VisionReport:
        docx_path = Path(docx_path)
        pages = self.converter.convert(docx_path, output_dir)
        total_pages = len(pages)

        selected_indexes = self.sampler.select(total_pages)
        all_issues: list[VisionIssue] = []

        for page_idx in selected_indexes:
            page_path = pages[page_idx]
            page_issues = self._review_page(page_path, page_idx + 1, total_pages)
            all_issues.extend(page_issues)

        return VisionReport(
            total_pages=total_pages,
            reviewed_pages=len(selected_indexes),
            issues=all_issues,
        )

    def _review_page(self, page_path: Path, page_number: int, total_pages: int) -> list[VisionIssue]:
        img_b64 = base64.b64encode(page_path.read_bytes()).decode("utf-8")
        user_prompt = PAGE_PROMPT_TEMPLATE.format(page_number=page_number, total_pages=total_pages)

        try:
            from openai import OpenAI
        except ImportError:
            raise RuntimeError("openai 包未安装。请运行: pip install openai")

        client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        response = client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img_b64}"}},
                    ],
                },
            ],
            temperature=0.1,
            response_format={"type": "json_object"},
        )

        return self._parse_response(response, page_number)

    def _parse_response(self, response: Any, page_number: int) -> list[VisionIssue]:
        try:
            content = response.choices[0].message.content
            data = json.loads(content)
        except (json.JSONDecodeError, IndexError, AttributeError):
            return [VisionIssue(
                page_number=page_number,
                issue_type="parse_error",
                severity="warning",
                description="视觉模型返回无法解析",
            )]

        issues: list[VisionIssue] = []
        for item in data.get("issues", []):
            issues.append(VisionIssue(
                page_number=page_number,
                issue_type=item.get("type", "unknown"),
                severity=item.get("severity", "warning"),
                description=item.get("description", ""),
                location=item.get("location", ""),
            ))
        return issues
