from __future__ import annotations

from app.generation.base_doc_writer import BaseDocWriter, DocWriteResult
from app.generation.content_filler import ContentFiller


class AnchorFillWriter(BaseDocWriter):
    writer_type = "anchor_fill"

    def __init__(self) -> None:
        self.filler = ContentFiller()

    def write(self, *, render_plan: dict[str, Any], context: dict[str, Any]) -> DocWriteResult:
        mapped_fields = render_plan.get("mapped_fields", {})
        anchor_candidates = render_plan.get("anchor_candidates") or context.get("anchor_candidates", [])
        field_packs = render_plan.get("field_packs") or context.get("field_packs", {})
        actions = self.filler.build_actions(mapped_fields, anchor_candidates, field_packs)
        return DocWriteResult(
            strategy=self.writer_type,
            actions=actions,
            covered_fields=list(mapped_fields.keys()),
            metadata={
                "fallback": True,
                "action_count": len(actions),
            },
        )
