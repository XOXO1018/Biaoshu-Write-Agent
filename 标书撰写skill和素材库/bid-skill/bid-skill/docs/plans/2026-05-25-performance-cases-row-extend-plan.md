# 业绩表行扩展（performance_cases row extend）实现 Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 当业绩 case 数 > 模板表格行数时，Builder 显式发出 `table_row_insert` action，Writer 复制末行扩容并保留格式，新行序号由 Builder 写入数字（中行项目第 5 条「中信」案例可入表）。

**Architecture:** Builder-Writer 分离模式 — Builder 在 `_fill_case_table` 检测扩容需求，把 row_insert dict 塞进 render_plan 的 `table_actions` 列表（target_type 字段区分）；ParagraphComposeWriter 改成按 item 的 target_type 路由；MinimalDocxEditor 新增 `_apply_table_row_insert` 用 `deepcopy(_tr)` 复制 XML；FillActionRehearsal 新增 3 个校验拦截非法扩容。

**Tech Stack:** Python 3.11, python-docx, dataclass, pytest

---

## 文件结构

**修改：**
- `bid-skill/app/generation/builders/performance_cases_builder.py` — 添加扩容检测、序号写入
- `bid-skill/app/generation/writers/paragraph_compose_writer.py` — target_type 从硬编码改成读 item
- `bid-skill/app/generation/minimal_docx_editor.py` — 新增 `_apply_table_row_insert`，调整 render_from_source 处理顺序
- `bid-skill/app/quality/rehearsal.py` — `rehearse` 路由新 target_type，新增 `_check_row_insert`，并在 `_check_table` 里把扩容算进 `effective_max_rows`

**新增：**
- `bid-skill/tests/test_performance_row_extend.py` — Builder 端单元测试
- `bid-skill/tests/test_regression/test_performance_table_row_extend.py` — 端到端回归

**只读参考：**
- `bid-skill/app/generation/content_filler.py` — FillAction dataclass 定义
- `bid-skill/docs/plans/2026-05-25-performance-cases-row-extend-design.md` — 配套设计

---

## Task 1: Writer 改造 — target_type 从 item 读

**Files:**
- Modify: `bid-skill/app/generation/writers/paragraph_compose_writer.py:29-42`
- Test: `bid-skill/tests/test_performance_row_extend.py` (新建)

- [ ] **Step 1.1: 创建测试文件并写第一个失败测试**

新建 `bid-skill/tests/test_performance_row_extend.py`：

```python
from app.generation.writers.paragraph_compose_writer import ParagraphComposeWriter


def test_writer_preserves_row_insert_target_type():
    """row_insert dict 应该被转成 target_type='table_row_insert' 的 FillAction，不被硬编码成 table_cell。"""
    render_plan = {
        "paragraph_actions": [],
        "table_actions": [
            {
                "anchor_id": "t-24-insert",
                "field_name": "performance_table_extend",
                "value": "",
                "target_type": "table_row_insert",
                "status": "ready",
                "metadata": {
                    "table_index": 24,
                    "template_row_index": 3,
                    "insert_count": 1,
                },
            },
            {
                "anchor_id": "t-24-1-1",
                "field_name": "cat1_0_c1",
                "value": "2025-09",
                "target_type": "table_cell",
                "status": "ready",
                "metadata": {"table_index": 24, "row_index": 1, "col_index": 1},
            },
        ],
        "image_insertions": [],
        "covered_fields": [],
    }

    writer = ParagraphComposeWriter()
    result = writer.write(render_plan=render_plan, context={})

    actions = result.actions
    row_inserts = [a for a in actions if a.target_type == "table_row_insert"]
    table_cells = [a for a in actions if a.target_type == "table_cell"]

    assert len(row_inserts) == 1, f"row_insert action 应保留 target_type，实际 {[a.target_type for a in actions]}"
    assert row_inserts[0].metadata["template_row_index"] == 3
    assert row_inserts[0].metadata["insert_count"] == 1
    assert len(table_cells) == 1
```

- [ ] **Step 1.2: 运行测试，确认失败**

```
cd bid-skill && python3.11 -m pytest tests/test_performance_row_extend.py::test_writer_preserves_row_insert_target_type -v
```

预期：FAIL，断言 `row_inserts` 长度为 0（因为现状硬编码 table_cell）

- [ ] **Step 1.3: 修改 paragraph_compose_writer.py 第 29-42 行**

`bid-skill/app/generation/writers/paragraph_compose_writer.py` 第 29-42 行的 `for item in render_plan.get("table_actions", []):` 块：

原：
```python
for item in render_plan.get("table_actions", []):
    actions.append(
        FillAction(
            anchor_id=item["anchor_id"],
            field_name=item["field_name"],
            value=str(item.get("value", "")),
            preserve_underline=False,
            anchor_text=item.get("anchor_text"),
            target_type="table_cell",
            status=item.get("status", "ready"),
            reason=item.get("reason"),
            metadata=item.get("metadata", {}),
        )
    )
```

改为：
```python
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
```

同时把 `metadata` 里 `paragraph_action_count` 和 `table_action_count` 的统计逻辑更新（line 62-63）：

原：
```python
"paragraph_action_count": len([a for a in actions if a.target_type != "table_cell"]),
"table_action_count": len([a for a in actions if a.target_type == "table_cell"]),
```

改为：
```python
"paragraph_action_count": len([a for a in actions if a.target_type not in ("table_cell", "table_row_insert")]),
"table_action_count": len([a for a in actions if a.target_type in ("table_cell", "table_row_insert")]),
```

- [ ] **Step 1.4: 运行测试，确认通过**

```
cd bid-skill && python3.11 -m pytest tests/test_performance_row_extend.py::test_writer_preserves_row_insert_target_type -v
```

预期：PASS

- [ ] **Step 1.5: 跑全套现有测试确认无回归**

```
cd bid-skill && python3.11 -m pytest tests/ -v
```

