---
name: bid-writer
description: 标书撰写 skill — 根据招标文件(.docx)自动生成完整投标文件。当用户提到标书、投标文件、投标方案、招标响应、编制标书、做标书、写标书、bid document、tender response、投标书制作，或提供了招标文件要求生成投标文件时，都应触发本 skill。即使用户只是说"帮我处理这个招标文件"或"根据这个招标要求写份投标书"也应触发。支持银行、政府、企业等各类招标项目。
---

# 标书撰写 Skill

根据招标文件 (.docx) 生成投标文件。Claude 负责理解需求、匹配素材、撰写内容；管道脚本负责 docx 渲染。

## 前置条件

启动前验证 `WORKSPACE/素材库/` 和 `WORKSPACE/素材库/图片素材库skill/` 存在，否则提示用户切换到 biaoshu 工程根目录。

## 路径约定

| 变量 | 推算方式 |
|------|---------|
| `SKILL_ROOT` | 本 SKILL.md 所在目录 |
| `WORKSPACE` | `SKILL_ROOT` 的父目录 |
| `素材库` | `WORKSPACE/素材库` |
| `素材库skill` | `素材库/图片素材库skill` |
| `PROJECT_DIR` | `output/<招标文件名（不含扩展名）>/` — 步骤 1 创建 |

**所有中间产物和最终产物必须写入 `PROJECT_DIR/`，禁止写入 `output/` 根目录。** 临时工作文件（如检索中间结果）写入 `PROJECT_DIR/tmp/`，管道完成后可清理。

## 参考文档（按需读取）

| 文件 | 何时读取 |
|------|---------|
| [`references/material_matching_rules.md`](references/material_matching_rules.md) | 步骤 4-5 素材匹配时 |
| [`references/builder_reference.md`](references/builder_reference.md) | 步骤 5 构造 override / builder 数据时 |
| [`references/material_library_requirements.md`](references/material_library_requirements.md) | 步骤 4-5 素材库调用时 |
| [`references/section_fill_rules.md`](references/section_fill_rules.md) | 步骤 5-7 填写内容时 |
| [`references/service_team_matching_rules.md`](references/service_team_matching_rules.md) | 步骤 5 构造 service_team 时 |
| [`references/pipeline_data_contracts.md`](references/pipeline_data_contracts.md) | **步骤 5 前必读**，步骤 7-9 对照 schema |

## 工作流程

步骤 1-7 产出判断文件 → 步骤 3 用户确认 → 步骤 6 素材报告 → 步骤 9 管道生成 → 步骤 10-12 检查审核。**步骤 1-9 必须按顺序执行，不得跳过。**

### 步骤 1：解析招标文件

确定 `PROJECT_DIR`：取招标文件名（不含扩展名）作为子文件夹名，如招标文件为 `XX项目招标文件.docx`，则 `PROJECT_DIR = output/XX项目招标文件/`。

```bash
mkdir -p PROJECT_DIR
python SKILL_ROOT/scripts/tender_parser.py <招标文件.docx> --output PROJECT_DIR/tender_parsed.json
```

### 步骤 2：提取需求规格书

> **严禁手写 JSON。** 无论 requirements_spec.json 体积多大，都必须且只能通过以下两个脚本生成。禁止用 Write 工具、Edit 工具、Python 硬编码脚本直接构造或修改 requirements_spec.json 的内容。违反此规则会导致字段遗漏、格式错误、验证失败。

分三步：骨架生成 → 脚本 API 填充 → 人工复核。

#### 2.1 生成骨架

```bash
python SKILL_ROOT/scripts/generate_requirements_skeleton.py \
  --tender-parsed PROJECT_DIR/tender_parsed.json \
  --output PROJECT_DIR/requirements_spec_skeleton.json
```

#### 2.2 逐章节填充（必须执行此脚本，不得替换为其他方式）

```bash
export DEEPSEEK_API_KEY=$(grep DEEPSEEK_API_KEY SKILL_ROOT/.env | cut -d= -f2)
python SKILL_ROOT/scripts/fill_requirements_by_section.py \
  --tender-parsed PROJECT_DIR/tender_parsed.json \
  --skeleton PROJECT_DIR/requirements_spec_skeleton.json \
  --output PROJECT_DIR/requirements_spec.json \
  --concurrency 3
```

