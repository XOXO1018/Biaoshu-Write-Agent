from __future__ import annotations

from pathlib import Path

from app.agents.base import AgentContext, BaseAgent
from app.parser.docx_parser import DocxParser
from app.sections.chapter_splitter import ChapterSplitter


class DocumentParseAgent(BaseAgent):
    name = "document-parse-agent"

    def __init__(self) -> None:
        self.parser = DocxParser()
        self.splitter = ChapterSplitter()

    def run(self, context: AgentContext) -> dict:
        import traceback
        try:
            print("开始解析招标文件...")
            tender_path = context.payload["tender_path"]
            print(f"招标文件路径: {tender_path}")
            ir = self.parser.parse(Path(tender_path))
            print("解析完成，开始拆分章节...")
            chapters = self.splitter.split(ir)
            print("章节拆分完成")
            result = {
                "document_ir": ir,
                "chapters": chapters.chapters,
                "metadata": ir.metadata,
            }
            print("结果生成完成")
            return result
        except Exception as e:
            print(f"发生错误: {e}")
            print(traceback.format_exc())
            return {}