预期：所有原有测试 PASS（特别关注 `test_builder_assertions.py`、`test_rehearsal.py`、`test_regression/`）

- [ ] **Step 1.6: 提交**

```bash
git add bid-skill/app/generation/writers/paragraph_compose_writer.py bid-skill/tests/test_performance_row_extend.py
git commit -m "refactor(writer): paragraph_compose_writer reads target_type from item (enables table_row_insert)"
```

---

## Task 2: Builder 改造 — `_pick_template_data_row` + `_table_row_insert_action`

**Files:**
- Modify: `bid-skill/app/generation/builders/performance_cases_builder.py` (新增两个辅助方法)
- Test: `bid-skill/tests/test_performance_row_extend.py` (追加)

- [ ] **Step 2.1: 追加失败测试 — pick_template_data_row**

在 `bid-skill/tests/test_performance_row_extend.py` 文件末尾追加：

```python
from app.generation.builders.performance_cases_builder import PerformanceCasesBuilder


def test_pick_template_data_row_returns_last_numeric_row():
    """优先选最后一个序号是纯数字的行（避开 '…' 占位行）。"""
    builder = PerformanceCasesBuilder()
    rows = [
        ["序号", "时间", "项目", "客户"],
        ["1", "", "", ""],
        ["2", "", "", ""],
        ["3", "", "", ""],
        ["…", "", "", ""],
    ]
    assert builder._pick_template_data_row(rows, data_start=1) == 3


def test_pick_template_data_row_falls_back_to_data_start():
    """所有数据行都是占位（如全 '…'）时回退到 data_start。"""
    builder = PerformanceCasesBuilder()
    rows = [
        ["序号", "时间", "项目"],
        ["…", "", ""],
        ["…", "", ""],
    ]
    assert builder._pick_template_data_row(rows, data_start=1) == 1


def test_table_row_insert_action_shape():
    """row_insert action dict 应符合设计 schema。"""
    builder = PerformanceCasesBuilder()
    table = {"table_index": 24, "rows": [["序号"], ["1"], ["2"]]}
    action = builder._table_row_insert_action(table, template_row_index=2, count=3)
    assert action["target_type"] == "table_row_insert"
    assert action["status"] == "ready"
    assert action["metadata"]["table_index"] == 24
    assert action["metadata"]["template_row_index"] == 2
    assert action["metadata"]["insert_count"] == 3
    assert action["anchor_id"] == "t-24-insert"
```

- [ ] **Step 2.2: 运行测试，确认失败**

```
cd bid-skill && python3.11 -m pytest tests/test_performance_row_extend.py::test_pick_template_data_row_returns_last_numeric_row tests/test_performance_row_extend.py::test_pick_template_data_row_falls_back_to_data_start tests/test_performance_row_extend.py::test_table_row_insert_action_shape -v
```

预期：FAIL，AttributeError: `'PerformanceCasesBuilder' object has no attribute '_pick_template_data_row'`

- [ ] **Step 2.3: 在 performance_cases_builder.py 中添加两个辅助方法**

在 `bid-skill/app/generation/builders/performance_cases_builder.py` 的 `_table_cell_action` 静态方法之前（约 line 479 处）插入：

```python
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
        """构造 table_row_insert action — 让 Writer 复制模板行扩容。"""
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
```

- [ ] **Step 2.4: 运行测试，确认通过**

```
cd bid-skill && python3.11 -m pytest tests/test_performance_row_extend.py -v
```

预期：4 个测试全 PASS（含 Task 1 的那个）

- [ ] **Step 2.5: 提交**

```bash
git add bid-skill/app/generation/builders/performance_cases_builder.py bid-skill/tests/test_performance_row_extend.py
git commit -m "feat(performance_cases): add _pick_template_data_row + _table_row_insert_action helpers"
```

---

## Task 3: Builder `_fill_case_table` 改造 — 扩容判断 + 序号列

**Files:**
- Modify: `bid-skill/app/generation/builders/performance_cases_builder.py:369-409` (`_fill_case_table`)
- Test: `bid-skill/tests/test_performance_row_extend.py` (追加)

- [ ] **Step 3.1: 追加端到端 Builder 测试**

在 `bid-skill/tests/test_performance_row_extend.py` 末尾追加：