脚本自动完成：阶段1 提取顶层字段 → 阶段2 每章节独立填充 → 阶段3 生成交叉引用和歧义 → 阶段4 合并验证。脚本 exit code 0 = 通过，exit code 1 = 有错误需修正。**不得跳过此脚本，不得用任何其他方式生成 requirements_spec.json。**

#### 2.3 人工复核（不可跳过）

重点检查：`scoring_matrix` 分值、`qualification_requirements` 完整性、`doc_type` 标注、`invalid_bid_conditions` 严重性、section 覆盖完整性。

校验：
```bash
python SKILL_ROOT/scripts/validate_requirements_spec.py \
  --requirements-spec PROJECT_DIR/requirements_spec.json \
  --tender-parsed PROJECT_DIR/tender_parsed.json
```

字段说明见 [`references/requirements_spec_rules.md`](references/requirements_spec_rules.md)。

**section_id 有效性规则：** 生成前必须读取 `PROJECT_DIR/section_ranges.json`。只对其中存在的 section_id 标注 `doc_type`；不在 section_ranges 中的章节通过 `content_overrides` 的 `anchor_paragraph_index` 处理；管道自动处理的 builder section 不标注 `doc_type`。详见 [`references/pipeline_data_contracts.md`](references/pipeline_data_contracts.md) I 节。

### 步骤 3：用户确认需求规格书

输出 `requirements_spec.json` 后，**必须**向用户展示摘要并等待确认，不得自动进入步骤 4。

**展示摘要须覆盖：** project_info、qualification_requirements（全部）、scoring_matrix（表格含分值/证明材料/约束）、invalid_bid_conditions（全部）、section 处理方式（按 builder/content_compose 分组）、ambiguities（全部）。不得省略任何条目。

**规则：**
- 用户明确确认后才进入步骤 4；指出修正则修改后重新展示
- 用户说"继续"等模糊指令时，**必须**明确询问是否确认需求规格书
- 禁止跳过步骤 4-8 直接运行管道

### 步骤 4：加载素材库能力图谱

**必须在步骤 3 用户确认后执行。禁止跳过直接运行步骤 9。5个文件必须全部读完，不得跳过任何一个，否则步骤5的检索策略会出错。**

按顺序读取：
1. `素材库skill/SKILL.md`
2. `WORKSPACE/素材库/素材库使用说明_给标书智能体.md`
3. `WORKSPACE/素材库/00_公司核心信息/00_总索引_给标书智能体.md`
4. `素材库skill/references/00_image_references_index.md`
5. `references/material_library_requirements.md`

读完后必须能回答：业绩合同用哪个脚本检索？人员证书用哪个脚本检索？营业执照如何排除分公司？如果回答不了，说明文件没读完，禁止进入步骤5。

service_team / performance_cases 图片路径必须来自素材库 skill 检索结果的 `resolved_path`，禁止手写相对路径。

### 步骤 5：智能素材匹配

**开始前必读 [`references/pipeline_data_contracts.md`](references/pipeline_data_contracts.md)（重点 K 节）。**

**步骤4的5个文件必须全部读完才能进入本步骤。禁止跳过步骤4直接构造 material_selection.json。**

核心原则：AI 做语义决策（选什么素材），脚本保证格式（怎么检索、输出类型）。

**已知陷阱（必须规避）：**
- 营业执照：`material_selection.json` 中必须指定 `sub_category: "总公司"`，否则 batch_search 会匹配到分公司执照
- 业绩合同图片：**必须用 `search_contract_registry.py --with-images`** 按合同精确检索，禁止用 `source_dir` 指向父目录（会把整个目录几百张图全部分配给每个案例）
- 人员证书：**必须用 `search_personnel_cert_registry.py`** 按人名+证书类型检索，禁止用关键词全库搜
- content_overrides 中的 section_id：必须先查 `PROJECT_DIR/section_ranges.json` 确认是正文章节，目录项的 section_id 不得配置 override（否则内容会插入到目录位置）

#### 5.1 产出 material_selection.json

