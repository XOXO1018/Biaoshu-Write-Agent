from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class LocalServiceBuilder(BaseDocBuilder):
    """本地服务能力 Builder

    适配"本地服务能力"章节，描述投标人在项目所在地的服务网点、
    人员配置、响应时间等本地化服务保障能力。

    数据流：
      Claude 步骤5 根据招标要求撰写本地服务能力说明
      → 写入 instruction.json.local_service → build_instruction 透传
      → 本 builder 从 context["local_service"] 读取 → 生成 paragraph_actions

    内容结构与 ServicePlanBuilder 类似（标题 + 正文 + 签章），
    但 context key 不同（local_service vs service_plan）。
    """

    doc_type = "local_service"
    writer_type = "paragraph_compose"
    required_fields = []
    optional_fields = ["local_service_content", "company_name", "service_date"]

    _TITLE_PREFIX_RE = re.compile(
        r"^[一二三四五六七八九十百千\d]+[、.．]\s*"
    )

    def validate_context(self, context: dict) -> list[str]:
        errors: list[str] = []
        local_data = context.get("local_service")
        if local_data is None:
            errors.append("缺少 'local_service' 字段")
            return errors
        if not isinstance(local_data, dict):
            errors.append(f"'local_service' 应为 dict，实际为 {type(local_data).__name__}")
        return errors

    def build(
        self,
        *,
        block: dict[str, Any],
        mapped_fields: dict[str, str],
        field_packs: dict[str, dict[str, Any]],
        context: dict[str, Any],
    ):
        local_service_data = context.get("local_service", {})
        basic_info = context.get("basic_info", {})
        company_name = self.get_value(mapped_fields, "company_name")

        block_id = block.get("block_id", "")
        block_title = block.get("title", "")
        title_keyword = self._TITLE_PREFIX_RE.sub("", block_title).strip()
        content_field = f"{title_keyword}_content" if title_keyword else "local_service_content"

        paragraph_actions: list[dict[str, Any]] = []
        table_actions: list[dict[str, Any]] = []
        image_insertions: list[dict[str, Any]] = []
        paragraphs = block.get("metadata", {}).get("paragraphs", [])

        # ── 1. 判断是正文区还是目录区 ──
        has_signoff = any(
            (p.get("raw_text") or "").strip().startswith("投标人电子印章")
            or (p.get("raw_text") or "").strip().startswith("投标人（电子印章")
            for p in paragraphs
        )
        has_empty_region = self._find_empty_region(paragraphs)[0] is not None
        has_content_hint = any(
            (p.get("raw_text") or "").strip().startswith("注")
            and ("服务" in (p.get("raw_text") or "") or "内容" in (p.get("raw_text") or ""))
            for p in paragraphs
        )
        is_content_block = has_signoff or has_content_hint

        # ── 2. 签章行处理 ──
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if raw_text.startswith("投标人电子印章") or raw_text.startswith("投标人（电子印章"):
                paragraph_actions.append(
                    self._paragraph_action(
                        paragraph,
                        field_name="company_name",
                        value=f"投标人电子印章：{company_name}",
                    )
                )
            elif raw_text.startswith("日期") and (
                raw_text.endswith("：") or raw_text.endswith(":")
            ):
                service_date = self.get_value(
                    basic_info,
                    "sign_date.display_default",
                    default="【待人工确认】",
                )
                paragraph_actions.append(
                    self._paragraph_action(
                        paragraph,
                        field_name="service_date",
                        value=f"日期：{service_date}",
                    )
                )

        # ── 3. 服务机构列表表格处理 ──
        table_actions.extend(
            self._build_service_org_table_actions(block, context, local_service_data)
        )

        # ── 3. 非正文区直接返回 ──
        if not is_content_block:
            covered_fields = list({a["field_name"] for a in paragraph_actions + table_actions})
            return self.make_result(
                render_plan={
                    "table_actions": table_actions,
                    "paragraph_actions": paragraph_actions,
                    "image_insertions": image_insertions,
                    "covered_fields": covered_fields,
                },
                covered_fields=covered_fields,
                metadata={
                    "block_id": block_id,
                    "title": block_title,
                    "mode": "toc_skip",
                },
            )

        # ── 4. 找标题段落作为内容插入锚点 ──
        title_paragraph = self._find_title_paragraph(paragraphs, title_keyword)
        if not title_paragraph:
            covered_fields = list({a["field_name"] for a in paragraph_actions + table_actions})
            return self.make_result(
                render_plan={
                    "table_actions": table_actions,
                    "paragraph_actions": paragraph_actions,
                    "image_insertions": image_insertions,
                    "covered_fields": covered_fields,
                },
                covered_fields=covered_fields,
                metadata={
                    "block_id": block_id,
                    "title": block_title,
                    "mode": "no_anchor",
                },
            )

        # ── 5. 解析内容 ──
        plan_payload = self._resolve_payload(local_service_data, block_id)

        # ── 6. 优先 docx 合并模式 ──
        mode = "empty"
        docx_path = plan_payload.get("source_docx", "")
        if docx_path and Path(docx_path).exists():
            paragraph_actions.append({
                "anchor_id": f"p-{title_paragraph['paragraph_index']}::docx_merge",
                "field_name": content_field,
                "value": docx_path,
                "anchor_text": title_paragraph.get("raw_text"),
                "target_type": "paragraph",
                "status": "ready",
                "reason": None,
                "metadata": {
                    "paragraph_index": title_paragraph["paragraph_index"],
                    "block_type": "local_service_body",
                    "render_mode": "docx_merge",
                    "routes": [f"p-{title_paragraph['paragraph_index']}"],
                    "field_route_count": 1,
                },
            })
            mode = "docx_merge"
        else:
            # ── 7. 文本模式 ──
            content_lines = self._resolve_content(plan_payload)
            empty_start, empty_end = self._find_empty_region(paragraphs)
            if content_lines and empty_start is not None:
                paragraph_actions.append({
                    "anchor_id": f"p-{paragraphs[empty_start]['paragraph_index']}",
                    "field_name": content_field,
                    "value": "\n".join(content_lines),
                    "anchor_text": "",
                    "target_type": "paragraph",
                    "status": "ready",
                    "reason": None,
                    "metadata": {
                        "paragraph_index": paragraphs[empty_start]["paragraph_index"],
                        "block_type": "local_service_body",
                        "render_mode": "fill_empty_region",
                        "region_start": paragraphs[empty_start]["paragraph_index"],
                        "region_end": paragraphs[empty_end]["paragraph_index"],
                        "routes": [f"p-{paragraphs[empty_start]['paragraph_index']}"],
                        "field_route_count": 1,
                    },
                })
                mode = "text"

        image_insertions.extend(
            self._build_proof_image_insertions(paragraphs, context, local_service_data)
        )

        covered_fields = list({a["field_name"] for a in paragraph_actions + table_actions + image_insertions})
        if content_field not in covered_fields:
            covered_fields.append(content_field)

        return self.make_result(
            render_plan={
                "table_actions": table_actions,
                "paragraph_actions": paragraph_actions,
                "image_insertions": image_insertions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={
                "block_id": block_id,
                "title": block_title,
                "title_keyword": title_keyword,
                "mode": mode,
            },
        )

    # ────────────────── helpers ──────────────────

    def _resolve_payload(self, data: dict, block_id: str) -> dict:
        sections = data.get("sections", {})
        if block_id and block_id in sections:
            return sections[block_id]
        if "paragraphs" in data or "content" in data or "source_docx" in data:
            return data
        return {}

    def _resolve_content(self, payload: dict) -> list[str]:
        paragraphs = payload.get("paragraphs")
        if paragraphs and isinstance(paragraphs, list):
            return [line for line in paragraphs if line and str(line).strip()]
        content = payload.get("content", "")
        if content:
            return [line.strip() for line in content.splitlines() if line.strip()]
        return []

    def _build_service_org_table_actions(
        self, block: dict, context: dict, data: dict
    ) -> list[dict[str, Any]]:
        actions: list[dict[str, Any]] = []
        orgs = self._resolve_service_orgs(data, context)
        if not orgs:
            return actions
        for table in self._iter_candidate_tables(block, context):
            if self._is_bidder_org_table(table):
                actions.extend(self._fill_org_table(table, [orgs[0]], prefix="bidder_org"))
            elif self._is_branch_org_table(table):
                actions.extend(self._fill_org_table(table, orgs[1:] or orgs, prefix="branch_org"))
        return actions

    def _resolve_service_orgs(self, data: dict, context: dict) -> list[dict[str, str]]:
        orgs = data.get("service_organizations") if isinstance(data, dict) else None
        if isinstance(orgs, list) and orgs:
            return [org for org in orgs if isinstance(org, dict)]

        enterprise = context.get("enterprise_profile", {})
        company_name = self.get_value(context.get("mapped_fields", {}), "company_name")
        contacts = enterprise.get("contacts", {}) if isinstance(enterprise, dict) else {}
        branches = enterprise.get("branches", []) if isinstance(enterprise, dict) else []
        result = [{
            "region": "深圳",
            "name": company_name,
            "address": enterprise.get("address", ""),
            "phone": enterprise.get("phone") or contacts.get("phone", ""),
            "manager": enterprise.get("legal_representative", ""),
            "remark": "总公司，可统筹项目质量控制、技术复核和成果交付。",
        }]
        if isinstance(branches, list):
            for branch in branches:
                if not isinstance(branch, dict):
                    continue
                name = str(branch.get("name", ""))
                address = str(branch.get("address", ""))
                if "陕西" not in name and "西安" not in address and "陕西" not in address:
                    continue
                result.append({
                    "region": branch.get("region") or "西安",
                    "name": name,
                    "address": address,
                    "phone": branch.get("phone") or contacts.get("phone", ""),
                    "manager": branch.get("manager") or branch.get("负责人") or "",
                    "remark": branch.get("remark") or "陕西本地服务机构，负责现场踏勘、资料收集和本地沟通。",
                })
        if len(result) == 1:
            result.append({
                "region": "西安",
                "name": f"{company_name}陕西分公司",
                "address": "陕西省西安市",
                "phone": contacts.get("phone", ""),
                "manager": "",
                "remark": "陕西本地服务机构，具体地址和负责人以证明文件为准。",
            })
        return result

    def _iter_candidate_tables(self, block: dict, context: dict) -> list[dict]:
        tables = list(block.get("metadata", {}).get("tables", []))
        seen = {table.get("table_index") for table in tables}
        for table in context.get("template_tables", []):
            idx = table.get("table_index")
            if idx in seen:
                continue
            if self._is_bidder_org_table(table) or self._is_branch_org_table(table):
                tables.append(table)
                seen.add(idx)
        return tables

    def _is_bidder_org_table(self, table: dict) -> bool:
        rows = table.get("rows", [])
        if not rows:
            return False
        header = "".join(str(cell) for cell in rows[0])
        return "投标人名称" in header and "负责人" in header and "住所" in header

    def _is_branch_org_table(self, table: dict) -> bool:
        rows = table.get("rows", [])
        if not rows:
            return False
        header = "".join(str(cell) for cell in rows[0])
        return "分公司" in header and "办事处" in header and "地址" in header

    def _fill_org_table(
        self, table: dict, orgs: list[dict[str, str]], *, prefix: str
    ) -> list[dict[str, Any]]:
        rows = table.get("rows", [])
        if len(rows) < 2:
            return []
        header = rows[0]
        col_map = self._map_org_columns(header)
        actions: list[dict[str, Any]] = []
        for i, org in enumerate(orgs):
            row_index = i + 1
            if row_index >= len(rows):
                break
            for field_name, col_index in col_map.items():
                value = org.get(field_name, "")
                if not value:
                    continue
                actions.append(
                    self._table_cell_action(
                        table, row_index, col_index,
                        f"{prefix}_{i}_{field_name}", str(value),
                    )
                )
        return actions

    def _map_org_columns(self, header: list[str]) -> dict[str, int]:
        col_map: dict[str, int] = {}
        for idx, cell in enumerate(header):
            text = str(cell).replace(" ", "").replace("\n", "")
            if "地区" in text:
                col_map["region"] = idx
            elif "名称" in text:
                col_map["name"] = idx
            elif "住所" in text or "地址" in text:
                col_map["address"] = idx
            elif "电话" in text:
                col_map["phone"] = idx
            elif "负责人" in text:
                col_map["manager"] = idx
            elif "备注" in text:
                col_map["remark"] = idx
        return col_map

    def _build_proof_image_insertions(
        self, paragraphs: list[dict], context: dict, data: dict
    ) -> list[dict[str, Any]]:
        attachments = (context.get("enterprise_profile") or {}).get("attachments", {})
        images = []
        explicit_images = data.get("proof_images") if isinstance(data, dict) else None
        if isinstance(explicit_images, list):
            images.extend(p for p in explicit_images if p)
        branch_certs = attachments.get("branch_certificates", [])
        if isinstance(branch_certs, list):
            images.extend(p for p in branch_certs if p)
        elif branch_certs:
            images.append(branch_certs)
        images = [p for p in dict.fromkeys(images) if Path(str(p)).exists()]
        if not images:
            return []

        anchor = self._find_proof_anchor(paragraphs)
        if anchor is None:
            return []
        insertions: list[dict[str, Any]] = []
        for i, img_path in enumerate(images):
            insertions.append({
                "anchor_id": f"p-{anchor['paragraph_index']}::image::local_service_{i}",
                "field_name": f"local_service_proof_{i}",
                "value": img_path,
                "anchor_text": anchor.get("raw_text"),
                "status": "ready",
                "reason": None,
                "metadata": {
                    "paragraph_index": anchor.get("paragraph_index"),
                    "block_type": anchor.get("block_type"),
                    "insert_after_paragraph": True,
                    "insertion_group": "local_service_proof_images",
                    "image_width_inches": 5.0,
                    "_sort_key": i,
                },
            })
        return insertions

    def _find_proof_anchor(self, paragraphs: list[dict]) -> dict | None:
        for paragraph in paragraphs:
            raw = (paragraph.get("raw_text") or "").strip()
            if "证明文件" in raw and "示例" not in raw:
                return paragraph
        for paragraph in paragraphs:
            raw = (paragraph.get("raw_text") or "").strip()
            if "示例" in raw and "证明文件" in raw:
                return paragraph
        return paragraphs[-1] if paragraphs else None

    def _find_title_paragraph(
        self, paragraphs: list[dict], title_keyword: str
    ) -> dict | None:
        if title_keyword:
            for p in paragraphs:
                raw = (p.get("raw_text") or "").strip()
                if title_keyword in raw and len(raw) < 50:
                    return p
        for p in paragraphs:
            if (p.get("raw_text") or "").strip():
                return p
        return paragraphs[0] if paragraphs else None

    def _find_empty_region(
        self, paragraphs: list[dict]
    ) -> tuple[int | None, int | None]:
        start = None
        end = None
        for i, p in enumerate(paragraphs):
            raw = (p.get("raw_text") or "").strip()
            if not raw:
                if start is None:
                    start = i
                end = i
            elif start is not None:
                if raw.startswith("投标人电子印章") or raw.startswith("投标人（电子印章"):
                    break
                if raw.startswith("日期：") or raw.startswith("日期:"):
                    break
                start = None
                end = None
        return start, end

    def _paragraph_action(
        self, paragraph: dict, *, field_name: str, value: str
    ) -> dict:
        return {
            "anchor_id": f"p-{paragraph['paragraph_index']}",
            "field_name": field_name,
            "value": value,
            "anchor_text": paragraph.get("raw_text"),
            "target_type": "paragraph",
            "status": "ready" if value not in {"", None} else "missing",
            "reason": None if value not in {"", None} else "字段缺失",
            "metadata": {
                "paragraph_index": paragraph.get("paragraph_index"),
                "block_type": paragraph.get("block_type"),
                "render_mode": "replace_full",
                "routes": [f"p-{paragraph['paragraph_index']}"],
                "field_route_count": 1,
            },
        }

    def _table_cell_action(
        self, table: dict, row_index: int, col_index: int,
        field_name: str, value: str,
    ) -> dict:
        rows = table.get("rows", [])
        anchor_text = rows[row_index][col_index] if row_index < len(rows) and col_index < len(rows[row_index]) else ""
        return {
            "anchor_id": f"t-{table['table_index']}-{row_index}-{col_index}",
            "field_name": field_name,
            "value": value,
            "anchor_text": anchor_text,
            "target_type": "table_cell",
            "status": "ready" if value not in {"", None} else "missing",
            "reason": None if value not in {"", None} else "字段缺失",
            "metadata": {
                "table_index": table.get("table_index"),
                "row_index": row_index,
                "col_index": col_index,
                "block_type": table.get("block_type"),
                "routes": [f"t-{table['table_index']}-{row_index}-{col_index}"],
                "field_route_count": 1,
            },
        }