```python
def _make_table(table_index: int, header: list[str], data_rows: list[list[str]]) -> dict:
    return {
        "table_index": table_index,
        "rows": [header] + data_rows,
        "metadata": {"tables": []},
    }


def test_fill_case_table_no_extend_when_rows_sufficient():
    """case 数 ≤ 数据行数时不应产 row_insert action。"""
    builder = PerformanceCasesBuilder()
    builder._field_mapping = {**PerformanceCasesBuilder._DEFAULT_FIELDS}
    table = _make_table(24, ["序号", "时间", "客户"], [["1", "", ""], ["2", "", ""], ["3", "", ""], ["…", "", ""]])
    cases = [
        {"sign_time": "2025-01", "client": "A"},
        {"sign_time": "2025-02", "client": "B"},
    ]
    col_mapping = {1: {"field": "sign_time"}, 2: {"field": "client"}}
    actions = builder._fill_case_table(table, cases, "cat1", col_mapping)
    inserts = [a for a in actions if a.get("target_type") == "table_row_insert"]
    assert inserts == [], f"不应有 row_insert，实际 {inserts}"


def test_fill_case_table_emits_row_insert_when_cases_overflow():
    """case 数 > 数据行数时应产 1 条 row_insert action（count = 差额），并为新增行填序号列。"""
    builder = PerformanceCasesBuilder()
    builder._field_mapping = {**PerformanceCasesBuilder._DEFAULT_FIELDS}
    # 5 case，模板 4 数据行 (1/2/3/…) → 需扩 1 行
    table = _make_table(24, ["序号", "时间", "客户"], [["1", "", ""], ["2", "", ""], ["3", "", ""], ["…", "", ""]])
    cases = [
        {"sign_time": "2025-01", "client": "A"},
        {"sign_time": "2025-02", "client": "B"},
        {"sign_time": "2025-03", "client": "C"},
        {"sign_time": "2025-04", "client": "D"},
        {"sign_time": "2025-05", "client": "E"},
    ]
    col_mapping = {1: {"field": "sign_time"}, 2: {"field": "client"}}
    actions = builder._fill_case_table(table, cases, "cat1", col_mapping)

    inserts = [a for a in actions if a.get("target_type") == "table_row_insert"]
    assert len(inserts) == 1, f"应产 1 条 row_insert，实际 {len(inserts)}"
    assert inserts[0]["metadata"]["insert_count"] == 1
    assert inserts[0]["metadata"]["template_row_index"] == 3   # 最后数字行

    # 第 5 case（i=4）应有序号列 action（col 0 = "5"）
    seq_actions = [a for a in actions if a.get("field_name") == "cat1_4_seq"]
    assert len(seq_actions) == 1
    assert seq_actions[0]["value"] == "5"
    assert seq_actions[0]["metadata"]["col_index"] == 0
    assert seq_actions[0]["metadata"]["row_index"] == 5   # data_start(1) + i(4)

    # 第 5 case 的列映射 action 也应该存在（row_index=5）
    c1_actions = [a for a in actions if a.get("field_name") == "cat1_4_c1"]
    assert len(c1_actions) == 1
    assert c1_actions[0]["metadata"]["row_index"] == 5
    assert c1_actions[0]["value"] == "2025-05"


def test_fill_case_table_emits_no_insert_when_no_data_rows():
    """整个表只有表头时 Builder 不产 row_insert action（让 rehearsal 用 target_oob 拦截 cell action）。"""
    builder = PerformanceCasesBuilder()
    builder._field_mapping = {**PerformanceCasesBuilder._DEFAULT_FIELDS}
    table = _make_table(99, ["序号", "时间"], [])
    cases = [{"sign_time": "2025-01"}]
    actions = builder._fill_case_table(table, cases, "cat1", {1: {"field": "sign_time"}})
    inserts = [a for a in actions if a.get("target_type") == "table_row_insert"]
    assert inserts == []
```

- [ ] **Step 3.2: 运行测试，确认失败**

```
cd bid-skill && python3.11 -m pytest tests/test_performance_row_extend.py -v
```

预期：3 个新测试 FAIL（中间 case 数超表时仍走 `break` 静默截断逻辑）

- [ ] **Step 3.3: 改造 `_fill_case_table`**

`bid-skill/app/generation/builders/performance_cases_builder.py` 第 369-409 行替换为：

```python
    def _fill_case_table(self, table: dict, cases: list[dict], category: str,
                         col_mapping: dict[int, dict] | None = None) -> list[dict[str, Any]]:
        """将业绩案例数据填入表格。

        case 数 > 物理行数时，先发出 table_row_insert 扩容 action，再为新增行填序号列。
        """
        actions: list[dict[str, Any]] = []
        rows = table.get("rows", [])
        if not rows or len(rows) < 2:
            # 没有数据行 — 不扩容，由 rehearsal 用 target_oob 规则拦截后续 cell action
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
            # 不再 break：扩容已发出，行号在 Writer 端会被新增的物理行覆盖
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

            # 扩容新增行需要 Builder 写序号列（col 0），原模板行的 "1/2/3" 保留
            if i >= available_rows:
                actions.append(self._table_cell_action(
                    table, row_index, 0,
                    f"{category}_{i}_seq", str(i + 1),
                ))
        return actions
```

- [ ] **Step 3.4: 运行测试，确认通过**

```
cd bid-skill && python3.11 -m pytest tests/test_performance_row_extend.py -v
```

预期：所有 7 个测试 PASS

- [ ] **Step 3.5: 跑现有测试套确认无回归**

```
cd bid-skill && python3.11 -m pytest tests/ -v --ignore=tests/test_regression
cd bid-skill && python3.11 -m pytest tests/test_regression/ -v
```

预期：旧测试全 PASS（特别看 `test_附件6_7_业绩案例` 等业绩相关回归）

- [ ] **Step 3.6: 提交**

```bash
git add bid-skill/app/generation/builders/performance_cases_builder.py bid-skill/tests/test_performance_row_extend.py
git commit -m "feat(performance_cases): emit table_row_insert when cases exceed table rows; write seq column for new rows"
```

---

## Task 4: Writer — `_apply_table_row_insert` 实现

**Files:**
- Modify: `bid-skill/app/generation/minimal_docx_editor.py` (新增方法 + render_from_source 处理顺序)
- Test: `bid-skill/tests/test_performance_row_extend.py` (追加)

- [ ] **Step 4.1: 追加 Writer 端测试**

在 `bid-skill/tests/test_performance_row_extend.py` 末尾追加：