`attachments` 中每个 key 的值必须是 dict：
- `{}` = 使用脚本默认检索策略
- `{"keywords": [...]}` = 补充过滤条件
- `{"persons": [...]}` = 按人名分组（team_cert_pages）
- `{"cases": [...]}` = 按合同名检索（performance_contract_pages）
- `{"skip": true, "reason": "..."}` = 跳过

#### 5.2 运行批量检索

```bash
python SKILL_ROOT/scripts/batch_search_for_bid.py \
  --selection PROJECT_DIR/material_selection.json \
  --manifest 素材库skill/manifest.json \
  --output PROJECT_DIR/materials.json
```

#### 5.3 产出 search_config.json + content_overrides.json

- `search_config.json`：`section_material_mapping` 必须是 **list[dict]**
- `content_overrides.json`：顶层直接是 **list[dict]**

格式详见契约文档 F、G 节。

#### 5.4 自检（强制）

```bash
python SKILL_ROOT/scripts/pre_pipeline_check.py --output-dir PROJECT_DIR/
```

脚本自动校验格式、键名、路径、section 覆盖完整性、parse_run_id 一致性。报错则修正后重跑，不得跳过。

**验证失败时的正确处理方式：**
- 若报告某 section 未配置：检查该 section 的 `doc_type`，确认对应 builder 数据是否已在 `materials.json` 中准备好（如 `p2p_response.rows`、`tech_deviation_table.rows` 等）
- **绝对禁止**：在 `content_overrides.json` 中添加 `{"section_id": "...", "mode": "skip"}` 来绕过验证。`skip` 会阻止 builder 执行，导致该章节完全没有内容
- `content_overrides.json` 中只能有 `mode: "content_compose"` 条目，且必须由 `compose_content_by_section.py` 脚本自动生成，禁止手动添加 skip 条目

**builder 专用数据：**

| 字段 | 数据准备要点 |
|------|-------------|
| `performance_cases` | 读评标办法确定类别/时间范围 → 选案例 → 通过素材库 skill 检索合同图片（取 `resolved_path`） |
| `service_team` | 读评标办法确定人员要求 → 选人员 → 检索证书和社保图片（取 `resolved_path`）。字段名与素材库完全一致，零转换直传。详见 [`references/service_team_matching_rules.md`](references/service_team_matching_rules.md) |
| `service_plan` | 读评分标准 → 按评分维度撰写方案 → 写入 `paragraphs` 或按 block_id 分组的 `sections` |
| `p2p_response` | 读招标文件第四章技术要求 → 逐条列出条款编号+要求描述+响应说明 → 写入 `materials.json` 的 `p2p_response.rows`（每行含 `clause_no`、`requirement`、`response` 三个字段）。**`rows` 为空则 builder 产出 0 个 action，该章节将无内容** |
| `tech_deviation_table` | 读招标文件技术要求条款 → 逐条标注是否偏离 → 写入 `materials.json` 的 `tech_deviation_table.rows` |
| `contract_deviation_table` | 读招标文件合同条款 → 逐条标注是否偏离 → 写入 `materials.json` 的 `contract_deviation_table.rows` |

格式详见 [`references/builder_reference.md`](references/builder_reference.md)。

**步骤 5.5：Builder 数据结构验证（强制，不可跳过）**

构造完 builder 专用数据后、写入 materials.json 前，逐个验证：

1. 读取目标 Builder 的 `build()` 方法前 30 行，确认数据读取路径
2. 对照 `references/builder_reference.md` 的 JSON 示例确认格式
3. 自检清单：
   - [ ] `table_index` 值来自 `template_tables[].table_index` 字段（不是数组下标）
   - [ ] `anchor_paragraph_index` 来自 `section_ranges.json` 的 `preferred_anchor_index`
   - [ ] `column_mapping` key 为列号字符串（"0","1"），value 为 `{"field": "xxx"}`
   - [ ] `case_table_config` 在 `performance_cases` 内部（不在顶层）
   - [ ] `content_overrides` 顶层为 list（不是 dict）
   - [ ] `proof_anchor_indexes` / `case_proof_anchors` 为 `list[int]`

管道运行时 `validate_context()` 会自动校验以上规则，校验失败会打印 `[CONTEXT VALIDATION FAILED]` 但不中止管道。

section 覆盖完整性由 `pre_pipeline_check.py` 自动验证，Claude 只需修复报出的问题。

