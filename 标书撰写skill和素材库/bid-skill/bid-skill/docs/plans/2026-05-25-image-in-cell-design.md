# 附件5-2 身份证粘贴框 cell 插图 — 设计

> 状态：设计待 review
> 范围：让 image_insertion action 支持目标 = table cell（当前只支持 table 后段落）
> 关联：CLAUDE.md §4（MinimalDocxEditor 静默跳过）、quality_report.json known_limitations[3]

## 背景

附件5-2「法定代表人（或单位负责人）授权书」模板含两个身份证粘贴框（`table_index=20`、`21`），形状：

```
| 正面 |
|     |   ← 待粘贴正面图
| 反面 |
|     |   ← 待粘贴反面图
```

`AuthorizationLetterBuilder._pair_insertions()` 当前把图片通过 `image_insertion` action + `paragraph_index` 锚点，插到「法定代表人身份证复印件（正反面）」段落**之后**。表 20/21 保留空白。

视觉效果：身份证图在表格下方堆叠，**没有进入"正面/反面"粘贴框**。

## 目标

- 法定代表人 2 张身份证（正/反）分别进表 20 的 cell(1,0) 和 cell(3,0)
- 授权代理人 2 张身份证（正/反）分别进表 21 的 cell(1,0) 和 cell(3,0)
- 渲染前可通过 D2 预演拦截（图不存在 / cell 越界）

## 非目标

- 不改造其它 image_insertion 场景（合同图、资质证书 等仍走段落锚点）
- 不处理多张图叠到同一 cell 的情形（每张图 1 cell）
- 不支持 cell 内追加图（cell 已有图就跳过 — 跟现有段落 append 模式对齐）

## 设计

### 1. image_insertion action 协议扩展

在 `metadata` 加可选字段 `cell_target`：

```json
{
  "anchor_id": "t-20-1-0::image",
  "field_name": "legal_representative_id_front",
  "value": "/path/to/legal_id_front.png",
  "metadata": {
    "cell_target": {
      "table_index": 20,
      "row_index": 1,
      "col_index": 0
    },
    "image_width_inches": 2.6
  }
}
```

`cell_target` 存在时走 cell 分支，此时 metadata 不需要 `paragraph_index`；不存在时走原段落锚点路径（不动现有行为）。Rehearsal 的目录/页眉冲突检查（`_check_context_mismatch` 依赖 paragraph_index）对 cell_target 模式天然跳过。

### 2. Writer 改造 — `_apply_image_insertion_by_ref`

在 `bid-skill/app/generation/minimal_docx_editor.py` 的方法开头加分支：

```python
cell_target = action.metadata.get("cell_target")
if cell_target:
    return self._apply_image_to_cell(document, action, cell_target, table_map)
```

新方法 `_apply_image_to_cell(document, action, cell_target, table_map)`：

- 静默跳过（按 CLAUDE.md §4 与其他 _apply_* 一致）的情形：
  - `table_index` 不在 `table_map`
  - `row_index/col_index` 越界
  - 图片文件不存在
- 命中 cell：
  - 取 cell 第一个 paragraph，清空文字，add_picture
  - 若 cell 已含图（drawing 节点）→ 跳过（不重复插）
- 不创建新段落（cell 已有的 paragraph 用就行）

注意：Writer 主循环需要把 table_map 传给 image 处理流程 —— 当前主循环已经构建 table_map（line 38-39 用于 table_cell action），把它一路传给 `_apply_image_insertion_by_ref` 即可。

### 3. Builder 改造 — `AuthorizationLetterBuilder`

在 `build()` 里扫 `block.metadata.tables`，识别"身份证粘贴框"形状：

```python
def _find_identity_pasteboards(self, tables: list[dict]) -> list[dict]:
    """返回形如 [正面/空/反面/空] 的表。"""
    matches = []
    for t in tables:
        rows = [[(c or "").strip() for c in row] for row in t.get("rows", [])]
        if len(rows) == 4 and len(rows[0]) >= 1:
            seq = [rows[0][0], rows[2][0]]
            if seq == ["正面", "反面"]:
                matches.append(t)
    return matches
```

匹配到 ≥1 个表时：
- 第 1 个表 → 法定代表人正/反两张（cells (1,0) (3,0)）
- 第 2 个表 → 授权代理人正/反两张（cells (1,0) (3,0)）

新方法 `_cell_image_insertion(table_index, row_index, col_index, image_path, field_name)`：

```python
{
    "anchor_id": f"t-{table_index}-{row_index}-{col_index}::image",
    "field_name": field_name,
    "value": image_path,
    "status": "ready",
    "metadata": {
        "cell_target": {"table_index": ..., "row_index": ..., "col_index": ...},
        "image_width_inches": 2.6,
    },
}
```

只要 `_find_identity_pasteboards` 命中粘贴框，**就不再调用 `_pair_insertions`** —— Builder 自动选 cell 路径。模板没粘贴框（旧模板）就回退到现有段落 anchor 行为。

### 4. rehearsal 校验扩展

`FillActionRehearsal._check_image` 加：

- 当 `metadata.cell_target` 存在时：
  - `cell_target.table_index` 必须在 `_table_map` 里 → 否则 target_missing
  - `cell_target.row_index/col_index` 必须在 max_rows/max_cols 内 → 否则 target_oob
- 图片路径仍要存在（既有规则）

## 测试

**单元测试** `tests/test_image_in_cell.py`：

- 自动识别：4 行 1 列、第 0/2 行内容是 "正面"/"反面" → 命中
- 自动识别反例：rows=2 或 标签不是"正面/反面" → 不命中
- Writer 端：cell_target 存在时图片进 cell.paragraphs[0]
- Writer 端：cell 已有 drawing 时跳过
- rehearsal：cell_target.table_index 越界报错

**回归测试** `tests/test_regression/test_identity_pasteboard_cell_image.py`：

- 法代/授权两个表，各 4 cell，给定 4 张图，渲染后 cell(1,0)、cell(3,0) 各有 1 张图

**端到端**：中国银行项目重生成 + 渲染，目视检查附件5-2 的两个粘贴框确实有身份证图。

## 风险

| 风险 | 缓解 |
|---|---|
| cell 已有的 paragraph 没有 run，add_picture 报错 | 先 add_run，再 add_picture（既有 `_replace_runs_preserving_first` 同样路径） |
| 多次渲染同 cell 重复插图 | `_paragraph_has_drawing` 检查，已有图就跳过 |
| 图片尺寸与 cell 物理宽度不匹配，溢出 | 默认 image_width_inches=2.6，与现有 `_pair_insertions` 一致；不在本次范围调整 |
| 自动识别误命中（其它 4 行 1 列含"正面/反面"的表） | 标签 == "正面" + "反面" + 表只在 authorization_letter 这个 block_type 块内扫描，命中风险低 |

## 验收

- [ ] 新单元测试 + 回归测试全过
- [ ] 中国银行项目 docx 附件5-2 的两个粘贴框确认含图（用 python-docx 扫 table.rows[1/3].cells[0]._element.xpath('.//w:drawing') 数量 = 1）
- [ ] 既有 image_insertion 测试（合同图、资质证书）不受影响
