"""回归守护：2026-05-25 中行项目附件5-2 身份证粘贴框无法插图。

修复：authorization_letter_builder 自动识别粘贴框形状，发 cell-targeted image_insertion；
minimal_docx_editor 通过 metadata.cell_target 把图片塞进 cell。
"""
from docx import Document
from PIL import Image

from app.generation.builders.authorization_letter_builder import AuthorizationLetterBuilder
from app.generation.content_filler import FillAction
from app.generation.minimal_docx_editor import MinimalDocxEditor


def _make_image_file(tmp_path, name):
    p = tmp_path / name
    Image.new("RGB", (10, 10), color=(0, 128, 0)).save(str(p))
    return str(p)


def test_regression_附件52_身份证粘贴框_4图入框(tmp_path):
    src_doc = Document()
    src_doc.add_paragraph("dummy header")
    for _ in range(2):
        t = src_doc.add_table(rows=4, cols=1)
        t.rows[0].cells[0].text = "正面"
        t.rows[2].cells[0].text = "反面"
    src = tmp_path / "src.docx"
    src_doc.save(str(src))

    legal_front = _make_image_file(tmp_path, "legal_front.png")
    legal_back = _make_image_file(tmp_path, "legal_back.png")
    auth_front = _make_image_file(tmp_path, "auth_front.png")
    auth_back = _make_image_file(tmp_path, "auth_back.png")

    actions = [
        FillAction(anchor_id="t-1-1-0::a", field_name="legal_front", value=legal_front,
                   target_type="image_insertion", status="ready",
                   metadata={"cell_target": {"table_index": 1, "row_index": 1, "col_index": 0}}),
        FillAction(anchor_id="t-1-3-0::b", field_name="legal_back", value=legal_back,
                   target_type="image_insertion", status="ready",
                   metadata={"cell_target": {"table_index": 1, "row_index": 3, "col_index": 0}}),
        FillAction(anchor_id="t-2-1-0::c", field_name="auth_front", value=auth_front,
                   target_type="image_insertion", status="ready",
                   metadata={"cell_target": {"table_index": 2, "row_index": 1, "col_index": 0}}),
        FillAction(anchor_id="t-2-3-0::d", field_name="auth_back", value=auth_back,
                   target_type="image_insertion", status="ready",
                   metadata={"cell_target": {"table_index": 2, "row_index": 3, "col_index": 0}}),
    ]

    ordered_nodes = [
        {"order_index": 0, "node_type": "paragraph", "paragraph_index": 0},
        {"order_index": 1, "node_type": "table", "table_index": 1},
        {"order_index": 2, "node_type": "table", "table_index": 2},
    ]

    out = tmp_path / "out.docx"
    MinimalDocxEditor().render_from_source(
        source_doc_path=str(src), output_path=str(out),
        ordered_template_nodes=ordered_nodes, actions=actions,
    )

    rendered = Document(str(out))
    assert len(rendered.tables) == 2
    for ti in (0, 1):
        for ri in (1, 3):
            drawings = rendered.tables[ti].rows[ri].cells[0]._element.xpath('.//w:drawing')
            assert len(drawings) == 1, f"表 {ti} row {ri} 应有 1 张图，实际 {len(drawings)}"


def test_regression_builder_detects_pasteboards_in_block():
    builder = AuthorizationLetterBuilder()
    tables = [
        {"table_index": 20, "rows": [["正面"], [""], ["反面"], [""]]},
        {"table_index": 21, "rows": [["正面"], [""], ["反面"], [""]]},
    ]
    assert len(builder._find_identity_pasteboards(tables)) == 2
