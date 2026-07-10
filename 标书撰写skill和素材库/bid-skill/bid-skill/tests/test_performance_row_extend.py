from app.generation.builders.performance_cases_builder import PerformanceCasesBuilder
from app.generation.writers.paragraph_compose_writer import ParagraphComposeWriter


def test_writer_preserves_row_insert_target_type():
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


def test_pick_template_data_row_returns_last_numeric_row():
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
    builder = PerformanceCasesBuilder()
    rows = [
        ["序号", "时间", "项目"],
        ["…", "", ""],
        ["…", "", ""],
    ]
    assert builder._pick_template_data_row(rows, data_start=1) == 1


def test_table_row_insert_action_shape():
    builder = PerformanceCasesBuilder()
    table = {"table_index": 24, "rows": [["序号"], ["1"], ["2"]]}
    action = builder._table_row_insert_action(table, template_row_index=2, count=3)
    assert action["target_type"] == "table_row_insert"
    assert action["status"] == "ready"
    assert action["metadata"]["table_index"] == 24
    assert action["metadata"]["template_row_index"] == 2
    assert action["metadata"]["insert_count"] == 3
    assert action["anchor_id"] == "t-24-insert"


def _make_table(table_index: int, header: list, data_rows: list) -> dict:
    return {
        "table_index": table_index,
        "rows": [header] + data_rows,
        "metadata": {"tables": []},
    }


def test_fill_case_table_no_extend_when_rows_sufficient():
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


def test_fill_case_table_writes_seq_for_all_rows_to_avoid_skipped_numbers():
    """所有数据行（含原模板行）都要写序号，避免出现 '1, 2, 3, …, 5' 这种跳号。"""
    builder = PerformanceCasesBuilder()
    builder._field_mapping = {**PerformanceCasesBuilder._DEFAULT_FIELDS}
    table = _make_table(24, ["序号", "时间", "客户"], [["1", "", ""], ["2", "", ""], ["3", "", ""], ["…", "", ""]])
    cases = [
        {"sign_time": "2025-01", "client": "A"},
        {"sign_time": "2025-02", "client": "B"},
        {"sign_time": "2025-03", "client": "C"},
        {"sign_time": "2025-04", "client": "D"},
        {"sign_time": "2025-05", "client": "E"},
    ]
    actions = builder._fill_case_table(table, cases, "cat1", {1: {"field": "sign_time"}, 2: {"field": "client"}})

    # 5 个 case 都应有 seq action，值依次 "1"~"5"
    seq_actions = sorted(
        [a for a in actions if a.get("field_name", "").endswith("_seq")],
        key=lambda a: a["metadata"]["row_index"],
    )
    assert len(seq_actions) == 5, f"应有 5 条 seq actions，实际 {len(seq_actions)}"
    assert [a["value"] for a in seq_actions] == ["1", "2", "3", "4", "5"]
    assert [a["metadata"]["row_index"] for a in seq_actions] == [1, 2, 3, 4, 5]
    assert all(a["metadata"]["col_index"] == 0 for a in seq_actions)


def test_fill_case_table_emits_row_insert_when_cases_overflow():
    builder = PerformanceCasesBuilder()
    builder._field_mapping = {**PerformanceCasesBuilder._DEFAULT_FIELDS}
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
    assert inserts[0]["metadata"]["template_row_index"] == 3

    seq_actions = [a for a in actions if a.get("field_name") == "cat1_4_seq"]
    assert len(seq_actions) == 1
    assert seq_actions[0]["value"] == "5"
    assert seq_actions[0]["metadata"]["col_index"] == 0
    assert seq_actions[0]["metadata"]["row_index"] == 5

    c1_actions = [a for a in actions if a.get("field_name") == "cat1_4_c1"]
    assert len(c1_actions) == 1
    assert c1_actions[0]["metadata"]["row_index"] == 5
    assert c1_actions[0]["value"] == "2025-05"


def test_fill_case_table_emits_no_insert_when_no_data_rows():
    builder = PerformanceCasesBuilder()
    builder._field_mapping = {**PerformanceCasesBuilder._DEFAULT_FIELDS}
    table = _make_table(99, ["序号", "时间"], [])
    cases = [{"sign_time": "2025-01"}]
    actions = builder._fill_case_table(table, cases, "cat1", {1: {"field": "sign_time"}})
    inserts = [a for a in actions if a.get("target_type") == "table_row_insert"]
    assert inserts == []


from docx import Document
from app.generation.minimal_docx_editor import MinimalDocxEditor
from app.generation.content_filler import FillAction


def _build_docx_with_table(tmp_path):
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
    src = _build_docx_with_table(tmp_path)
    out = tmp_path / "out.docx"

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

    assert table.rows[0].cells[0].text == "序号"
    assert table.rows[1].cells[0].text == "1"
    assert table.rows[4].cells[0].text == "…"

    for new_ri in (5, 6):
        for ci in range(9):
            assert table.rows[new_ri].cells[ci].text == "", \
                f"新行 row={new_ri} col={ci} 应为空，实际 '{table.rows[new_ri].cells[ci].text}'"


def test_apply_table_row_insert_runs_before_table_cell(tmp_path):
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
        actions=[cell_action_new_row, insert_action],
    )

    rendered = Document(str(out))
    assert rendered.tables[0].rows[5].cells[1].text == "2025-05"


from app.quality.rehearsal import FillActionRehearsal


def _make_parsed_with_table(table_index: int, rows_count: int, cols_count: int) -> dict:
    return {
        "template_paragraphs": [{"paragraph_index": 0, "raw_text": "anchor"}],
        "template_tables": [{
            "table_index": table_index,
            "rows": [[""] * cols_count for _ in range(rows_count)],
        }],
    }


def test_rehearsal_passes_row_insert_then_overflow_cell():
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
            "metadata": {"table_index": 24, "row_index": 5, "col_index": 1},
        },
    ]
    report = engine.rehearse(actions)
    errors = [i for i in report.issues if i.severity == "error"]
    assert errors == [], f"应无错误，实际 {errors}"


def test_rehearsal_blocks_row_insert_with_invalid_template_row():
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
