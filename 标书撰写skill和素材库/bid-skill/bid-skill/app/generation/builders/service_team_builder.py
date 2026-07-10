from __future__ import annotations

from pathlib import Path
from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class ServiceTeamBuilder(BaseDocBuilder):
    """服务团队 builder — 纯渲染，不做业务判断也不做模式匹配。

    所有业务逻辑（读取花名册、匹配证书/社保图片）和定位逻辑
    （哪个段落是签章行、哪个表格是人员表、哪列对应哪个字段）
    统一由 Claude 在步骤 5 完成，通过 instruction.json 的
    service_team 字段传入。builder 只负责按指示写入。

    instruction.json 格式：
    {
      "service_team": {
        "roster": [
          {
            "name": "张三",
            "role": "项目负责人",
            "evaluation_work_years": "10年",
            "certificates": "注册资产评估师",
            "age": "35",
            "education": "本科",
            "images": ["path/to/cert1.png", "path/to/social1.png"]
          }
        ],
        "table_index": 5,
        "column_mapping": {
          "0": {"field": "_seq"},
          "1": {"field": "name"},
          "2": {"field": "age"},
          "3": {"field": "education"},
          "4": {"field": "certificates"},
          "5": {"field": "evaluation_work_years", "format": "从事评估工作{value}"},
          "6": {"field": "role"}
        },
        "stamp_paragraph_index": 1850,
        "date_paragraph_index": 1852,
        "proof_anchor_indexes": [1800, 1805]
      }
    }

    字段说明：
    - roster: 拟派团队人员列表。
    - table_index: Claude 指定的人员表格编号（template_tables 中的 table_index）。
      不传则 fallback 到按表头特征自动检测。
    - column_mapping: Claude 构造的列映射（key=列号字符串, value 含 field 和可选 format）。
      不传则 fallback 到按表头关键字自动检测。
    - stamp_paragraph_index: 签章段落的 paragraph_index。不传则 fallback 到关键字匹配。
    - date_paragraph_index: 日期段落的 paragraph_index。不传则 fallback 到关键字匹配。
    - proof_anchor_indexes: 图片锚点段落的 paragraph_index 列表。不传则 fallback 到关键字匹配。

    所有 fallback 仅作兜底，正常流程应由 Claude 在步骤5全部显式指定。
    """

    doc_type = "service_team"
    writer_type = "paragraph_compose"
    required_fields = []
    optional_fields = ["team_images"]

    # ---- 兜底映射表（仅在 Claude 未传入对应字段时使用）----

    _HEADER_KEYWORD_MAP: list[tuple[list[str], str, str | None]] = [
        (["序号"],           "_seq",      None),
        (["姓名", "名字"],   "name",      None),
        (["年龄"],           "age",       None),
        (["学历"],           "education", None),
        (["资质", "证书"],   "certificates",     None),
        (["工作经验", "经验", "专长"], "evaluation_work_years", "从事评估工作{value}"),
        (["责任", "职务", "角色", "岗位"], "role", None),
    ]

    _STAMP_KEYWORDS = ("投标人电子印章", "投标人（电子印章", "投标人（盖章）", "投标人（公章）", "投标单位盖章")
    _DATE_KEYWORDS = ("日期：", "日期:", "日  期：")
    _PROOF_KEYWORDS = ("资质文件", "资质证明", "证书", "人员资质", "证明材料")
    _TEAM_TABLE_HEADER_REQUIRED = ("姓",)
    _TEAM_TABLE_HEADER_OPTIONAL = ("资", "工作经验", "学历", "证书", "责任", "岗位", "职务", "专长")

    def validate_context(self, context: dict) -> list[str]:
        errors: list[str] = []
        team_config = context.get("service_team")
        if team_config is None:
            errors.append("缺少 'service_team' 字段")
            return errors
        if not isinstance(team_config, dict):
            errors.append(f"'service_team' 应为 dict，实际为 {type(team_config).__name__}")
            return errors
        roster = team_config.get("roster")
        if roster is None:
            errors.append("缺少 'service_team.roster' 字段")
        elif not isinstance(roster, list):
            errors.append(f"'service_team.roster' 应为 list，实际为 {type(roster).__name__}")
        elif not roster:
            errors.append("'service_team.roster' 不能为空列表")
        else:
            for i, member in enumerate(roster):
                if not isinstance(member, dict) or "name" not in member:
                    errors.append(f"roster[{i}] 缺少 'name' 字段或不是 dict")
        table_index = team_config.get("table_index")
        if table_index is not None and not isinstance(table_index, int):
            errors.append(f"'service_team.table_index' 应为 int，实际为 {type(table_index).__name__}({table_index!r})")
        col_mapping = team_config.get("column_mapping")
        if col_mapping is not None:
            if not isinstance(col_mapping, dict):
                errors.append(f"'column_mapping' 应为 dict，实际为 {type(col_mapping).__name__}")
            else:
                for k, v in col_mapping.items():
                    try:
                        int(k)
                    except (ValueError, TypeError):
                        errors.append(f"column_mapping key '{k}' 不是合法列号（应为可转 int 的字符串如 '0','1'）")
                        break
                    if not isinstance(v, dict) or "field" not in v:
                        errors.append(f"column_mapping['{k}'] 应为含 'field' 键的 dict，实际为 {v!r}")
                        break
        proof_idxs = team_config.get("proof_anchor_indexes")
        if proof_idxs is not None:
            if not isinstance(proof_idxs, list):
                errors.append(f"'proof_anchor_indexes' 应为 list[int]，实际为 {type(proof_idxs).__name__}")
            elif proof_idxs and not all(isinstance(x, int) for x in proof_idxs):
                errors.append("'proof_anchor_indexes' 中存在非 int 元素")
        return errors

    def build(self, *, block: dict, mapped_fields: dict[str, str], field_packs: dict[str, dict[str, str]], context: dict):
        team_config = context.get("service_team", {})
        roster = team_config.get("roster", [])

        # Claude 显式指定的定位信息
        explicit_table_index = team_config.get("table_index")
        explicit_col_mapping = team_config.get("column_mapping", {})
        explicit_stamp_idx = team_config.get("stamp_paragraph_index")
        explicit_date_idx = team_config.get("date_paragraph_index")
        explicit_proof_idxs = team_config.get("proof_anchor_indexes", [])

        company_name = self.get_value(mapped_fields, "company_name")
        paragraphs = block.get("metadata", {}).get("paragraphs", [])

        paragraph_actions: list[dict] = []
        table_actions: list[dict] = []
        image_insertions: list[dict] = []

        # --- 1. 填写签章行 ---
        paragraph_actions.extend(
            self._fill_signature(paragraphs, context, company_name,
                                 explicit_stamp_idx, explicit_date_idx)
        )

        # --- 2. 填写人员列表表格（仅在有实际内容段落的 block 中执行） ---
        has_content = len(paragraphs) > 1
        if has_content and roster:
            table_actions = self._fill_team_table(
                block, context, roster, explicit_table_index, explicit_col_mapping,
            )

        # --- 3. 插入人员资质/社保图片 ---
        proof_anchors = self._resolve_proof_anchors(paragraphs, explicit_proof_idxs)
        if proof_anchors and roster:
            image_insertions = self._insert_team_images(roster, proof_anchors)

        covered_fields = list({a["field_name"] for a in paragraph_actions})
        if table_actions:
            covered_fields.append("team_roster")
        if image_insertions:
            covered_fields.append("team_images")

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
                "roster_count": len(roster),
            },
        )

    # ---- 签章行 ----

    def _fill_signature(self, paragraphs: list[dict], context: dict,
                        company_name: str,
                        stamp_idx: int | None, date_idx: int | None) -> list[dict]:
        """填写签章行。优先用 Claude 指定的段落 index，否则 fallback 到关键字匹配。"""
        actions: list[dict] = []

        stamp_para = self._find_paragraph_by_index(paragraphs, stamp_idx) if stamp_idx is not None else None
        date_para = self._find_paragraph_by_index(paragraphs, date_idx) if date_idx is not None else None

        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            p_idx = paragraph.get("paragraph_index")

            # 签章
            is_stamp = (stamp_para is not None and paragraph is stamp_para) if stamp_idx is not None \
                else any(raw_text.startswith(kw) for kw in self._STAMP_KEYWORDS)
            if is_stamp:
                actions.append(self._label_value_action(
                    paragraph, field_name="company_name",
                    value=f"投标人电子印章：{company_name}",
                ))

            # 日期
            is_date = (date_para is not None and paragraph is date_para) if date_idx is not None \
                else (raw_text.startswith("日期") and raw_text.endswith("："))
            if is_date:
                service_date = self.get_value(
                    context.get("basic_info", {}),
                    "sign_date.display_default", default="【待人工确认】",
                )
                actions.append(self._label_value_action(
                    paragraph, field_name="service_date",
                    value=f"日期：{service_date}",
                ))

        return actions

    # ---- 图片插入 ----

    def _insert_team_images(self, roster: list[dict], proof_anchors: list[dict]) -> list[dict]:
        """为每个人员插入资质/社保图片。"""
        image_insertions: list[dict] = []
        img_index = 0
        anchor_cursor = 0
        for person in roster:
            name = person.get("name", "?")
            raw_imgs = [p for p in person.get("images", []) if p]
            imgs = [p for p in raw_imgs if Path(p).exists()]
            for bad_path in sorted(set(raw_imgs) - set(imgs)):
                print(
                    f"  [WARNING] service_team.roster[{name}] 图片路径不存在，已跳过: {bad_path}"
                )
            if not imgs:
                continue

            if anchor_cursor < len(proof_anchors):
                anchor = proof_anchors[anchor_cursor]
                label = f"{name} 资质文件"
                anchor_cursor += 1
            else:
                anchor = proof_anchors[-1] if proof_anchors else None
                label = f"{name} 资质文件"
            if anchor is None:
                continue

            for img_i, img_path in enumerate(imgs):
                insertion = self._image_insertion(
                    anchor, f"team_img_{img_index}", img_path,
                    insert_after=True, image_width_inches=5.0, sort_key=img_index,
                )
                if img_i == 0:
                    insertion["metadata"]["label_text"] = label
                image_insertions.append(insertion)
                img_index += 1

        return image_insertions

    # ---- 锚点解析 ----

    def _resolve_proof_anchors(self, paragraphs: list[dict], explicit_indexes: list[int]) -> list[dict]:
        """解析图片锚点。优先用 Claude 指定的 paragraph_index，否则 fallback 到关键字匹配。"""
        if explicit_indexes:
            idx_set = set(explicit_indexes)
            return [p for p in paragraphs if p.get("paragraph_index") in idx_set]
        # fallback
        anchors = []
        for p in paragraphs:
            raw = (p.get("raw_text") or "").strip()
            if len(raw) < 40 and any(kw in raw for kw in self._PROOF_KEYWORDS):
                anchors.append(p)
        return anchors

    # ---- 表格填写 ----

    def _fill_team_table(self, block: dict, context: dict, roster: list[dict],
                         explicit_table_index: int | None,
                         explicit_col_mapping: dict[str, dict]) -> list[dict[str, Any]]:
        """在人员列表表格中填入拟派团队数据。

        所有定位信息优先用 Claude 传入的显式值，没传时才 fallback。
        """
        # 1. 定位表格
        if explicit_table_index is not None:
            target_table = self._find_table_by_index(block, context, explicit_table_index)
        else:
            target_table = self._find_team_table_fallback(block, context)

        if not target_table:
            return []

        rows = target_table.get("rows", [])
        if not rows:
            return []

        # 2. 列映射
        if explicit_col_mapping:
            col_mapping = self._parse_explicit_mapping(explicit_col_mapping)
        else:
            col_mapping = self._detect_column_mapping_fallback(rows[0])

        if not col_mapping:
            return []

        # 3. 填数据
        actions: list[dict[str, Any]] = []
        for person_idx, person in enumerate(roster):
            row_index = person_idx + 1  # 跳过表头
            if row_index >= len(rows):
                break

            for col_index, field_info in col_mapping.items():
                field_name = field_info["field"]
                fmt = field_info.get("format")

                if field_name == "_seq":
                    value = str(person_idx + 1)
                else:
                    raw_value = person.get(field_name, "")
                    if raw_value and fmt:
                        value = fmt.format(value=raw_value)
                    elif raw_value:
                        value = raw_value
                    else:
                        value = "【待人工确认】"

                actions.append(self._table_cell_action(
                    target_table, row_index, col_index,
                    f"roster_{person_idx}_c{col_index}", value,
                ))
        return actions

    # ---- 表格定位 ----

    @staticmethod
    def _find_table_by_index(block: dict, context: dict, table_index: int) -> dict[str, Any] | None:
        """按 Claude 指定的 table_index 精确定位表格。"""
        for table in block.get("metadata", {}).get("tables", []):
            if table.get("table_index") == table_index:
                return table
        for table in context.get("template_tables", []):
            if table.get("table_index") == table_index:
                return table
        return None

    def _find_team_table_fallback(self, block: dict, context: dict) -> dict[str, Any] | None:
        """fallback：按表头特征自动检测人员表格。"""
        for table in block.get("metadata", {}).get("tables", []):
            if self._is_team_table(table):
                return table
        for table in context.get("template_tables", []):
            if self._is_team_table(table):
                return table
        return None

    def _is_team_table(self, table: dict) -> bool:
        """检测是否为人员列表表格——表头含必要关键字且至少含一个可选关键字。"""
        rows = table.get("rows", [])
        if not rows:
            return False
        header = " ".join(str(c) for c in rows[0])
        has_required = all(kw in header for kw in self._TEAM_TABLE_HEADER_REQUIRED)
        has_optional = any(kw in header for kw in self._TEAM_TABLE_HEADER_OPTIONAL)
        return has_required and has_optional

    # ---- 列映射 ----

    @staticmethod
    def _parse_explicit_mapping(raw: dict[str, dict]) -> dict[int, dict]:
        """将 Claude 传入的 column_mapping（key 为字符串列号）转为内部格式。"""
        mapping: dict[int, dict] = {}
        for col_str, info in raw.items():
            try:
                col_idx = int(col_str)
            except (ValueError, TypeError):
                continue
            if isinstance(info, dict) and "field" in info:
                mapping[col_idx] = info
            elif isinstance(info, str):
                mapping[col_idx] = {"field": info}
        return mapping

    def _detect_column_mapping_fallback(self, header_row: list) -> dict[int, dict]:
        """fallback：根据表头行关键字自动检测列映射。"""
        mapping: dict[int, dict] = {}
        used_fields: set[str] = set()

        for col_idx, cell in enumerate(header_row):
            cell_text = str(cell).replace(" ", "").replace("\u3000", "").replace("\n", "").strip()
            for keywords, field_name, fmt in self._HEADER_KEYWORD_MAP:
                if field_name in used_fields:
                    continue
                if any(kw in cell_text for kw in keywords):
                    entry: dict[str, Any] = {"field": field_name}
                    if fmt:
                        entry["format"] = fmt
                    mapping[col_idx] = entry
                    used_fields.add(field_name)
                    break
        return mapping

    # ---- 段落定位 ----

    @staticmethod
    def _find_paragraph_by_index(paragraphs: list[dict], p_index: int) -> dict | None:
        """按 paragraph_index 精确定位段落。"""
        for p in paragraphs:
            if p.get("paragraph_index") == p_index:
                return p
        return None

    # ---- 表格单元格 action ----

    @staticmethod
    def _table_cell_action(table: dict, row_index: int, col_index: int, field_name: str, value: str) -> dict[str, Any]:
        rows = table.get("rows", [])
        anchor_text = rows[row_index][col_index] if row_index < len(rows) and col_index < len(rows[row_index]) else ""
        return {
            "anchor_id": f"t-{table['table_index']}-{row_index}-{col_index}",
            "field_name": field_name,
            "value": value,
            "anchor_text": anchor_text,
            "target_type": "table_cell",
            "status": "ready" if "待" not in value else "blocked",
            "reason": None if "待" not in value else "字段需人工补充",
            "metadata": {
                "table_index": table.get("table_index"),
                "row_index": row_index,
                "col_index": col_index,
                "routes": [f"t-{table['table_index']}-{row_index}-{col_index}"],
                "field_route_count": 1,
            },
        }
