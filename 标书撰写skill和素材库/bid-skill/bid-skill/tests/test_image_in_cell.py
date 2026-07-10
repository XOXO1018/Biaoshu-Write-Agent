from docx import Document
from PIL import Image

from app.generation.content_filler import FillAction
from app.generation.minimal_docx_editor import MinimalDocxEditor


def _make_image_file(tmp_path, name="id.png"):
    img_path = tmp_path / name
    Image.new("RGB", (10, 10), color=(255, 0, 0)).save(str(img_path))
    return img_path


def _build_docx_with_pasteboard(tmp_path):
    doc = Document()
    doc.add_paragraph("dummy header")
    table = doc.add_table(rows=4, cols=1)
    table.rows[0].cells[0].text = "正面"
    table.rows[2].cells[0].text = "反面"
    src = tmp_path / "src.docx"
    doc.save(str(src))
    return src


def test_image_insertion_with_cell_target_inserts_into_cell(tmp_path):
    src = _build_docx_with_pasteboard(tmp_path)
    out = tmp_path / "out.docx"
    img = _make_image_file(tmp_path)

    ordered_nodes = [
        {"order_index": 0, "node_type": "paragraph", "paragraph_index": 0},
        {"order_index": 1, "node_type": "table", "table_index": 20},
    ]

    action = FillAction(
        anchor_id="t-20-1-0::image",
        field_name="legal_representative_id_front",
        value=str(img),
        target_type="image_insertion",
        status="ready",
        metadata={
            "cell_target": {"table_index": 20, "row_index": 1, "col_index": 0},
            "image_width_inches": 2.0,
        },
    )

    editor = MinimalDocxEditor()
    editor.render_from_source(
        source_doc_path=str(src), output_path=str(out),
        ordered_template_nodes=ordered_nodes, actions=[action],
    )

    rendered = Document(str(out))
    table = rendered.tables[0]
    cell = table.rows[1].cells[0]
    drawings = cell._element.xpath('.//w:drawing')
    assert len(drawings) == 1, f"cell(1,0) 应有 1 个 drawing，实际 {len(drawings)}"


def test_image_insertion_skips_when_cell_has_drawing(tmp_path):
    src = _build_docx_with_pasteboard(tmp_path)
    out = tmp_path / "out.docx"
    img1 = _make_image_file(tmp_path, "a.png")
    img2 = _make_image_file(tmp_path, "b.png")

    ordered_nodes = [
        {"order_index": 0, "node_type": "paragraph", "paragraph_index": 0},
        {"order_index": 1, "node_type": "table", "table_index": 20},
    ]
    a1 = FillAction(
        anchor_id="t-20-1-0::a", field_name="x", value=str(img1),
        target_type="image_insertion", status="ready",
        metadata={"cell_target": {"table_index": 20, "row_index": 1, "col_index": 0}},
    )
    a2 = FillAction(
        anchor_id="t-20-1-0::b", field_name="x", value=str(img2),
        target_type="image_insertion", status="ready",
        metadata={"cell_target": {"table_index": 20, "row_index": 1, "col_index": 0}},
    )

    MinimalDocxEditor().render_from_source(
        source_doc_path=str(src), output_path=str(out),
        ordered_template_nodes=ordered_nodes, actions=[a1, a2],
    )
    rendered = Document(str(out))
    drawings = rendered.tables[0].rows[1].cells[0]._element.xpath('.//w:drawing')
    assert len(drawings) == 1, f"应只剩 1 张图，实际 {len(drawings)}"


def test_image_insertion_oob_cell_silently_skipped(tmp_path):
    src = _build_docx_with_pasteboard(tmp_path)
    out = tmp_path / "out.docx"
    img = _make_image_file(tmp_path)

    ordered_nodes = [
        {"order_index": 0, "node_type": "paragraph", "paragraph_index": 0},
        {"order_index": 1, "node_type": "table", "table_index": 20},
    ]
    action = FillAction(
        anchor_id="t-20-99-0::oob", field_name="x", value=str(img),
        target_type="image_insertion", status="ready",
        metadata={"cell_target": {"table_index": 20, "row_index": 99, "col_index": 0}},
    )

    MinimalDocxEditor().render_from_source(
        source_doc_path=str(src), output_path=str(out),
        ordered_template_nodes=ordered_nodes, actions=[action],
    )
    rendered = Document(str(out))
    drawings = rendered.tables[0]._element.xpath('.//w:drawing')
    assert len(drawings) == 0


from app.quality.rehearsal import FillActionRehearsal


def test_rehearsal_blocks_image_cell_target_oob():
    parsed = {
        "template_paragraphs": [{"paragraph_index": 0, "raw_text": "anchor"}],
        "template_tables": [{"table_index": 20, "rows": [[""], [""], [""], [""]]}],
    }
    engine = FillActionRehearsal(parsed)

    actions = [{
        "target_type": "image_insertion",
        "anchor_id": "t-20-99-0::oob",
        "field_name": "x",
        "value": __file__,
        "status": "ready",
        "metadata": {"cell_target": {"table_index": 20, "row_index": 99, "col_index": 0}},
    }]
    report = engine.rehearse(actions)
    errors = [i for i in report.issues if i.severity == "error"]
    assert len(errors) == 1
    assert "row_index 99" in errors[0].message or "cell_target" in errors[0].message


def test_rehearsal_passes_image_cell_target_in_bounds():
    parsed = {
        "template_paragraphs": [{"paragraph_index": 0, "raw_text": "anchor"}],
        "template_tables": [{"table_index": 20, "rows": [[""], [""], [""], [""]]}],
    }
    engine = FillActionRehearsal(parsed)

    actions = [{
        "target_type": "image_insertion",
        "anchor_id": "t-20-1-0::ok",
        "field_name": "x",
        "value": __file__,
        "status": "ready",
        "metadata": {"cell_target": {"table_index": 20, "row_index": 1, "col_index": 0}},
    }]
    report = engine.rehearse(actions)
    errors = [i for i in report.issues if i.severity == "error"]
    assert errors == []


from app.generation.builders.authorization_letter_builder import AuthorizationLetterBuilder


def test_builder_finds_identity_pasteboard_tables():
    builder = AuthorizationLetterBuilder()
    tables = [
        {"table_index": 20, "rows": [["正面"], [""], ["反面"], [""]]},
        {"table_index": 21, "rows": [["正面"], [""], ["反面"], [""]]},
        {"table_index": 5, "rows": [["其他"], ["数据"]]},
    ]
    matches = builder._find_identity_pasteboards(tables)
    assert [t["table_index"] for t in matches] == [20, 21]


def test_builder_skips_non_pasteboard_shapes():
    builder = AuthorizationLetterBuilder()
    bad_tables = [
        {"table_index": 1, "rows": [["正面"], [""], ["反面"]]},
        {"table_index": 2, "rows": [["正"], [""], ["反"], [""]]},
        {"table_index": 3, "rows": []},
    ]
    assert builder._find_identity_pasteboards(bad_tables) == []


def test_builder_cell_image_insertion_shape():
    builder = AuthorizationLetterBuilder()
    action = builder._cell_image_insertion(
        table_index=20, row_index=1, col_index=0,
        image_path="/tmp/x.png", field_name="legal_representative_id_front",
    )
    assert action["metadata"]["cell_target"] == {"table_index": 20, "row_index": 1, "col_index": 0}
    assert action["value"] == "/tmp/x.png"
    assert action["field_name"] == "legal_representative_id_front"
    assert action["status"] == "ready"
    assert "paragraph_index" not in action["metadata"]
