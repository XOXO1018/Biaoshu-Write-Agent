from __future__ import annotations

from pathlib import Path

from app.generation.base_doc_builder import BaseDocBuilder


class ManagementCertificationBuilder(BaseDocBuilder):
    doc_type = "management_certification"
    writer_type = "paragraph_compose"
    required_fields = []
    optional_fields = ["certification_table", "certification_images"]

    def build(self, *, block: dict, mapped_fields: dict[str, str], field_packs: dict[str, dict[str, str]], context: dict):
        enterprise_profile = context.get("enterprise_profile", {})
        attachments = enterprise_profile.get("attachments", {})
        iso_certs = attachments.get("iso_certifications", [])
        paragraphs = block.get("metadata", {}).get("paragraphs", [])
        tables = block.get("metadata", {}).get("tables", [])

        # 目录区 block 只有标题，不插入图片
        if len(paragraphs) <= 1:
            return self.make_result(
                render_plan={"paragraph_actions": [], "table_actions": [], "image_insertions": [], "covered_fields": []},
                covered_fields=[],
                metadata={"block_id": block.get("block_id"), "title": block.get("title"), "image_count": 0, "skipped": "toc_only"},
            )

        paragraph_actions = []
        table_actions = []
        image_insertions = []
        covered_fields = []

        # --- 第一部分：填"管理体系认证列表"表格 ---
        cert_table = self._find_cert_list_table(tables, context)
        if cert_table and iso_certs:
            table_actions = self._build_table_actions(cert_table, iso_certs)
            covered_fields.append("certification_table")

        # --- 第二部分：按体系分组插入标题 + 证书复印件 + 查验截图 ---
        if iso_certs:
            actions, insertions = self._build_grouped_actions(paragraphs, iso_certs)
            paragraph_actions.extend(actions)
            image_insertions.extend(insertions)
            covered_fields.append("certification_images")

        # 如果没有结构化数据，回退到旧的扁平列表逻辑
        if not iso_certs:
            insertion_paragraph = self._find_fallback_paragraph(paragraphs)
            flat_pages = attachments.get("iso_certification_pages", [])
            flat_images = [(f"ISO认证_{i}", p) for i, p in enumerate(flat_pages) if p and Path(p).exists()]
            if insertion_paragraph and flat_images:
                for img_index, (label, img_path) in enumerate(flat_images):
                    image_insertions.append(
                        self._image_insertion(insertion_paragraph, f"iso_cert_{img_index}", img_path, insert_after=True, image_width_inches=5.0, sort_key=img_index)
                    )
                covered_fields.append("certification_images")

        return self.make_result(
            render_plan={
                "paragraph_actions": paragraph_actions,
                "table_actions": table_actions,
                "image_insertions": image_insertions,
                "covered_fields": covered_fields,
            },
            covered_fields=covered_fields,
            metadata={
                "block_id": block.get("block_id"),
                "title": block.get("title"),
                "image_count": len(image_insertions),
                "table_filled": bool(table_actions),
                "cert_count": len(iso_certs),
            },
        )

    # ---- 表格相关 ----

    def _find_cert_list_table(self, block_tables: list[dict], context: dict) -> dict | None:
        for table in block_tables:
            if self._is_cert_list_table(table):
                return table
        for table in context.get("template_tables", []):
            if self._is_cert_list_table(table):
                return table
        return None

    def _is_cert_list_table(self, table: dict) -> bool:
        rows = table.get("rows", [])
        if not rows:
            return False
        header_text = " ".join(str(cell) for cell in rows[0])
        return "认证名称" in header_text and "颁发机构" in header_text

    def _build_table_actions(self, table: dict, iso_certs: list[dict]) -> list[dict]:
        rows = table.get("rows", [])
        table_index = table.get("table_index")
        if table_index is None or len(rows) < 2:
            return []

        actions = []
        for cert_idx, cert in enumerate(iso_certs):
            row_index = cert_idx + 1
            if row_index >= len(rows):
                break
            cell_values = [
                (1, "cert_name", cert.get("system_name", "") + "证书"),
                (2, "cert_scope", cert.get("scope", "")),
                (3, "cert_issuer", cert.get("issuer", "【待人工确认】")),
                (4, "cert_valid_to", cert.get("valid_to", "【待人工确认】")),
            ]
            for col_index, field_name, value in cell_values:
                if col_index >= len(rows[0]):
                    continue
                actions.append({
                    "anchor_id": f"t-{table_index}-{row_index}-{col_index}",
                    "field_name": f"iso_{cert.get('iso_code', '')}_{field_name}",
                    "value": value,
                    "anchor_text": rows[row_index][col_index] if col_index < len(rows[row_index]) else "",
                    "target_type": "table_cell",
                    "status": "ready",
                    "reason": "需人工确认" if value == "【待人工确认】" else None,
                    "metadata": {
                        "table_index": table_index,
                        "row_index": row_index,
                        "col_index": col_index,
                        "routes": [f"t-{table_index}-{row_index}-{col_index}"],
                        "field_route_count": 1,
                    },
                })
        return actions

    # ---- 图片分组插入 ----

    def _build_grouped_actions(
        self,
        paragraphs: list[dict],
        iso_certs: list[dict],
    ) -> tuple[list[dict], list[dict]]:
        """按体系分组生成标题替换 + 图片插入。

        人工标书排版规则（参考 8、管理体系认证.doc）：
        - 每组标题：如 "1、质量管理体系认证证书"
        - 标题后紧接：证书复印件 → 查验截图

        两种模式：
        1. block 有示例段落 → 替换示例文字为真实标题，图片 insert_after 该段落
        2. block 无示例段落 → 在标题段落后通过 image_insertion 的 label_text 动态创建标题
        """
        paragraph_actions = []
        image_insertions = []

        label_paragraphs = self._find_label_paragraphs(paragraphs)
        trailing_empty = self._find_trailing_empty_paragraphs(paragraphs, label_paragraphs)
        has_template_labels = bool(label_paragraphs)

        for cert_idx, cert in enumerate(iso_certs):
            iso_code = cert.get("iso_code", "")
            system_name = cert.get("system_name", "")
            cert_image = cert.get("cert_image", "")
            verify_screenshots = cert.get("verify_screenshots", [])
            label_text = f"{cert_idx + 1}、{system_name}证书"

            anchor = None
            need_dynamic_label = False

            if has_template_labels and cert_idx < len(label_paragraphs):
                # 有示例段落 → 替换标题
                anchor = label_paragraphs[cert_idx]
                paragraph_actions.append(
                    self._label_value_action(anchor, field_name=f"iso_{iso_code}_label", value=label_text)
                )
            elif has_template_labels and trailing_empty:
                # 超出示例数量 → 用空段落写标题
                anchor = trailing_empty.pop(0)
                paragraph_actions.append(
                    self._label_value_action(anchor, field_name=f"iso_{iso_code}_label", value=label_text)
                )
            else:
                # 无示例段落（如 section-1145）→ 用标题段落作为锚点，动态插标签
                anchor = self._find_fallback_paragraph(paragraphs)
                need_dynamic_label = True

            if not anchor:
                continue

            # 收集该组所有图片（证书 + 查验截图）
            group_images = []
            if cert_image and Path(cert_image).exists():
                group_images.append((f"iso_{iso_code}_cert", cert_image))
            for ss_idx, ss_path in enumerate(verify_screenshots):
                if ss_path and Path(ss_path).exists():
                    group_images.append((f"iso_{iso_code}_verify_{ss_idx}", ss_path))

            # 生成 image_insertions
            for img_idx, (field_name, img_path) in enumerate(group_images):
                insertion = self._image_insertion(anchor, field_name, img_path, insert_after=True, image_width_inches=5.0)
                if need_dynamic_label and img_idx == 0:
                    insertion["metadata"]["label_text"] = label_text
                # sort_key: MinimalDocxEditor 按 paragraph_index desc 排序 image_insertions，
                # 同一锚点的多组图片通过 sort_key 控制最终视觉顺序。
                # 反序数值：越大的 sort_key 越先被 reverse 处理，最终出现在越后面。
                # 所以 cert_idx 越大 → sort_key 越大 → 出现在越后面 → 视觉上 1、2、3 正序。
                insertion["metadata"]["_sort_key"] = cert_idx * 100 + img_idx
                image_insertions.append(insertion)

        return paragraph_actions, image_insertions

    def _find_label_paragraphs(self, paragraphs: list[dict]) -> list[dict]:
        """找模板中的示例标题段落，按段落序号排列。"""
        labels = []
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if "示例" in raw_text and "管理体系认证" in raw_text:
                labels.append(paragraph)
        labels.sort(key=lambda p: p.get("paragraph_index", 0))
        return labels

    def _find_trailing_empty_paragraphs(self, paragraphs: list[dict], label_paragraphs: list[dict]) -> list[dict]:
        """找到最后一个示例段落后面的空段落，作为额外体系的锚点。"""
        if not label_paragraphs:
            return []
        last_label_idx = label_paragraphs[-1].get("paragraph_index", 0)
        # 收集 last_label 之后的空段落
        empties = []
        for paragraph in paragraphs:
            pidx = paragraph.get("paragraph_index", 0)
            raw_text = (paragraph.get("raw_text") or "").strip()
            if pidx > last_label_idx and not raw_text:
                empties.append(paragraph)
        empties.sort(key=lambda p: p.get("paragraph_index", 0))
        return empties

    def _find_fallback_paragraph(self, paragraphs: list[dict]) -> dict | None:
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if "管理体系认证复印件" in raw_text:
                return paragraph
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if "管理体系认证" in raw_text:
                return paragraph
        return paragraphs[-1] if paragraphs else None
