from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.generation.base_doc_builder import BaseDocBuilder


class PerformanceCasesBuilder(BaseDocBuilder):
    """业绩案例 builder — 纯渲染，不做业务判断。

    所有业务逻辑（选哪些案例、选几个、时间范围、图片匹配）
    由 Claude 在步骤 5 完成，通过 instruction.json 的
    performance_cases 字段传入。

    instruction.json 格式：
    {
      "performance_cases": {
        "cat1": [
          {
            "client": "交通银行股份有限公司",
            "contract_title": "交通银行2023年云上房产评估数据采购合同",
            "contract_date": "2023-05-22",
            "bank_level": "总行级",
            "industry": "房地产评估服务",
            "standard_service_type": "房地产评估服务/土地评估服务",
            "contact_name": "李小凡",
            "contact_phone": "021-58589999-2495",
            "resolved_image_paths": ["path/to/img1.png", ...]
          }
        ],
        "cat2": [...],
        "case_proof_anchors": [1722, 1728, 1734],
        "case_table_config": {
          "cat1_table_index": 28,
          "cat2_table_index": 29,
          "column_mapping": {
            "1": {"field": "contract_name"},
            "2": {"field": "sign_time"},
            "3": {"field": "client"},
            "4": {"field": "industry"},
            "5": {"field": "level"},
            "6": {"field": "service_content"}
          },
          "statement_table_index": 30,
          "statement_column_mapping": {
            "1": {"field": "sign_time"},
            "2": {"field": "contract_name"},
            "3": {"field": "service_content"},
            "4": {"field": "client"},
            "5": {"field": "contact_name"},
            "6": {"field": "contact_phone"}
          }
        },
        "field_mapping": {
          "contract_name": "contract_title",
          "sign_time": "contract_date",
          "level": "bank_level",
          "service_content": "standard_service_type",
          "images": "resolved_image_paths"
        }
      }
    }

    字段说明：
    - cat1/cat2：业绩类别，key 由 Claude 根据评标办法命名（可以是 cat1/cat2 也可以是其他名称）
    - case_proof_anchors：图片锚点段落 index 列表
    - case_table_config：表格定位和列映射配置（Claude 读模板后构造）
      - cat1_table_index / cat2_table_index：Claude 指定的案例表格编号
      - column_mapping：列映射。key=列号字符串，value 含 field（case dict 中映射后的字段名）
      - statement_table_index / statement_column_mapping：说明函表格的映射
    - field_mapping：字段名映射。解耦 Builder 内部字段名和 case dict 实际 key
      - key=Builder 内部字段名，value=case dict 中的实际 key（来自 registry）
      - 不传时 Builder 直接用默认字段名（向后兼容）

    不传 case_table_config 时 Builder 走 fallback（按序号前缀和表头关键字自动检测）。
    不传 field_mapping 时 Builder 直接读默认字段名（向后兼容）。
    """

    doc_type = "performance_cases"
    writer_type = "paragraph_compose"
    required_fields = []
    optional_fields = ["performance_images"]

    # Builder 内部使用的默认字段名（标书表格语义）
    _DEFAULT_FIELDS = {
        "client": "client",
        "contract_name": "contract_name",
        "sign_time": "sign_time",
        "level": "level",
        "industry": "industry",
        "service_content": "service_content",
        "contact_name": "contact_name",
        "contact_phone": "contact_phone",
        "images": "images",
    }

    def validate_context(self, context: dict) -> list[str]:
        errors: list[str] = []
        perf_config = context.get("performance_cases")
        if perf_config is None:
            errors.append("缺少 'performance_cases' 字段")
            return errors
        if not isinstance(perf_config, dict):
            errors.append(f"'performance_cases' 应为 dict，实际为 {type(perf_config).__name__}")
            return errors
        cat1 = perf_config.get("cat1", [])
        cat2 = perf_config.get("cat2", [])
        if not isinstance(cat1, list):
            errors.append(f"'performance_cases.cat1' 应为 list，实际为 {type(cat1).__name__}")
        if not isinstance(cat2, list):
            errors.append(f"'performance_cases.cat2' 应为 list，实际为 {type(cat2).__name__}")
        if not cat1 and not cat2:
            errors.append("'performance_cases.cat1' 和 'cat2' 不能同时为空")
        # 关键：cat1_table_index/cat2_table_index 不应在顶层
        for misplaced in ("cat1_table_index", "cat2_table_index", "column_mapping", "statement_table_index"):
            if misplaced in perf_config and misplaced not in ("field_mapping",):
                if misplaced in ("cat1_table_index", "cat2_table_index", "statement_table_index", "column_mapping"):
                    if "case_table_config" not in perf_config or misplaced not in perf_config.get("case_table_config", {}):
                        errors.append(
                            f"'{misplaced}' 错误地放在 performance_cases 顶层，"
                            f"应放在 performance_cases.case_table_config 内部"
                        )
        table_config = perf_config.get("case_table_config")
        if table_config is not None:
            if not isinstance(table_config, dict):
                errors.append(f"'case_table_config' 应为 dict，实际为 {type(table_config).__name__}")
            else:
                for idx_key in ("cat1_table_index", "cat2_table_index", "statement_table_index"):
                    val = table_config.get(idx_key)
                    if val is not None and not isinstance(val, int):
                        errors.append(f"'case_table_config.{idx_key}' 应为 int，实际为 {type(val).__name__}({val!r})")
                col_mapping = table_config.get("column_mapping")
                if col_mapping is not None:
                    if not isinstance(col_mapping, dict):
                        errors.append(f"'case_table_config.column_mapping' 应为 dict")
                    else:
                        for k, v in col_mapping.items():
                            try:
                                int(k)
                            except (ValueError, TypeError):
                                errors.append(f"case_table_config.column_mapping key '{k}' 不是合法列号")
                                break
                            if not isinstance(v, dict) or "field" not in v:
                                errors.append(f"case_table_config.column_mapping['{k}'] 应为含 'field' 键的 dict，实际为 {v!r}")
                                break
        field_mapping = perf_config.get("field_mapping")
        if field_mapping is not None:
            if not isinstance(field_mapping, dict):
                errors.append(f"'field_mapping' 应为 dict[str, str]，实际为 {type(field_mapping).__name__}")
            elif not all(isinstance(v, str) for v in field_mapping.values()):
                errors.append("'field_mapping' 的 value 应全部为 str")
        proof_anchors = perf_config.get("case_proof_anchors")
        if proof_anchors is not None:
            if not isinstance(proof_anchors, list):
                errors.append(f"'case_proof_anchors' 应为 list[int]，实际为 {type(proof_anchors).__name__}")
            elif proof_anchors and not all(isinstance(x, int) for x in proof_anchors):
                errors.append("'case_proof_anchors' 中存在非 int 元素")
        return errors

    def build(self, *, block: dict, mapped_fields: dict[str, str], field_packs: dict[str, dict[str, str]], context: dict):
        perf_config = context.get("performance_cases", {})
        cat1_cases = perf_config.get("cat1", [])
        cat2_cases = perf_config.get("cat2", [])
        all_cases = cat1_cases + cat2_cases
        explicit_anchors = perf_config.get("case_proof_anchors", [])

        # 读取 field_mapping（可选）
        self._field_mapping = {**self._DEFAULT_FIELDS}
        custom_mapping = perf_config.get("field_mapping", {})
        if custom_mapping:
            self._field_mapping.update(custom_mapping)

        company_name = self.get_value(mapped_fields, "company_name")
        paragraphs = block.get("metadata", {}).get("paragraphs", [])
        tables = block.get("metadata", {}).get("tables", [])

        paragraph_actions: list[dict] = []
        table_actions: list[dict] = []
        image_insertions: list[dict] = []

        # 1. 填写签章行
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if raw_text.startswith("投标人电子印章") or raw_text.startswith("投标人（电子印章"):
                paragraph_actions.append(self._label_value_action(
                    paragraph, field_name="company_name",
                    value=f"投标人电子印章：{company_name}",
                ))
            elif raw_text.startswith("日期") and raw_text.endswith("："):
                service_date = self.get_value(
                    context.get("basic_info", {}),
                    "sign_date.display_default", default="【待人工确认】",
                )
                paragraph_actions.append(self._label_value_action(
                    paragraph, field_name="service_date",
                    value=f"日期：{service_date}",
                ))

        # 2. 填充业绩案例表格
        table_config = perf_config.get("case_table_config", {})
        case_col_mapping = self._parse_column_mapping(table_config.get("column_mapping", {}))
        stmt_col_mapping = self._parse_column_mapping(table_config.get("statement_column_mapping", {}))

        # 定位案例表格：优先用 Claude 指定的 table_index，否则 fallback 自动检测
        cat1_table = self._find_table_by_index(
            block, context, table_config.get("cat1_table_index")
        ) if table_config.get("cat1_table_index") is not None else self._find_case_table(tables, prefix="1-")

        cat2_table = self._find_table_by_index(
            block, context, table_config.get("cat2_table_index")
        ) if table_config.get("cat2_table_index") is not None else self._find_case_table(tables, prefix="2-")

        has_case_tables = cat1_table is not None or cat2_table is not None

        if has_case_tables and all_cases:
            if cat1_table:
                table_actions.extend(self._fill_case_table(cat1_table, cat1_cases, "cat1", case_col_mapping))
            if cat2_table:
                table_actions.extend(self._fill_case_table(cat2_table, cat2_cases, "cat2", case_col_mapping))

            # 说明函表格
            stmt_table = self._find_table_by_index(
                block, context, table_config.get("statement_table_index")
            ) if table_config.get("statement_table_index") is not None else self._find_statement_table(tables)
            if stmt_table:
                table_actions.extend(self._fill_statement_table(stmt_table, all_cases, stmt_col_mapping))

        # 3. 替换 XXXXXXXXX / XXX 占位符（用 cat1/cat2 数量）
        for paragraph in paragraphs:
            raw_text = (paragraph.get("raw_text") or "").strip()
            if "XXXXXXXXX" not in raw_text:
                continue
            count = len(cat1_cases) if not any(
                a["field_name"] == "case_count" for a in paragraph_actions
            ) else len(cat2_cases)
            new_text = raw_text.replace("XXXXXXXXX", str(count))
            paragraph_actions.append(self._label_value_action(
                paragraph, field_name="case_count", value=new_text,
            ))

        # 4. 插入业绩合同图片——按锚点分组
        case_anchors = self._resolve_anchors(paragraphs, explicit_anchors)
        if case_anchors and all_cases:
            case_labels: list[str] = []
            for i in range(len(all_cases)):
                if i < len(cat1_cases):
                    case_labels.append(f"1-{i + 1}")
                else:
                    case_labels.append(f"2-{i - len(cat1_cases) + 1}")

            img_index = 0
            images_key = self._field_mapping["images"]
            client_key = self._field_mapping["client"]
            for case_idx, case in enumerate(all_cases):
                imgs = [p for p in case.get(images_key, []) if p and Path(p).exists()]
                if not imgs:
                    continue

                client_name = case.get(client_key, "")
                if case_idx < len(case_anchors):
                    anchor = case_anchors[case_idx]
                    seq = case_labels[case_idx]
                    new_title = f"案例{seq}证明文件（{client_name}）"
                    paragraph_actions.append(self._label_value_action(
                        anchor, field_name=f"case_title_{case_idx}", value=new_title,
                    ))
                    label = None
                else:
                    anchor = case_anchors[-1]
                    seq = case_labels[case_idx]
                    label = f"案例{seq}证明文件（{client_name}）"

                for img_i, img_path in enumerate(imgs):
                    insertion = self._image_insertion(
                        anchor, f"performance_{img_index}", img_path,
                        insert_after=True, image_width_inches=5.0, sort_key=img_index,
                    )
                    if label and img_i == 0:
                        insertion["metadata"]["label_text"] = label
                    image_insertions.append(insertion)
                    img_index += 1

        covered_fields = list({a["field_name"] for a in paragraph_actions})
        if table_actions:
            covered_fields.append("performance_table")
        if image_insertions:
            covered_fields.append("performance_images")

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
                "cat1_count": len(cat1_cases),
                "cat2_count": len(cat2_cases),
            },
        )

    # ---- 字段映射 ----

    def _f(self, field_name: str) -> str:
        """通过 field_mapping 解析实际的 case dict key。"""
        return self._field_mapping.get(field_name, field_name)

    # ---- 锚点解析 ----

    def _resolve_anchors(self, paragraphs: list[dict], explicit_indexes: list[int]) -> list[dict]:
        """解析案例证明文件锚点。优先用 Claude 指定的 paragraph_index，否则自动检测。"""
        if explicit_indexes:
            idx_set = set(explicit_indexes)
            return [p for p in paragraphs if p.get("paragraph_index") in idx_set]
        anchors = []
        for p in paragraphs:
            raw = (p.get("raw_text") or "").strip()
            if "案例" in raw and "证明文件" in raw and len(raw) < 30:
                anchors.append(p)
        return anchors

    # ---- 表格辅助方法 ----

    @staticmethod
    def _parse_column_mapping(raw: dict[str, dict]) -> dict[int, dict]:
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

    @staticmethod
    def _find_table_by_index(block: dict, context: dict, table_index: int | None) -> dict[str, Any] | None:
        """按 Claude 指定的 table_index 精确定位表格。"""
        if table_index is None:
            return None
        for table in block.get("metadata", {}).get("tables", []):
            if table.get("table_index") == table_index:
                return table
        for table in context.get("template_tables", []):
            if table.get("table_index") == table_index:
                return table
        return None

    def _find_case_table(self, tables: list[dict], prefix: str) -> dict[str, Any] | None:
        """fallback：按序号前缀（如 '1-' 或 '2-'）找到对应的业绩案例表格。"""
        for table in tables:
            rows = table.get("rows", [])
            if len(rows) < 2:
                continue
            for row in rows[1:]:
                if row and str(row[0]).startswith(prefix):
                    return table
        return None

    def _fill_case_table(self, table: dict, cases: list[dict], category: str,
                         col_mapping: dict[int, dict] | None = None) -> list[dict[str, Any]]:
        """将业绩案例数据填入表格。

        case 数 > 物理行数时，先发出 table_row_insert 扩容 action，再为新增行填序号列。
        """
        actions: list[dict[str, Any]] = []
        rows = table.get("rows", [])
        if not rows or len(rows) < 2:
            return actions

        data_start = 1
        for ri in range(1, len(rows)):
            if rows[ri] and str(rows[ri][0]).strip() and str(rows[ri][0])[0].isdigit():
                data_start = ri
                break

        available_rows = len(rows) - data_start
        needed_rows = len(cases)
        extra_rows = max(0, needed_rows - available_rows)

        if extra_rows > 0:
            template_row_index = self._pick_template_data_row(rows, data_start)
            actions.append(self._table_row_insert_action(
                table, template_row_index=template_row_index, count=extra_rows,
            ))

        effective_mapping = col_mapping if col_mapping else self._default_case_col_mapping()

        for i, case in enumerate(cases):
            row_index = data_start + i
            for col_index, field_info in effective_mapping.items():
                if col_index >= len(rows[0]):
                    continue
                field_name = field_info["field"]
                actual_key = self._f(field_name)
                value = case.get(actual_key, "【待人工确认】")
                if not value:
                    if field_name in {"contact_name", "contact_phone"}:
                        value = "详见合同证明文件"
                    else:
                        value = "【待人工确认】"
                actions.append(self._table_cell_action(
                    table, row_index, col_index,
                    f"{category}_{i}_c{col_index}", str(value),
                ))

            # 始终写序号列（覆盖模板原序号 "1/2/3/…"），保证数字连续无跳号
            actions.append(self._table_cell_action(
                table, row_index, 0,
                f"{category}_{i}_seq", str(i + 1),
            ))
        return actions

    def _default_case_col_mapping(self) -> dict[int, dict]:
        """默认案例列表表格的列映射（fallback）。"""
        return {
            1: {"field": "contract_name"},
            2: {"field": "sign_time"},
            3: {"field": "client"},
            4: {"field": "industry"},
            5: {"field": "level"},
            6: {"field": "service_content"},
        }

    def _find_statement_table(self, tables: list[dict]) -> dict[str, Any] | None:
        """fallback：找到说明函表格（表头含'甲方单位'+'联系人'+'证明文件'）。"""
        for table in tables:
            rows = table.get("rows", [])
            if not rows:
                continue
            header = " ".join(str(c) for c in rows[0])
            if "甲方单位" in header and "联系人" in header and "证明文件" in header:
                return table
        return None

    def _fill_statement_table(self, table: dict, cases: list[dict],
                              col_mapping: dict[int, dict] | None = None) -> list[dict[str, Any]]:
        """填充说明函表格。

        优先用 Claude 传入的 col_mapping 动态映射，否则 fallback 到硬编码默认列。
        """
        actions = []
        rows = table.get("rows", [])

        if col_mapping:
            effective_mapping = col_mapping
        else:
            effective_mapping = self._default_statement_col_mapping()

        for i, case in enumerate(cases):
            row_index = i + 1
            if row_index >= len(rows):
                break
            for col_index, field_info in effective_mapping.items():
                if col_index >= len(rows[0]):
                    continue
                field_name = field_info["field"]
                actual_key = self._f(field_name)
                value = case.get(actual_key, "【待人工确认】")
                if not value:
                    if field_name in {"contact_name", "contact_phone"}:
                        value = "详见合同证明文件"
                    else:
                        value = "【待人工确认】"
                actions.append(self._table_cell_action(
                    table, row_index, col_index,
                    f"stmt_{i}_c{col_index}", str(value),
                ))
        return actions

    def _default_statement_col_mapping(self) -> dict[int, dict]:
        """默认说明函表格的列映射（fallback）。"""
        return {
            1: {"field": "sign_time"},
            2: {"field": "contract_name"},
            3: {"field": "service_content"},
            4: {"field": "client"},
            5: {"field": "contact_name"},
            6: {"field": "contact_phone"},
        }

    @staticmethod
    def _pick_template_data_row(rows: list[list], data_start: int) -> int:
        """选择复制行的模板：优先最后一行序号是纯数字的行，避开 '…' 占位行。

        若没有任何数字序号行（全 '…'），回退到 data_start。
        """
        for ri in range(len(rows) - 1, data_start - 1, -1):
            if ri >= len(rows):
                continue
            seq = str(rows[ri][0]).strip() if rows[ri] else ""
            if seq.isdigit():
                return ri
        return data_start

    @staticmethod
    def _table_row_insert_action(table: dict, template_row_index: int, count: int) -> dict[str, Any]:
        return {
            "anchor_id": f"t-{table['table_index']}-insert",
            "field_name": "performance_table_extend",
            "value": "",
            "anchor_text": "",
            "target_type": "table_row_insert",
            "status": "ready",
            "reason": None,
            "metadata": {
                "table_index": table.get("table_index"),
                "template_row_index": template_row_index,
                "insert_count": count,
                "routes": [f"t-{table['table_index']}-insert"],
                "field_route_count": 1,
            },
        }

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