```python
import io
from docx import Document
from app.generation.minimal_docx_editor import MinimalDocxEditor
from app.generation.content_filler import FillAction


def _build_docx_with_table(tmp_path):
    """构造一个最小 docx：1 个段落 + 1 个 5 行 9 列表格（序号 / 8 列内容）。"""
    doc = Document()
    doc.add_paragraph("dummy header paragraph")
    table = doc.add_table(rows=5, cols=9)
    table.rows[0].cells[0].text = "序号"
    for i in range(1, 9):
        table.rows[0].cells[i].text = f"col{i}"
    for ri in range(1, 4):
        table.rows[ri].cells[0].text = str(ri)
    table.rows[4].cells[0].text = "…"
    path = tmp_path / "src.docx"
    doc.save(str(path))
    return path


def test_apply_table_row_insert_adds_rows_and_clears_text(tmp_path):
    """row_insert action 应让目标 docx 表格行数增加，新行 cell 文本清空，原有行不变。"""
    src = _build_docx_with_table(tmp_path)
    out = tmp_path / "out.docx"

    # 模拟 ordered_template_nodes：1 paragraph + 1 table
    ordered_nodes = [
        {"order_index": 0, "node_type": "paragraph", "paragraph_index": 0},
        {"order_index": 1, "node_type": "table", "table_index": 24},
    ]

    insert_action = FillAction(
        anchor_id="t-24-insert",
        field_name="performance_table_extend",
        value="",
        target_type="table_row_insert",
        status="ready",
        metadata={"table_index": 24, "template_row_index": 3, "insert_count": 2},
    )

    editor = MinimalDocxEditor()
    editor.render_from_source(
        source_doc_path=str(src),
        output_path=str(out),
        ordered_template_nodes=ordered_nodes,
        actions=[insert_action],
    )

    rendered = Document(str(out))
    assert len(rendered.tables) == 1
    table = rendered.tables[0]
    assert len(table.rows) == 7, f"扩容后应有 7 行，实际 {len(table.rows)}"

    # 原 0~4 行内容保留
    assert table.rows[0].cells[0].text == "序号"
    assert table.rows[1].cells[0].text == "1"
    assert table.rows[4].cells[0].text == "…"

    # 新增行 5、6 应该被清空
    for new_ri in (5, 6):
        for ci in range(9):
            assert table.rows[new_ri].cells[ci].text == "", \
                f"新行 row={new_ri} col={ci} 应为空，实际 '{table.rows[new_ri].cells[ci].text}'"


def test_apply_table_row_insert_runs_before_table_cell(tmp_path):
    """row_insert 必须先于 table_cell 处理，否则 table_cell 会因 row_index 越界被静默跳过。"""
    src = _build_docx_with_table(tmp_path)
    out = tmp_path / "out.docx"
    ordered_nodes = [
        {"order_index": 0, "node_type": "paragraph", "paragraph_index": 0},
        {"order_index": 1, "node_type": "table", "table_index": 24},
    ]

    insert_action = FillAction(
        anchor_id="t-24-insert", field_name="extend", value="",
        target_type="table_row_insert", status="ready",
        metadata={"table_index": 24, "template_row_index": 3, "insert_count": 1},
    )
    cell_action_new_row = FillAction(
        anchor_id="t-24-5-1", field_name="cat1_4_c1", value="2025-05",
        target_type="table_cell", status="ready",
        metadata={"table_index": 24, "row_index": 5, "col_index": 1},
    )

    editor = MinimalDocxEditor()
    editor.render_from_source(
        source_doc_path=str(src), output_path=str(out),
        ordered_template_nodes=ordered_nodes,
        actions=[cell_action_new_row, insert_action],   # 注意顺序：cell 在前
    )

    rendered = Document(str(out))
    assert rendered.tables[0].rows[5].cells[1].text == "2025-05"
```

- [ ] **Step 4.2: 运行测试，确认失败**

```
cd bid-skill && python3.11 -m pytest tests/test_performance_row_extend.py::test_apply_table_row_insert_adds_rows_and_clears_text tests/test_performance_row_extend.py::test_apply_table_row_insert_runs_before_table_cell -v
```

预期：FAIL（rendered table 仍 5 行，因为 row_insert 没被处理）

- [ ] **Step 4.3: 在 minimal_docx_editor.py 添加 `_apply_table_row_insert` 方法**

在 `bid-skill/app/generation/minimal_docx_editor.py` 的 `_apply_table_action` 方法（约 line 227）之前插入：

```python
    def _apply_table_row_insert(self, document: Document, action: FillAction, table_map: dict[int, int]) -> None:
        """根据 row_insert action 复制模板行扩容表格。

        - 用 deepcopy 复制目标行的 _tr XML 元素（保留单元格格式、字体、对齐、边框）
        - 复制后清空新行所有 cell 的文本（避免把模板序号 "1/2/3/…" 也复制过去）
        - 静默跳过非法目标（与现有 _apply_table_action 风格一致；rehearsal 已在前置阶段拦截）
        """
        meta = action.metadata
        table_index = meta.get("table_index")
        template_row_index = meta.get("template_row_index")
        insert_count = meta.get("insert_count", 0)

        if table_index is None or template_row_index is None or insert_count <= 0:
            return
        if table_index not in table_map:
            return

        table = document.tables[table_map[table_index]]
        if template_row_index >= len(table.rows) or template_row_index < 0:
            return

        template_tr = table.rows[template_row_index]._tr
        for _ in range(insert_count):
            new_tr = deepcopy(template_tr)
            table._tbl.append(new_tr)

            # 清空新行所有 cell 文本（保留段落 + run 的字体属性，只清 text 节点）
            new_row = table.rows[-1]
            for cell in new_row.cells:
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        run.text = ""
                    # 保留至少一个 run 用于后续 fill；若已无 run 则不补
                if not cell.paragraphs:
                    cell.text = ""
```

- [ ] **Step 4.4: 修改 `render_from_source` 在 table_cell 之前处理 row_insert**

`bid-skill/app/generation/minimal_docx_editor.py` 约 line 68-81 当前的主循环：

```python
        # 普通 actions（修改已有段落/表格，不插入新元素）
        region_fill_actions = []
        for action in actions:
            if not self._should_apply_action(action):
                continue
            if action.metadata.get("render_mode") == "fill_empty_region":
                region_fill_actions.append(action)
            elif action.metadata.get("render_mode") == "docx_merge":
                continue  # docx_merge 在后续阶段单独处理
            elif action.target_type == "table_cell":
                self._apply_table_action(target_doc, action, table_map)
            else:
                self._apply_paragraph_action(target_doc, action, para_map)
```

改成：

```python
        # row_insert 优先处理 — 扩容表格，让后续 table_cell 能找到新增行
        for action in actions:
            if not self._should_apply_action(action):
                continue
            if getattr(action, "target_type", None) == "table_row_insert":
                self._apply_table_row_insert(target_doc, action, table_map)

        # 普通 actions（修改已有段落/表格，不插入新元素）
        region_fill_actions = []
        for action in actions:
            if not self._should_apply_action(action):
                continue
            if getattr(action, "target_type", None) == "table_row_insert":
                continue  # 已在前置阶段处理
            if action.metadata.get("render_mode") == "fill_empty_region":
                region_fill_actions.append(action)
            elif action.metadata.get("render_mode") == "docx_merge":
                continue  # docx_merge 在后续阶段单独处理
            elif action.target_type == "table_cell":
                self._apply_table_action(target_doc, action, table_map)
            else:
                self._apply_paragraph_action(target_doc, action, para_map)
```