### 步骤 6：输出素材匹配报告

逐条对账 `requirements_spec.json`，输出 `material_match_report.json`：

1. **资质要求对账**：遍历 `qualification_requirements`，检查证书等级/有效期/类型是否达标
2. **评分项对账**：遍历 `scoring_matrix`，检查素材数量/质量，预估得分（每项必须有 `reasoning`）
3. **缺失汇总**：未匹配或部分匹配的需求，标注严重性

输出规则：`qualification_match` 覆盖 100% 资质要求；`scoring_match` 覆盖 100% 评分项；`severity=high` 的项必须在对话中提醒用户。模板：`templates/material_match_report_template.json`

### 步骤 7：撰写文字内容

**所有文字内容必须基于招标文件要求撰写，禁止凭空发挥。** 输出格式遵守 [`references/pipeline_data_contracts.md`](references/pipeline_data_contracts.md) G 节和 E 节。

**禁止手写 content_overrides.json 或直接向 materials.json 写入文字内容。** 必须且只能通过 `compose_content_by_section.py` 脚本生成，脚本自动路由输出到正确字段。违反此规则会导致 section_id 错位、内容插入到目录位置、暗标章节混入公司名称等问题。

#### 7.1 逐章节撰写（deepseek-chat 独立调用）

```bash
python SKILL_ROOT/scripts/compose_content_by_section.py \
  --requirements-spec PROJECT_DIR/requirements_spec.json \
  --tender-parsed PROJECT_DIR/tender_parsed.json \
  [--material-lib-path <素材库根目录>] \
  --output-overrides PROJECT_DIR/content_overrides.json \
  --output-materials PROJECT_DIR/materials.json \
  --concurrency 3
```

脚本筛选 `type=="content_compose"` 章节，每章节独立 API 调用，输出路由：
- `doc_type=="service_plan"` → `materials.json` 的 `service_plan` 字段
- 其他 → `content_overrides.json`（`mode: "content_compose"`）

可选参数：`--model`、`--base-url`、`--concurrency`、`--material-lib-path`。环境变量：`DEEPSEEK_API_KEY`。

#### 7.2 偏离表和条款响应表数据准备（不可跳过）

`compose_content_by_section.py` 只处理 `type=="content_compose"` 的 section。以下 doc_type 的数据需要在本步骤单独准备，直接写入 `materials.json` 对应顶层字段：

| doc_type | 数据来源 | 构造方法 |
|----------|---------|---------|
| `tech_deviation_table` | 招标文件技术/服务需求章节 | 读条款列表 → 逐条填 `{"seq": "1", "response": "完全响应", "deviation": "无偏离", "note": "/"}` |
| `contract_deviation_table` | 招标文件合同条款章节 | 同上 |
| `p2p_response` | 招标文件逐条要求 | 读要求列表 → 逐条填 `{"seq": "1", "response": "...", "note": "/"}` |
| `requirement_response_table` | 招标文件需求条款 | 同上 |

**关键**：如果 `requirements_spec.json` 中存在这些 doc_type 的 section，就必须准备对应数据。缺失将导致偏离表空白，评标时可能判定"未实质性响应"导致废标。

数据格式详见 [`references/builder_reference.md`](references/builder_reference.md) 的「完整数据责任矩阵」。

#### 7.3 人工复核（不可跳过）

检查：每个 section 是否逐条回应评分维度、无占位符残留、服务方案引用招标原文具体要求、公司信息准确、`service_plan` 章节正确写入 materials.json。

### 步骤 8：准备基础数据

- `basic_info.json` — 从 tender_parsed.json 提取项目基本信息，格式见 [`references/pipeline_data_contracts.md`](references/pipeline_data_contracts.md) H 节

**必须包含以下字段**（否则封面/报价函/承诺函等 section 将显示"待人工确认"）：

| 字段 | 来源 | 使用方 |
|------|------|--------|
| `project_name` | 招标文件标题 | bid_cover, letter_of_bid |
| `bid_no` | 招标文件编号 | bid_cover, letter_of_bid |
| `purchaser` | 采购人名称 | bid_cover |
| `deadline` | 投标截止时间 | letter_of_bid |
| `budget` | 预算金额 | letter_of_bid |
| `sign_date` | 从 deadline 推算（deadline-1天） | 所有含日期的 builder |
| `bond_amount` | 保证金金额 | commitment_letter |
| `amount` | 投标总价（数字） | bid_summary_table |
| `amount_upper` | 投标总价（大写） | bid_summary_table |
| `contract_period` | 合同期限 | letter_of_bid |

