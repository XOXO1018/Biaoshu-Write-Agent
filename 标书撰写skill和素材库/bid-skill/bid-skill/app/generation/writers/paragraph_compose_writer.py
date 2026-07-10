from __future__ import annotations

from typing import Any

from app.generation.base_doc_writer import BaseDocWriter, DocWriteResult
from app.generation.content_filler import FillAction


class ParagraphComposeWriter(BaseDocWriter):
    writer_type = "paragraph_compose"

    def write(self, *, render_plan: dict[str, Any], context: dict[str, Any]) -> DocWriteResult:
        actions: list[FillAction] = []
        insertions: list[FillAction] = []
        for item in render_plan.get("paragraph_actions", []):
            actions.append(
                FillAction(
                    anchor_id=item["anchor_id"],
                    field_name=item["field_name"],
                    value=str(item.get("value", "")),
                    preserve_underline=item.get("preserve_underline", True),
                    anchor_text=item.get("anchor_text"),
                    target_type=item.get("target_type", "paragraph"),
                    status=item.get("status", "ready"),
                    reason=item.get("reason"),
                    metadata=item.get("metadata", {}),
                )
            )
        for item in render_plan.get("table_actions", []):
            actions.append(
                FillAction(
                    anchor_id=item["anchor_id"],
                    field_name=item["field_name"],
                    value=str(item.get("value", "")),
                    preserve_underline=False,
                    anchor_text=item.get("anchor_text"),
                    target_type=item.get("target_type", "table_cell"),
                    status=item.get("status", "ready"),
                    reason=item.get("reason"),
                    metadata=item.get("metadata", {}),
                )
            )
        for item in render_plan.get("image_insertions", []):
            insertions.append(
                FillAction(
                    anchor_id=item["anchor_id"],
                    field_name=item["field_name"],
                    value=str(item.get("value", "")),
                    preserve_underline=False,
                    anchor_text=item.get("anchor_text"),
                    target_type="image_insertion",
                    status=item.get("status", "ready"),
                    reason=item.get("reason"),
                    metadata=item.get("metadata", {}),
                )
            )
        return DocWriteResult(
            strategy=self.writer_type,
            actions=actions,
            covered_fields=render_plan.get("covered_fields", []),
            metadata={
                "paragraph_action_count": len([a for a in actions if a.target_type not in ("table_cell", "table_row_insert")]),
                "table_action_count": len([a for a in actions if a.target_type in ("table_cell", "table_row_insert")]),
                "image_insertion_count": len(insertions),
            },
            insertions=insertions,
        )
