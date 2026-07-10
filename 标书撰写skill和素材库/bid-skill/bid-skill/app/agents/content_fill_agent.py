from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any

from app.agents.base import AgentContext, BaseAgent
from app.generation.doc_type_registry import DocTypeRegistry
from app.generation.template_builder import TemplateBlock
from app.generation.writers.anchor_fill_writer import AnchorFillWriter
from app.generation.builder_assertions import BuilderAssertionRunner


class ContentFillAgent(BaseAgent):
    name = "content-fill-agent"

    def __init__(self) -> None:
        self.registry = DocTypeRegistry()
        self.fallback_writer = AnchorFillWriter()
        self.assertion_runner = BuilderAssertionRunner()

    def run(self, context: AgentContext) -> dict:
        mapped_fields = context.payload.get("mapped_fields", {})
        template_blocks = context.payload.get("template_blocks", []) or []
        anchor_candidates = context.payload.get("anchor_candidates", []) or []
        field_packs = context.payload.get("field_packs", {}) or {}

        serializable_blocks = [self._block_to_dict(block) for block in template_blocks]
        document_plans = []
        aggregated_actions = []
        covered_fields = set()
        specialized_used = False

        for block in serializable_blocks:
            doc_type = block.get("metadata", {}).get("doc_type") or "fallback_anchor_fill"
            if doc_type == "fallback_anchor_fill":
                continue
            route = self.registry.resolve(doc_type)
            if route.implementation_available and route.builder and route.writer:
                ctx_errors = route.builder.validate_context(context.payload)
                if ctx_errors:
                    block_id = block.get("block_id", "unknown")
                    print(f"\n[CONTEXT VALIDATION FAILED] [{doc_type}] block={block_id}:")
                    for err in ctx_errors:
                        print(f"  [ERROR] {err}")

                build_result = route.builder.build(
                    block=block,
                    mapped_fields=mapped_fields,
                    field_packs=field_packs,
                    context=context.payload,
                )
                # D4: Builder 断言检查
                assertion_result = self.assertion_runner.check(
                    render_plan=build_result.render_plan,
                    block=block,
                    context=context.payload,
                    doc_type=doc_type,
                )
                if assertion_result.has_errors:
                    print(f"\n[ASSERTION FAILED] {assertion_result.summary()}")
                elif assertion_result.has_warnings:
                    print(f"\n[ASSERTION WARN] {assertion_result.summary()}")

                write_result = route.writer.write(
                    render_plan=build_result.render_plan,
                    context={
                        **context.payload,
                        "anchor_candidates": block.get("metadata", {}).get("anchors", []),
                        "field_packs": field_packs,
                    },
                )
                actions = write_result.actions
                specialized_used = specialized_used or bool(actions) or bool(write_result.insertions)
                aggregated_actions.extend(actions)
                for insertion in write_result.insertions:
                    aggregated_actions.append(insertion)
                covered_fields.update(build_result.covered_fields)
                document_plans.append(
                    {
                        "block_id": block.get("block_id"),
                        "title": block.get("title"),
                        "doc_type": doc_type,
                        "strategy": write_result.strategy,
                        "implementation_available": True,
                        "required_fields": build_result.required_fields,
                        "optional_fields": build_result.optional_fields,
                        "covered_fields": build_result.covered_fields,
                        "action_count": len(actions),
                        "fallback_reason": None,
                    }
                )
            else:
                document_plans.append(
                    {
                        "block_id": block.get("block_id"),
                        "title": block.get("title"),
                        "doc_type": doc_type,
                        "strategy": "fallback_anchor_fill",
                        "implementation_available": False,
                        "required_fields": [],
                        "optional_fields": [],
                        "covered_fields": [],
                        "action_count": 0,
                        "fallback_reason": route.fallback_reason,
                    }
                )

        # ── 空产出检测：builder 运行了但产出 0 个 action，说明输入数据缺失 ──
        _SKIP_EMPTY_CHECK = {"attachment_placeholder", "fallback_anchor_fill"}
        empty_blocks = [
            plan for plan in document_plans
            if plan.get("implementation_available")
            and plan.get("action_count", 0) == 0
            and plan.get("doc_type") not in _SKIP_EMPTY_CHECK
        ]
        if empty_blocks:
            print(f"\n{'='*60}")
            print(f"[EMPTY OUTPUT WARNING] {len(empty_blocks)} 个 section 的 builder 产出 0 个 action：")
            for plan in empty_blocks:
                print(f"  ⚠ {plan.get('title', '?')} (block={plan.get('block_id')}, doc_type={plan.get('doc_type')})")
                print(f"    → builder 运行成功但未产出任何填充动作，该 section 将保持模板原样")
                print(f"    → 可能原因：materials.json 中缺少 '{plan.get('doc_type')}' 数据，或 block 中无匹配的表格/段落")
            print(f"{'='*60}\n")

        pricing_specialized_active = any(
            plan.get("doc_type") == "bid_summary_table" and plan.get("implementation_available")
            for plan in document_plans
        )
        suppressed_fallback_fields = {"amount", "amount_upper", "tax_rate"} if pricing_specialized_active else set()
        fallback_mapped_fields = {
            name: value
            for name, value in mapped_fields.items()
            if name not in covered_fields and name not in suppressed_fallback_fields
        }
        fallback_result = self.fallback_writer.write(
            render_plan={
                "mapped_fields": fallback_mapped_fields,
                "anchor_candidates": anchor_candidates,
                "field_packs": field_packs,
            },
            context={
                **context.payload,
                "anchor_candidates": anchor_candidates,
                "field_packs": field_packs,
            },
        )
        aggregated_actions.extend(fallback_result.actions)

        # 全局后置：扫所有 block 找 [正面/空/反面/空] 粘贴框，注入 cell-targeted image insertions。
        # 覆盖 (2)子块+附件5-3 合并 block 这类 doc_type ≠ authorization_letter 但含粘贴框的场景。
        self._inject_identity_pasteboard_actions(serializable_blocks, context.payload, aggregated_actions)

        strategy = "doc_type_specialized_with_fallback" if specialized_used else "anchored_fill_only"
        return {
            "fill_plan": {
                "strategy": strategy,
                "field_count": len(mapped_fields),
                "fields": mapped_fields,
                "document_plans": document_plans,
                "fallback_fields": sorted(fallback_mapped_fields.keys()),
                "covered_fields": sorted(covered_fields),
                "action_count": len(aggregated_actions),
                "empty_output_blocks": [
                    {"block_id": p.get("block_id"), "title": p.get("title"), "doc_type": p.get("doc_type")}
                    for p in empty_blocks
                ],
            },
            "fill_actions": aggregated_actions,
        }

    def _inject_identity_pasteboard_actions(self, blocks: list[dict], context_payload: dict, aggregated_actions: list) -> None:
        """扫所有 block 找身份证粘贴框表 [正面/空/反面/空]，根据 block.title 路由到法代/授权代理，
        发 cell-targeted image_insertion FillAction（与现有 cell_target action 去重）。
        """
        from pathlib import Path
        from app.generation.builders.authorization_letter_builder import AuthorizationLetterBuilder
        from app.generation.content_filler import FillAction

        attachments = context_payload.get("enterprise_profile", {}).get("attachments", {})
        existing_cell_targets = {
            (a.metadata.get("cell_target", {}).get("table_index"),
             a.metadata.get("cell_target", {}).get("row_index"),
             a.metadata.get("cell_target", {}).get("col_index"))
            for a in aggregated_actions
            if getattr(a, "target_type", None) == "image_insertion"
            and a.metadata.get("cell_target")
        }

        for block in blocks:
            tables = block.get("metadata", {}).get("tables", [])
            pasteboards = AuthorizationLetterBuilder._find_identity_pasteboards(tables)
            if not pasteboards:
                continue
            title = block.get("title", "") or ""
            is_legal = "法定代表人" in title or "法人" in title
            is_auth = ("授权" in title or "被授权" in title or "代理" in title) and not is_legal
            if is_legal:
                front_key = "legal_representative_id_front"
                back_key = "legal_representative_id_back"
            elif is_auth:
                front_key = "authorized_representative_id_front"
                back_key = "authorized_representative_id_back"
            else:
                # title 不明确 — 跳过（不强行注入避免错位）
                continue

            front_path = attachments.get(front_key)
            back_path = attachments.get(back_key)
            for board in pasteboards:
                tidx = board.get("table_index")
                if tidx is None:
                    continue
                for ri, path, field in [(1, front_path, front_key), (3, back_path, back_key)]:
                    if not path or not Path(path).exists():
                        continue
                    if (tidx, ri, 0) in existing_cell_targets:
                        continue
                    aggregated_actions.append(FillAction(
                        anchor_id=f"t-{tidx}-{ri}-0::image",
                        field_name=field,
                        value=str(path),
                        target_type="image_insertion",
                        status="ready",
                        metadata={
                            "cell_target": {"table_index": tidx, "row_index": ri, "col_index": 0},
                            "image_width_inches": 2.6,
                        },
                    ))
                    existing_cell_targets.add((tidx, ri, 0))

    def _block_to_dict(self, block: TemplateBlock | dict[str, Any]) -> dict[str, Any]:
        if isinstance(block, dict):
            return block
        if is_dataclass(block):
            return asdict(block)
        return {
            "block_id": getattr(block, "block_id", None),
            "title": getattr(block, "title", None),
            "block_type": getattr(block, "block_type", None),
            "fillable_fields": getattr(block, "fillable_fields", []),
            "metadata": getattr(block, "metadata", {}),
        }
