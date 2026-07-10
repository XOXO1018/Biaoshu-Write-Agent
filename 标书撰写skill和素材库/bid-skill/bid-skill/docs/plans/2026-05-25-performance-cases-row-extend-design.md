# 业绩表行扩展（performance_cases row extend）— 设计

> 状态：设计待 review
> 范围：解决业绩表模板行数不足导致 case 静默截断的问题
> 关联：CLAUDE.md §4（Builder-Writer 分离、静默跳过）、quality_report.json 的 known_limitations[1]

## 背景

`PerformanceCasesBuilder._fill_case_table()` 当前实现：

```python
for i, case in enumerate(cases):
    row_index = data_start + i
    if row_index >= len(rows):
        break          # ← 静默截断
```

中国银行项目 instruction.json 含 5 条 cat1 case（中行/渤海/交行/民生/**中信**），
但模板表格 `table_index=24` 只有 5 行（1 表头 + 4 数据行：`1/2/3/…`），
第 5 条「中信」被截断，渲染产物里没有这条数据。

更上游：`MinimalDocxEditor._apply_table_action` 在 `row_index >= len(table.rows)` 时同样静默 return。

## 目标

1. case 数 > 模板行数时，自动复制末行扩容到刚好够容纳所有 case
2. 新增行的序号列由 Builder 写入数字序号（如 "5"、"6"），不沿用模板末行的 "…" 占位符
3. 扩容过程可被 D2 预演引擎拦截（违反"Builder 决策、Writer 执行、质检前置"原则的不做）

## 非目标

- 不改变行映射、列映射的其他语义
- 不处理 statement_table（说明函表格）的扩容 — 当前 5 条 case 还在它的物理行内
- 不处理"中信"图片入业绩证明区 — 它图已嵌入，只是没进表

## 设计

### 1. 新增 fill_action：table_row_insert

```json
{
  "anchor_id": "t-24-insert",
  "field_name": "performance_table_extend",
  "value": "",
  "target_type": "table_row_insert",
  "status": "ready",
  "metadata": {
    "table_index": 24,
    "template_row_index": 3,   // 复制源（取最后一个"已有内容的数据行"，避免复制 "…" 行）
    "insert_count": 1,         // 要新增的行数
    "routes": ["t-24-insert"]
  }
}
```

`template_row_index` 选择规则（Builder 内部）：

- 优先选模板表里**最后一行序号是纯数字**的行（如 row 3，序号 "3"）— 是 `_pick_template_data_row` 的返回值
- 退而求其次选 `data_start`（数据起始行，即第一条 case 应落入的行号）
- 若整个表只有表头一行，Builder 不产 row_insert action，由 rehearsal 用现有 `target_oob` 规则拦截

### 1.5 render_plan 装配 & Writer 转换

Builder 把 row_insert dict 塞进**现有的** `table_actions` 列表（不新增 render_plan key）。

`ParagraphComposeWriter` 当前硬编码 `target_type="table_cell"`，需改成从 item 读：

```python
target_type=item.get("target_type", "table_cell"),   # 默认仍 table_cell，向后兼容
```

老 dict 都带 `target_type: "table_cell"`，不受影响。新 row_insert dict 带 `target_type: "table_row_insert"`，被正确路由。

### 2. Writer 处理顺序

在 `MinimalDocxEditor.render_from_source` 中调整 actions 应用顺序：

```
1. table_row_insert  ← 新增：先扩容，让后续 table_cell 找到目标 row
2. table_cell (原有)
3. paragraph_action (原有)
4. image_insertion (原有)
5. fill_empty_region (原有)
6. docx_merge (原有)
```

实现：`_apply_table_row_insert(document, action, table_map)`
- 通过 `table_map[table_index]` 拿到 `Document.tables` 里的真表
- 用 python-docx 的 `add_row()` 或直接 `deepcopy(table.rows[template_row_index]._tr)` 然后 `table._tbl.append(...)`，
  优先后者（保留单元格格式、字体、对齐）
- 复制后 **清空新行所有 cell 文本**（避免把模板里的旧内容也复制过去）
- Builder 已在生成 actions 时按"扩容后行号"安排 `table_cell.row_index`，Writer 不需要回传新行号

### 3. Builder 改动：performance_cases_builder.py

`_fill_case_table` 改造：

```python
def _fill_case_table(self, table, cases, category, col_mapping):
    actions = []
    rows = table.get("rows", [])
    data_start = 1
    for ri in range(1, len(rows)):
        if rows[ri] and str(rows[ri][0]).strip() and str(rows[ri][0])[0].isdigit():
            data_start = ri
            break

    # 计算需要扩容
    available_rows = len(rows) - data_start
    needed_rows = len(cases)
    extra_rows = max(0, needed_rows - available_rows)

    if extra_rows > 0:
        template_row_index = self._pick_template_data_row(rows, data_start)
        actions.append(self._table_row_insert_action(
            table, template_row_index=template_row_index, count=extra_rows,
        ))

    effective_mapping = col_mapping or self._default_case_col_mapping()

    for i, case in enumerate(cases):
        row_index = data_start + i
        # 不再有 break；扩容已发出
        for col_index, field_info in effective_mapping.items():
            ...  # 原逻辑

        # 新增：扩容产生的行需要写序号列（col 0）
        if i >= available_rows:
            actions.append(self._table_cell_action(
                table, row_index, 0, f"{category}_{i}_seq", str(i + 1),
            ))

    return actions
```

`_pick_template_data_row`：从 `data_start` 起，倒序找第一个序号是纯数字的行；找不到就返回 `data_start`。

`_table_row_insert_action`：新构造方法，产出 §1 schema 的 action。

### 4. rehearsal 改动

`FillActionRehearsal` 需新增检查项：

- **row_insert_template_oob**：`template_row_index >= len(rows)` 或 < 0
- **row_insert_zero_count**：`insert_count <= 0`
- **row_insert_table_missing**：`table_index` 不在已知 tables 里

扩容后的 `table_cell` action 的 `row_index` 校验需要调整：rehearsal 应该按"扩容后的虚拟表大小"算 oob，
即对同一 `table_index`，把所有 row_insert 的 `insert_count` 之和加进 `effective_row_count`。

### 5. schema/contract 改动

- `app/contracts/pipeline_schemas.py` 中 fill_actions 的 `target_type` 枚举新增 `"table_row_insert"`
- 若有 jsonschema 验证文件，相应扩展

## 测试

### 单元测试（pytest）

- `tests/test_builder_assertions.py` 或新建 `tests/test_performance_row_extend.py`
  - case_count == rows-1（不扩容） → 不产 row_insert action
  - case_count > rows-1 → 产 1 条 row_insert（count = 差额）
  - 模板只有表头（无数据行） → 报错或回退
  - `template_row_index` 正确指向最后一个数字序号行

### 回归测试

`tests/test_regression/test_performance_table_row_extend.py`：
- 反例：5 条 case + 5 行表（4 数据行），不扩容时第 5 条丢失（用 BuilderAssertionRunner 检测 row_index >= rows）
- 正例：同样输入，扩容后第 5 条 case 出现在 fill_actions 里

### 端到端验证

修改完成后，在中国银行项目上重跑 `generate_fill_actions` + 渲染：

```bash
cd bid-skill
python3.11 scripts/build_instruction.py ...   # 复用现有 instruction
python3.11 scripts/render_docx.py ...
```

打开 `generated_bid.docx` 找到附件6-7 业绩案例表，**目视确认表格有 5 行数据**，
第 5 行是"中信银行股份有限公司"，序号是"5"。

## 风险与缓解

| 风险 | 缓解 |
|---|---|
| python-docx 复制行后单元格的 paragraph 引用与原行共享 | 用 `deepcopy(_tr)` 而非 `add_row`，确保 XML 树独立 |
| 复制行的合并单元格信息（gridSpan / vMerge）丢失 | 复制前先看模板末行有无 vMerge；本项目业绩表是规则矩形，无此风险，但加 TODO 标记 |
| 扩容次数过多导致表格越过 sectPr 边界 | 业绩 case 极少超过 10，不做上限保护；如以后出现可加 `MAX_EXTEND=20` |
| 序号列被模板锁定为"自动编号"样式（Word 自动续号） | 模板检查后是手填字符串"1/2/3/…"，无自动编号；如以后换模板需检测 |

## 验收标准

- [ ] `pytest tests/` 全绿
- [ ] 新回归测试 `test_performance_table_row_extend.py` 通过
- [ ] 中国银行项目 docx 里业绩表第 5 行 = 中信，序号 = "5"
- [ ] 旧项目（已通过的两个）重跑 fill_actions，diff 显示无 unexpected action