- [ ] **Step 4.5: 运行测试，确认通过**

```
cd bid-skill && python3.11 -m pytest tests/test_performance_row_extend.py -v
```

预期：所有 9 个测试 PASS

- [ ] **Step 4.6: 跑全套测试确认无回归**

```
cd bid-skill && python3.11 -m pytest tests/ -v
```

预期：所有测试 PASS

- [ ] **Step 4.7: 提交**

```bash
git add bid-skill/app/generation/minimal_docx_editor.py bid-skill/tests/test_performance_row_extend.py
git commit -m "feat(writer): _apply_table_row_insert clones template _tr; runs before table_cell"
```

---

## Task 5: Rehearsal 校验扩展

**Files:**
- Modify: `bid-skill/app/quality/rehearsal.py` (rehearse 路由 + 新方法 + _check_table 调整)
- Test: `bid-skill/tests/test_performance_row_extend.py` (追加)

- [ ] **Step 5.1: 追加 rehearsal 端测试**

在 `bid-skill/tests/test_performance_row_extend.py` 末尾追加：

```python
from app.quality.rehearsal import FillActionRehearsal


def _make_parsed_with_table(table_index: int, rows_count: int, cols_count: int) -> dict:
    """构造最小 tender_parsed for rehearsal — 只含一个表。"""
    return {
        "template_paragraphs": [{"paragraph_index": 0, "raw_text": "anchor"}],
        "template_tables": [{
            "table_index": table_index,
            "rows": [[""] * cols_count for _ in range(rows_count)],
        }],
    }


def test_rehearsal_passes_row_insert_then_overflow_cell():
    """row_insert + 新行 cell 组合在 rehearsal 应通过（扩容后总行数足够）。"""
    parsed = _make_parsed_with_table(24, rows_count=5, cols_count=9)
    engine = FillActionRehearsal(parsed)

    actions = [
        {
            "target_type": "table_row_insert",
            "anchor_id": "t-24-insert",
            "field_name": "extend",
            "value": "",
            "status": "ready",
            "metadata": {"table_index": 24, "template_row_index": 3, "insert_count": 1},
        },
        {
            "target_type": "table_cell",
            "anchor_id": "t-24-5-1",
            "field_name": "cat1_4_c1",
            "value": "2025-05",
            "status": "ready",
            "metadata": {"table_index": 24, "row_index": 5, "col_index": 1},   # 原表只 5 行（索引 0~4），扩 1 后能容纳 row 5
        },
    ]
    report = engine.rehearse(actions)
    errors = [i for i in report.issues if i.severity == "error"]
    assert errors == [], f"应无错误，实际 {errors}"


def test_rehearsal_blocks_row_insert_with_invalid_template_row():
    """template_row_index 越界应被 rehearsal 拦截。"""
    parsed = _make_parsed_with_table(24, rows_count=5, cols_count=9)
    engine = FillActionRehearsal(parsed)

    actions = [{
        "target_type": "table_row_insert",
        "anchor_id": "t-24-insert",
        "field_name": "extend",
        "value": "",
        "status": "ready",
        "metadata": {"table_index": 24, "template_row_index": 99, "insert_count": 1},
    }]
    report = engine.rehearse(actions)
    errors = [i for i in report.issues if i.severity == "error"]
    assert len(errors) == 1
    assert "template_row_index" in errors[0].message


def test_rehearsal_blocks_row_insert_with_unknown_table():
    """table_index 不存在应被 rehearsal 拦截。"""
    parsed = _make_parsed_with_table(24, rows_count=5, cols_count=9)
    engine = FillActionRehearsal(parsed)

    actions = [{
        "target_type": "table_row_insert",
        "anchor_id": "t-99-insert",
        "field_name": "extend",
        "value": "",
        "status": "ready",
        "metadata": {"table_index": 99, "template_row_index": 1, "insert_count": 1},
    }]
    report = engine.rehearse(actions)
    errors = [i for i in report.issues if i.severity == "error"]
    assert len(errors) == 1
    assert "table_index 99" in errors[0].message


def test_rehearsal_blocks_row_insert_with_zero_count():
    """insert_count <= 0 应被 rehearsal 拦截。"""
    parsed = _make_parsed_with_table(24, rows_count=5, cols_count=9)
    engine = FillActionRehearsal(parsed)

    actions = [{
        "target_type": "table_row_insert",
        "anchor_id": "t-24-insert",
        "field_name": "extend",
        "value": "",
        "status": "ready",
        "metadata": {"table_index": 24, "template_row_index": 1, "insert_count": 0},
    }]
    report = engine.rehearse(actions)
    errors = [i for i in report.issues if i.severity == "error"]
    assert len(errors) == 1
    assert "insert_count" in errors[0].message


def test_rehearsal_blocks_cell_without_row_insert_when_oob():
    """不发 row_insert 时，row_index 越界仍然走原有 target_oob 拦截。"""
    parsed = _make_parsed_with_table(24, rows_count=5, cols_count=9)
    engine = FillActionRehearsal(parsed)

    actions = [{
        "target_type": "table_cell",
        "anchor_id": "t-24-5-1",
        "field_name": "cat1_4_c1",
        "value": "2025-05",
        "status": "ready",
        "metadata": {"table_index": 24, "row_index": 5, "col_index": 1},
    }]
    report = engine.rehearse(actions)
    errors = [i for i in report.issues if i.severity == "error"]
    assert len(errors) == 1
    assert "row_index 5" in errors[0].message
```

- [ ] **Step 5.2: 运行测试，确认失败**