- 企业信息（company_info）由管道内部 `MaterialLibraryProfileLoader` 确定性生成，不再需要手动构造

### 步骤 9：运行管道

**门禁：** 先运行 `pre_pipeline_check.py`，失败则禁止运行管道。

```bash
python SKILL_ROOT/scripts/pre_pipeline_check.py --output-dir PROJECT_DIR/

python SKILL_ROOT/scripts/run_bid_pipeline.py \
  --tender-path <招标文件.docx> \
  --requirements-spec PROJECT_DIR/requirements_spec.json \
  --search-config PROJECT_DIR/search_config.json \
  --materials PROJECT_DIR/materials.json \
  --content-overrides PROJECT_DIR/content_overrides.json \
  --basic-info PROJECT_DIR/basic_info.json \
  --manifest 素材库skill/manifest.json \
  --output-dir PROJECT_DIR/ \
  --skip-parse
```

- `--materials` 必填，管道不自行搜索素材
- `--skip-parse` 必填，复用步骤 1 的 tender_parsed.json 避免 parse_run_id 不匹配
- 管道内置 `bid_reviewer` 自动审核，critical_issues > 0 时自动中止，需检查 `PROJECT_DIR/review_checklist.json` 修正后重跑

### 步骤 10：自动检查 + 人工复核

**第一步：脚本自动检查**

```bash
python SKILL_ROOT/scripts/post_pipeline_check.py --output-dir PROJECT_DIR/
```

自动检查：fill_actions 状态/路径泄露、占位符残留、暗标含投标人名称、图片重复插入、认证名被替换为路径。报错则修正后重跑管道。

**第二步：人工复核**（脚本无法覆盖的语义检查）

打开 `fill_actions.json` 抽查：业绩表格字段是否错位、授权书身份证排列顺序、服务团队人员信息映射、图片是否在"注"之前、签字处是否留空。

**"管道跑通" ≠ "标书正确"。**

### 步骤 11：Claude 语义审核

输出 `semantic_review.json`，分三块执行：

**第一块：资质验证** — 对比 `qualification_requirements` 预期 vs `fill_actions` 实际填充，标注 `verified` / `missing` / `mismatch`

**第二块：评分预估** — 逐项 breakdown（区分 technical/commercial/price），给出 `total_range` 区间

**第三块：风险识别** — `risk_items`（severity=high 必须醒目提示用户）、`section_status`（completed/completed_llm/pending_human）、`human_action_required`（含 action/priority/section_id，按 priority 排序）

### 步骤 12：输出综合质检报告

合并 `review_checklist.json` + `semantic_review.json` + `material_match_report.json`，输出 `quality_report.json`。

合并规则：
- `human_action_required`：合并 material_match/semantic_review/auto_check 三个来源并去重
- `overall_grade`：A = 无 high 风险且 pending_human < 10%；B = high ≤ 1 且 < 20%；C = 其他
- `recommendation`：必须提到具体项目名称和具体建议

在对话中展示：评级、预估得分、高风险项、需人工处理项、建议。模板：`templates/quality_report_template.json`

---

## 约束

1. **不直接操作 docx** — 所有 docx 操作通过管道脚本完成
2. **事实不可编造** — 资质、业绩、人员、数字只从素材库取
3. **确定性操作不用 LLM** — 表格填写、图片插入走 Python 脚本
4. **素材库 skill 是独立系统** — 只做消费方，不改素材库代码
5. **招标文件原模板格式不可动** — 目录、编号、字体、表格结构保留
6. **宁可待确认也不能错** — 不确定的标注"需人工确认"
7. **parse_run_id 血缘绑定** — requirements_spec 和 search_config 必须声明 `parse_run_id`（从 tender_parsed.json 复制），管道校验一致性

---

## 素材库检索

```bash
python WORKSPACE/image-material-library/scripts/search_image_registry.py \
  --manifest <manifest.json> --query "关键词"
```

禁止直接硬编码路径查找文件。