```
cd bid-skill && python3.11 -m pytest tests/test_performance_row_extend.py -k "rehearsal" -v
```

预期：FAIL（rehearsal 不识别新 target_type，第一条测试报"row_index 5 >= 5"错；后 4 条测试 rehearsal 完全忽略 row_insert 不报错）

- [ ] **Step 5.3: 修改 rehearsal.py 的 `rehearse` 路由**

`bid-skill/app/quality/rehearsal.py` line 132-149 的 for 循环：

原：
```python
        for idx, action in enumerate(actions):
            status = action.get("status", "")
            if status in ("missing", "blocked", "overflow", "unresolved"):
                continue
            rehearsed += 1
            target_type = action.get("target_type", "paragraph")

            if target_type == "table_cell":
                issues.extend(self._check_table(action, idx))
            elif target_type == "image_insertion":
                issues.extend(self._check_image(action, idx))
                issues.extend(self._check_context_mismatch(action, idx))
                pidx = action.get("metadata", {}).get("paragraph_index")
                if pidx is not None:
                    image_anchor_counts[pidx] = image_anchor_counts.get(pidx, 0) + 1
            else:
                issues.extend(self._check_paragraph(action, idx))
                issues.extend(self._check_context_mismatch(action, idx))
```

改为（在循环前先扫描 row_insert 建虚拟扩容表，再在主循环里路由新 target_type）：

```python
        # 先扫一遍，建立"扩容后总行数"的虚拟表，供 _check_table 用
        row_extensions: dict[int, int] = {}
        for action in actions:
            if action.get("status", "") in ("missing", "blocked", "overflow", "unresolved"):
                continue
            if action.get("target_type") == "table_row_insert":
                meta = action.get("metadata", {})
                tidx = meta.get("table_index")
                count = meta.get("insert_count", 0)
                if tidx is not None and isinstance(count, int) and count > 0:
                    row_extensions[tidx] = row_extensions.get(tidx, 0) + count
        self._row_extensions = row_extensions   # _check_table 读取

        for idx, action in enumerate(actions):
            status = action.get("status", "")
            if status in ("missing", "blocked", "overflow", "unresolved"):
                continue
            rehearsed += 1
            target_type = action.get("target_type", "paragraph")

            if target_type == "table_cell":
                issues.extend(self._check_table(action, idx))
            elif target_type == "table_row_insert":
                issues.extend(self._check_row_insert(action, idx))
            elif target_type == "image_insertion":
                issues.extend(self._check_image(action, idx))
                issues.extend(self._check_context_mismatch(action, idx))
                pidx = action.get("metadata", {}).get("paragraph_index")
                if pidx is not None:
                    image_anchor_counts[pidx] = image_anchor_counts.get(pidx, 0) + 1
            else:
                issues.extend(self._check_paragraph(action, idx))
                issues.extend(self._check_context_mismatch(action, idx))
```

- [ ] **Step 5.4: 修改 `_check_table` 把扩容算进 effective_max_rows**

`bid-skill/app/quality/rehearsal.py` `_check_table` 方法里（约 line 233-241）：

原：
```python
        if tidx in self._table_map:
            max_rows, max_cols = self._table_map[tidx]
            if ridx is not None and ridx >= max_rows:
                issues.append(RehearsalIssue(
                    action_index=idx, anchor_id=action.get("anchor_id", ""),
                    field_name=action.get("field_name", ""),
                    issue_type="target_oob", severity="error",
                    message=f"row_index {ridx} >= 表格行数 {max_rows} (table {tidx})",
                ))
```

改为：
```python
        if tidx in self._table_map:
            max_rows, max_cols = self._table_map[tidx]
            extended = getattr(self, "_row_extensions", {}).get(tidx, 0)
            effective_max_rows = max_rows + extended
            if ridx is not None and ridx >= effective_max_rows:
                issues.append(RehearsalIssue(
                    action_index=idx, anchor_id=action.get("anchor_id", ""),
                    field_name=action.get("field_name", ""),
                    issue_type="target_oob", severity="error",
                    message=f"row_index {ridx} >= 表格行数 {effective_max_rows} (table {tidx}, 含 {extended} 扩容行)",
                ))
```

- [ ] **Step 5.5: 添加 `_check_row_insert` 方法**

在 `bid-skill/app/quality/rehearsal.py` 的 `_check_image` 方法之前（约 line 252）插入：

```python
    def _check_row_insert(self, action: dict, idx: int) -> list[RehearsalIssue]:
        issues: list[RehearsalIssue] = []
        meta = action.get("metadata", {})
        tidx = meta.get("table_index")
        tmpl_ri = meta.get("template_row_index")
        count = meta.get("insert_count", 0)

        if tidx is None:
            issues.append(RehearsalIssue(
                action_index=idx, anchor_id=action.get("anchor_id", ""),
                field_name=action.get("field_name", ""),
                issue_type="target_missing", severity="error",
                message="row_insert metadata 缺少 table_index",
            ))
            return issues

        if self._table_map and tidx not in self._table_map:
            issues.append(RehearsalIssue(
                action_index=idx, anchor_id=action.get("anchor_id", ""),
                field_name=action.get("field_name", ""),
                issue_type="target_missing", severity="error",
                message=f"row_insert 指向不存在的 table_index {tidx}",
            ))
            return issues

        if not isinstance(count, int) or count <= 0:
            issues.append(RehearsalIssue(
                action_index=idx, anchor_id=action.get("anchor_id", ""),
                field_name=action.get("field_name", ""),
                issue_type="target_oob", severity="error",
                message=f"row_insert insert_count 必须为正整数，实际 {count!r}",
            ))

        if tidx in self._table_map and tmpl_ri is not None:
            max_rows, _ = self._table_map[tidx]
            if tmpl_ri < 0 or tmpl_ri >= max_rows:
                issues.append(RehearsalIssue(
                    action_index=idx, anchor_id=action.get("anchor_id", ""),
                    field_name=action.get("field_name", ""),
                    issue_type="target_oob", severity="error",
                    message=f"row_insert template_row_index {tmpl_ri} 越界（表 {tidx} 共 {max_rows} 行）",
                ))

        return issues
```

- [ ] **Step 5.6: 运行测试，确认通过**

```
cd bid-skill && python3.11 -m pytest tests/test_performance_row_extend.py -v
```

预期：全部 14 个测试 PASS

- [ ] **Step 5.7: 跑全套测试确认无回归**

```
cd bid-skill && python3.11 -m pytest tests/ -v
```

预期：所有测试 PASS

- [ ] **Step 5.8: 提交**

```bash
git add bid-skill/app/quality/rehearsal.py bid-skill/tests/test_performance_row_extend.py
git commit -m "feat(rehearsal): handle table_row_insert; effective_max_rows accounts for extensions"
```

---

## Task 6: 回归测试 — 历史 bug 守护

**Files:**
- Create: `bid-skill/tests/test_regression/test_performance_table_row_extend.py`

- [ ] **Step 6.1: 新建回归测试文件**

`bid-skill/tests/test_regression/test_performance_table_row_extend.py` 内容：

```python
"""回归守护：2026-05-25 中行项目 — 业绩表 5 行只容纳 4 条 case，第 5 条「中信」被静默截断。

修复：performance_cases_builder 检测扩容需求，发出 table_row_insert action。
"""
from app.generation.builders.performance_cases_builder import PerformanceCasesBuilder
from app.quality.rehearsal import FillActionRehearsal


def _make_block_with_table(table_index: int, header: list[str], data_rows: list[list[str]]) -> dict:
    table = {
        "table_index": table_index,
        "rows": [header] + data_rows,
    }
    return {
        "block_id": "blk-67",
        "title": "附件6-7 被邀请谈判人业绩案例",
        "metadata": {
            "paragraphs": [],
            "tables": [table],
        },
    }


def test_regression_中行项目_5条业绩入表_第5条不被截断():
    """正例：5 条 case 全部进 actions，含序号列。"""
    builder = PerformanceCasesBuilder()
    block = _make_block_with_table(
        24,
        ["序号", "时间", "项目", "客户"],
        [["1", "", "", ""], ["2", "", "", ""], ["3", "", "", ""], ["…", "", "", ""]],
    )
    context = {
        "performance_cases": {
            "cat1": [
                {"sign_time": "2025-09", "contract_title": "中行合同", "client": "中行"},
                {"sign_time": "2025-08", "contract_title": "渤海合同", "client": "渤海"},
                {"sign_time": "2025-07", "contract_title": "交行合同", "client": "交行"},
                {"sign_time": "2025-06", "contract_title": "民生合同", "client": "民生"},
                {"sign_time": "2025-05", "contract_title": "中信合同", "client": "中信"},
            ],
            "cat2": [],
            "case_table_config": {
                "cat1_table_index": 24,
                "column_mapping": {
                    "1": {"field": "sign_time"},
                    "2": {"field": "contract_name"},
                    "3": {"field": "client"},
                },
            },
            "field_mapping": {
                "contract_name": "contract_title",
            },
        },
        "basic_info": {},
    }

    result = builder.build(block=block, mapped_fields={"company_name": "我方公司"}, field_packs={}, context=context)
    table_actions = result.render_plan["table_actions"]

    # 第 5 case 的所有列 action 都应存在
    cat1_4 = [a for a in table_actions if a.get("field_name", "").startswith("cat1_4_")]
    assert len(cat1_4) >= 3, f"第 5 case 应有 ≥3 个 actions（含 seq），实际 {len(cat1_4)}"

    # 中信 client 应在 row_index=5（扩容行）
    client_action = next(a for a in table_actions if a.get("field_name") == "cat1_4_c3")
    assert client_action["value"] == "中信"
    assert client_action["metadata"]["row_index"] == 5

    # row_insert 应该恰好 1 条，count=1
    inserts = [a for a in table_actions if a.get("target_type") == "table_row_insert"]
    assert len(inserts) == 1
    assert inserts[0]["metadata"]["insert_count"] == 1


def test_regression_4条业绩刚好满_不扩容():
    """反例：4 条 case 刚好 ≤ 4 数据行，不应产 row_insert。"""
    builder = PerformanceCasesBuilder()
    block = _make_block_with_table(
        24,
        ["序号", "时间", "客户"],
        [["1", "", ""], ["2", "", ""], ["3", "", ""], ["…", "", ""]],
    )
    context = {
        "performance_cases": {
            "cat1": [
                {"sign_time": "2025-01", "client": "A"},
                {"sign_time": "2025-02", "client": "B"},
                {"sign_time": "2025-03", "client": "C"},
                {"sign_time": "2025-04", "client": "D"},
            ],
            "cat2": [],
            "case_table_config": {
                "cat1_table_index": 24,
                "column_mapping": {
                    "1": {"field": "sign_time"},
                    "2": {"field": "client"},
                },
            },
        },
        "basic_info": {},
    }

    result = builder.build(block=block, mapped_fields={"company_name": "X"}, field_packs={}, context=context)
    table_actions = result.render_plan["table_actions"]
    inserts = [a for a in table_actions if a.get("target_type") == "table_row_insert"]
    assert inserts == [], f"4 条 case 不应扩容，实际 {inserts}"


def test_regression_扩容action_rehearsal可拦截非法扩容():
    """rehearsal 应能拦截 template_row_index 越界。"""
    parsed = {
        "template_paragraphs": [],
        "template_tables": [{
            "table_index": 24,
            "rows": [["序号"]] + [["1"]] * 4,
        }],
    }
    engine = FillActionRehearsal(parsed)

    actions = [{
        "target_type": "table_row_insert",
        "anchor_id": "t-24-insert",
        "field_name": "extend",
        "value": "",
        "status": "ready",
        "metadata": {"table_index": 24, "template_row_index": 100, "insert_count": 1},
    }]
    report = engine.rehearse(actions)
    assert report.has_errors
    assert "template_row_index 100" in report.issues[0].message
```

- [ ] **Step 6.2: 运行回归测试，确认通过**

```
cd bid-skill && python3.11 -m pytest tests/test_regression/test_performance_table_row_extend.py -v
```

预期：3 个测试全 PASS

- [ ] **Step 6.3: 跑全套测试套**

```
cd bid-skill && python3.11 -m pytest tests/ -v
```

预期：所有测试 PASS

- [ ] **Step 6.4: 提交**

```bash
git add bid-skill/tests/test_regression/test_performance_table_row_extend.py
git commit -m "test(regression): guard 中行项目 5条业绩第5条入表场景"
```

---

## Task 7: 端到端验证 — 中行项目重生成 + 目视检查

**Files:**
- 修改/产出：`output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/fill_actions.json`、`generated_bid.docx`

- [ ] **Step 7.1: 复用现有 instruction 重生成 fill_actions**

PROJECT_DIR 已有 instruction.json、tender_parsed.json、template_structure.json、section_ranges.json。
找到生成 fill_actions 的脚本（参考 HANDOFF.md：`fill_requirements_by_section.py` 或类似入口）。

```
cd bid-skill && python3.11 scripts/fill_requirements_by_section.py \
  --parsed "../output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/tender_parsed.json" \
  --instruction "../output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/instruction.json" \
  --output "../output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/fill_actions.json" \
  --skip-parse
```

（若实际脚本参数不同，先 `python3.11 scripts/fill_requirements_by_section.py --help` 查准）

预期 stdout：含 "扩容 1 行" 或 actions 数 > 126

- [ ] **Step 7.2: 验 fill_actions.json 含 row_insert 和 cat1_4 actions**

```
cd "/root/biaoshu/zsw/bid-writer" && python3.11 -c "
import json
data = json.load(open('output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/fill_actions.json'))
acts = data['fill_actions']
inserts = [a for a in acts if a.get('target_type') == 'table_row_insert']
cat1_4 = [a for a in acts if a.get('field_name','').startswith('cat1_4_')]
print('row_insert actions:', len(inserts))
print('cat1_4 actions:', len(cat1_4))
for a in inserts:
    print(' insert:', a['metadata'])
for a in cat1_4:
    print(' cat1_4:', a['field_name'], '=', a['value'][:30])
"
```

预期：
- `row_insert actions: 1`，metadata 含 `table_index: 24, template_row_index: 3, insert_count: 1`
- `cat1_4 actions: >= 9`（8 列 + 1 序号），含 `cat1_4_c3` 值 = 中信银行...

- [ ] **Step 7.3: 跑预演验证无 error**

```
cd bid-skill && python3.11 scripts/run_rehearsal.py \
  --actions "../output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/fill_actions.json" \
  --parsed "../output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/tender_parsed.json"
```

预期：0 errors（若有 error，先修后再继续）

- [ ] **Step 7.4: 重新渲染 docx**

找到 render 入口（参考已有产物的生成方式）：

```
cd bid-skill && python3.11 scripts/docx_renderer.py \
  --actions "../output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/fill_actions.json" \
  --parsed "../output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/tender_parsed.json" \
  --template "../output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/template_structure.json" \
  --output "../output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/generated_bid.docx"
```

预期：exit 0；输出 docx 文件大小 ≥ 45 MB（原 docx_size_mb: 45.7）

- [ ] **Step 7.5: 目视检查 docx — 业绩表必须有 5 行数据**

按 CLAUDE.md §1（产出物必须验内容）：

```
cd "/root/biaoshu/zsw/bid-writer" && python3.11 -c "
from docx import Document
doc = Document('output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/generated_bid.docx')
# 找业绩表（含 '中信' 关键字）
for ti, table in enumerate(doc.tables):
    rows_text = [' | '.join(c.text.strip() for c in row.cells) for row in table.rows]
    full = '\\n'.join(rows_text)
    if '中信' in full:
        print(f'=== 表 #{ti} 共 {len(table.rows)} 行 ===')
        for ri, txt in enumerate(rows_text):
            print(f'[{ri}] {txt[:120]}')
        break
"
```

预期：找到业绩表，行数 = 6（1 表头 + 5 数据行），第 5 数据行 cell 0 = "5"，cell 6 = "中信银行股份有限公司"

- [ ] **Step 7.6: 提交端到端产出物（仅 docx + fill_actions）**

```bash
git add "output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/fill_actions.json" "output/20250424中国银行股份有限公司房屋在线评估项目 (落实评审意见)/generated_bid.docx"
git commit -m "data(中行项目): regenerate with row_extend; 业绩表第5条「中信」进表"
```

---

## Self-Review Checklist

**Spec coverage:**
- §1 row_insert schema → Task 2.3 `_table_row_insert_action`
- §1.5 Writer 转换 → Task 1
- §2 处理顺序 → Task 4.4
- §3 Builder 改造 → Tasks 2 + 3
- §4 rehearsal 改造 → Task 5
- §5 schema/contract — **未覆盖**（pipeline_schemas.py 的 target_type 枚举更新）

**补 Task 8: contracts/pipeline_schemas.py 枚举更新**

实际 grep 已确认 `bid-skill/app/contracts/pipeline_schemas.py` 没有 target_type 枚举（之前命令返回空），且 schemas/ 下也没有 fill_actions schema。因此设计文档 §5 实际无影响代码可改。若后续新增 fill_actions.schema.json，需补 `"table_row_insert"` 枚举值。当前跳过，不阻塞实现。

**Placeholder scan:** 无 TBD/TODO/"implement later"。

**Type consistency:**
- `target_type="table_row_insert"` 在所有 task 一致使用
- `_table_row_insert_action`、`_pick_template_data_row`、`_apply_table_row_insert`、`_check_row_insert` 命名贯穿
- metadata key 一致：`table_index`、`template_row_index`、`insert_count`
