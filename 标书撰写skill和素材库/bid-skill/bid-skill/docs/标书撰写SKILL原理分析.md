# 标书撰写 SKILL 原理分析

## 总体架构

系统采用 **"Claude 智能判断 + Python 管道确定性执行"** 的分工模式：

| 角色 | 职责 | 典型操作 |
|------|------|----------|
| **Claude（LLM）** | 理解、判断、撰写、审核 | 解读招标需求、匹配素材、撰写方案、语义审核 |
| **Python 管道** | 确定性执行 | docx 解析/渲染、表格填写、图片插入、格式校验 |

### 核心设计原则

1. **Claude 不直接操作 docx** — 所有 docx 读写由 Python 脚本完成
2. **事实不可编造** — 资质、业绩、人员、数字只从素材库获取
3. **血缘追溯** — `parse_run_id` 贯穿全流程，确保所有文件基于同一次解析
4. **纯渲染 Builder** — service_team / performance_cases 等 builder 不自行读取素材库，由 Claude 准备好结构化数据传入
5. **多重门禁** — schema 验证 → 素材校验 → instruction 完整性校验 → 图片路径校验，任一失败则中止

### 流程全景图

```
招标文件.docx
    │
    ▼
┌──────────────────────────────┐
│ 步骤 1: tender_parser.py     │ ──▶ tender_parsed.json
└──────────────────────────────┘
    │
    ▼
┌──────────────────────────────┐
│ 步骤 2: Claude 提取需求       │ ──▶ requirements_spec.json
└──────────────────────────────┘
    │
    ▼
┌──────────────────────────────┐
│ 步骤 3: 用户确认需求规格书     │ ──▶ (确认/修正)
└──────────────────────────────┘
    │
    ▼
┌──────────────────────────────┐
│ 步骤 4: Claude 加载素材库图谱  │ ──▶ (内部认知，无独立产出)
└──────────────────────────────┘
    │
    ▼
┌──────────────────────────────┐
│ 步骤 5: Claude 智能素材匹配    │ ──▶ search_config.json + materials.json
└──────────────────────────────┘
    │
    ▼
┌──────────────────────────────┐
│ 步骤 6: Claude 素材匹配报告    │ ──▶ material_match_report.json
└──────────────────────────────┘
    │
    ▼
┌──────────────────────────────┐
│ 步骤 7: Claude 撰写文字内容    │ ──▶ content_overrides.json + materials.json(更新)
└──────────────────────────────┘
    │
    ▼
┌──────────────────────────────┐
│ 步骤 8: Claude 准备基础数据    │ ──▶ basic_info.json
└──────────────────────────────┘
    │
    ▼
┌──────────────────────────────┐
│ 步骤 9: run_bid_pipeline.py   │ ──▶ ★ generated_bid.docx ★
│   (管道内部 8 个子步骤)        │     + instruction.json
│                               │     + fill_actions.json
│                               │     + review_checklist.json
└──────────────────────────────┘
    │
    ▼
┌──────────────────────────────┐
│ 步骤 10: Claude 自动检查       │ ──▶ (逐 section 验内容)
└──────────────────────────────┘
    │
    ▼
┌──────────────────────────────┐
│ 步骤 11: Claude 语义审核       │ ──▶ semantic_review.json
└──────────────────────────────┘
    │
    ▼
┌──────────────────────────────┐
│ 步骤 12: Claude 综合质检       │ ──▶ quality_report.json
└──────────────────────────────┘
```

---

## 详细步骤

### 步骤 1：解析招标文件

| 项目 | 说明 |
|------|------|
| **执行者** | Python 脚本 `tender_parser.py` |
| **输入** | 招标文件 `.docx` |
| **核心逻辑** | `DocumentParseAgent` 解析文档结构 → `TemplateAgent` 提取模板信息（段落、表格、锚点） |

**命令**：

```bash
python bid-skill/scripts/tender_parser.py <招标文件.docx> --output output/tender_parsed.json
```

**产出文件**：

| 文件 | 路径 | 说明 |
|------|------|------|
| 招标解析结果 | `output/tender_parsed.json` | 核心产出，含 chapters、template_blocks、template_paragraphs、template_tables、parse_run_id |
| 模板结构 | `output/template_structure.json` | sidecar 文件，含模板大纲、锚点候选等 |
| Section 范围 | `output/section_ranges.json` | 每个 section 的段落范围（start/end paragraph_index） |

**`tender_parsed.json` 关键字段**：

```json
{
  "parse_run_id": "abc123",           // 血缘 ID，贯穿全流程
  "chapters": [...],                   // 章节列表（含段落文本，供 Claude 逐章阅读）
  "template_blocks": [...],            // 模板中的 section 区块
  "template_paragraphs": [...],        // 每个段落的 index、text、block_id
  "template_tables": [...],            // 每个表格的 index、rows
  "ordered_template_nodes": [...],     // 渲染器需要的节点序列
  "metadata": { ... }                  // 段落/表格/章节统计
}
```

---

### 步骤 2：提取需求规格书

| 项目 | 说明 |
|------|------|
| **执行者** | Claude |
| **输入** | `tender_parsed.json` 的 chapters |
| **核心逻辑** | 两轮提取 → 标注 section 处理方式 |

**两轮提取过程**：

1. **第一轮（逐章）**：
   - 招标公告 → 项目基本信息、资质要求
   - 投标人须知 → 程序性要求、废标条件
   - 评标办法 → 评分项（名称、分值、计分规则、证明材料）
   - 投标文件格式 → 每个 section 的填写要求

2. **第二轮（合并）**：
   - 解析交叉引用（"按照前附表要求" → 查找并合并）
   - 去重、矛盾检测
   - 关联 section 和评分项

3. **标注 section 处理方式**（强制步骤）：
   为每个 `template_block` 标注：
   - `type`: `table_fill` / `evidence_attach` / `content_compose` / `skip`
   - `doc_type`: `service_team` / `performance_cases` / `service_plan` / `financial_report` 等

**产出文件**：

| 文件 | 路径 | 说明 |
|------|------|------|
| 需求规格书 | `output/requirements_spec.json` | 核心判断产物 |

**`requirements_spec.json` 关键字段**：

```json
{
  "parse_run_id": "abc123",
  "qualification_requirements": [
    {
      "id": "Q1",
      "requirement": "具有独立法人资格",
      "evidence_needed": "营业执照副本",
      "scoring_related": true,
      "source_text_exact": "投标人须为..."
    }
  ],
  "scoring_matrix": [
    {
      "id": "S1",
      "name": "同类业绩",
      "max_score": 10,
      "scoring_rule": "每提供一个得2分，最多5个",
      "evidence_needed": ["合同扫描件"],
      "quantity_constraint": { "max": 5, "time_range": "近三年" }
    }
  ],
  "invalid_bid_conditions": [
    { "id": "R1", "severity": "fatal", "condition": "未提供投标保证金" }
  ],
  "section_requirements": [
    {
      "section_id": "section-1626",
      "title": "二十一、服务团队",
      "type": "table_fill",
      "doc_type": "service_team",
      "requirements": ["提供服务团队人员列表"],
      "scoring_link": ["S5"],
      "evidence_list": ["人员资格证书", "社保缴纳证明"]
    }
  ]
}
```

---

### 步骤 3：用户确认需求规格书

| 项目 | 说明 |
|------|------|
| **执行者** | Claude + 用户 |
| **输入** | `requirements_spec.json` |
| **核心逻辑** | 展示摘要 → 等待确认 → 修正循环 |

**展示内容**：
- 资质要求（N 条）
- 评分矩阵（N 项，满分 X 分）
- 废标红线（N 条）
- Section 处理方式（需要 builder 的 / 需要撰写内容的）
- 歧义待确认（N 处）

**规则**：
- 用户回复"确认"后才进入步骤 4
- 用户指出修正 → 修改 `requirements_spec.json` → 重新展示
- **不得跳过此步骤**

**产出文件**：无独立产出（可能更新 `requirements_spec.json`）

---

### 步骤 4：加载素材库能力图谱

| 项目 | 说明 |
|------|------|
| **执行者** | Claude |
| **输入** | 素材库的 5 个索引/说明文件 |
| **核心逻辑** | 建立对素材库"有什么、怎么找"的全面认知 |

**必须按顺序读取的文件**：

| 序号 | 文件 | 获取的知识 |
|------|------|-----------|
| 1 | `素材库/图片素材库skill/SKILL.md` | 分流逻辑、主题映射、证据组、检索优先级 |
| 2 | `素材库/素材库使用说明_给标书智能体.md` | 固定检索策略、取图规则、禁止规则 |
| 3 | `素材库/00_公司核心信息/00_总索引_给标书智能体.md` | 文字素材入口（资质、业绩、人员等） |
| 4 | `素材库/图片素材库skill/references/00_image_references_index.md` | 图片主题分册索引 |
| 5 | `bid-skill/references/material_library_requirements.md` | 素材库 skill 在标书流程中的职责边界 |

**读完后 Claude 应能回答**：
- 素材库有哪些分类？每类应该用什么方式检索？
- 哪些素材有标准推荐图可以直接取？
- 结构化字段能提供什么业务判断依据？
- 什么是禁止的？（不跨人取材、不跨类别盲搜、签字处默认留空）

**产出文件**：无独立产出（内部认知准备）

---

### 步骤 5：智能素材匹配

| 项目 | 说明 |
|------|------|
| **执行者** | Claude |
| **输入** | `requirements_spec.json` + 素材库 |
| **核心逻辑** | 从素材库能力出发匹配 section 需求 |
| **参考文档** | `references/material_matching_rules.md` |

**执行过程**：

1. **逐 section 分析素材需求类型**：图片附件 / 文字内容 / 混合 / builder 已覆盖 / 无需素材

2. **按检索策略映射表选择最精确检索路径**：

   | section 需要的 | 检索策略 | 禁止 |
   |---------------|---------|------|
   | 营业执照 | 读 `company_license.md` 取标准推荐图 | 不要全库搜 |
   | 资质证书 | 读 `company_qualifications_images.md` + category 过滤 | 不要混入其他类别 |
   | 团队成员证书 | `search_personnel_cert_registry.py` 按 cert_type 精确检索 | 不要不分人搜 |
   | 业绩合同 | `search_contract_registry.py` 按 service_type + date 精确检索 | 不要全库搜合同 |
   | 财务报告 | 按年份从 `04_财务报告/` 对应子目录取 | 不要混合年份 |

3. **验证搜索结果**（必查）：
   - category 与期望类别一致
   - subject_name 与期望人员一致
   - 素材路径文件实际存在
   - 同一张图未重复分配到无关 section

4. **维护全局素材分配表**防止重复

5. **为纯渲染 Builder 准备结构化数据**：

   | Builder | 数据准备要点 |
   |---------|-------------|
   | `service_team` | 读评标办法 → 从 `company_personnel.md` 选人员 → 检索证书/社保图片 → 构造 roster |
   | `performance_cases` | 读评标办法 → 从 `PERFORMANCE_RECORDS.md` 选案例 → 检索合同图片 → 按类别分组 |
   | `service_plan` | 读评标办法评分标准 → 撰写方案内容 → 写入 paragraphs |

6. **强制完整性检查**：逐个确认所有标注了 doc_type 的 section 是否已配置

**产出文件**：

| 文件 | 路径 | 说明 |
|------|------|------|
| 检索策略记录 | `output/search_config.json` | 每个字段的检索方法、验证结果、section_material_mapping |
| 素材清单 | `output/materials.json` | attachments 映射 + 结构化数据 + validation_summary |

**`search_config.json` 结构**：

```json
{
  "parse_run_id": "abc123",
  "strategy": "ai_driven_v2",
  "materials": [
    {
      "field": "company_license",
      "type": "single",
      "retrieval_method": "reference_file",
      "reference_file": "company_license.md",
      "search": { "query": "营业执照", "category": "01_营业执照", "limit": 1 },
      "validation": { "category_match": true, "file_exists": true }
    }
  ],
  "section_material_mapping": [
    {
      "section_id": "section-xxx",
      "mode": "evidence_attach",
      "material_field": "company_license"
    }
  ]
}
```

**`materials.json` 结构**：

```json
{
  "attachments": {
    "company_license": "<素材库绝对路径>/01_营业执照/营业执照_法人.jpeg",
    "iso_certifications": [
      {
        "iso_code": "ISO9001",
        "cert_image": "<路径>",
        "verify_screenshots": ["<路径>"]
      }
    ]
  },
  "service_team": { "roster": [...], "table_index": 5, "column_mapping": {...} },
  "performance_cases": { "cat1": [...], "cat2": [...] },
  "service_plan": { "paragraphs": [...] },
  "validation_summary": {
    "total_fields": 15,
    "validated": 13,
    "missing": 2,
    "missing_details": [...]
  }
}
```

---

### 步骤 6：输出素材匹配报告

| 项目 | 说明 |
|------|------|
| **执行者** | Claude |
| **输入** | `requirements_spec.json` + `search_config.json` + `materials.json` |
| **核心逻辑** | 逐条对账需求 vs 已匹配素材 |

**对账流程**：

1. **资质要求对账**：遍历 `qualification_requirements` 每一条
   - 证书等级是否达标
   - 有效期是否覆盖投标截止日期
   - 证书类型是否匹配要求

2. **评分项对账**：遍历 `scoring_matrix` 每一项
   - 合同类型是否匹配"同类业绩"
   - 合同签订日期是否在时间范围内
   - 匹配素材数量是否满足 `quantity_constraint`
   - 预估得分

3. **缺失汇总**：标注严重性（high/medium/low）和建议操作

**产出文件**：

| 文件 | 路径 | 说明 |
|------|------|------|
| 素材匹配报告 | `output/material_match_report.json` | qualification_match、scoring_match、missing_materials、summary |

---

### 步骤 7：撰写文字内容

| 项目 | 说明 |
|------|------|
| **执行者** | Claude |
| **输入** | `requirements_spec.json` + `tender_parsed.json` + 素材库公司信息 |
| **核心逻辑** | 每个 section 三步：读要求 → 写内容 → 验覆盖 |
| **参考文档** | `references/section_fill_rules.md` |

**通用撰写流程（适用于所有需要写文字的 section）**：

**第一步：读要求** — 从三个来源提取：

| 来源 | 内容 |
|------|------|
| 评标办法 | scoring_matrix 中关联的评分项、评分维度、分值区间 |
| 技术要求/服务内容 | tender_parsed.json 中的技术要求、服务范围、具体指标 |
| 投标文件格式区"注" | 该 section 模板中的提示文字 |

**第二步：写内容**：
- 逐条回应要求清单
- 引用招标原文（项目名称、服务范围、时间要求）
- 结合公司实际（从 `00_公司核心信息/` 获取）
- 有具体措施，禁止占位符（XXX、待补充）

**第三步：验覆盖**：逐条对照要求清单，确认无遗漏

**输出路径**：

| 情况 | 输出位置 | 格式 |
|------|---------|------|
| `doc_type = service_plan`（有 builder） | `materials.json` 的 `service_plan` 字段 | `paragraphs` 列表或 `sections` 按 block_id 分组 |
| 无专属 builder 的文字 section | `content_overrides.json` | `mode: "content_compose"` + `paragraphs` 列表 |

**产出文件**：

| 文件 | 路径 | 说明 |
|------|------|------|
| 文字内容 overrides | `output/content_overrides.json` | 无专属 builder 的 section 内容 |
| 素材清单（更新） | `output/materials.json` | service_plan 字段追加方案内容 |

**`content_overrides.json` 结构**：

```json
{
  "section_overrides": [
    {
      "section_id": "section-xxx",
      "mode": "content_compose",
      "paragraphs": ["段落1", "段落2", "..."],
      "anchor_paragraph_index": 525,
      "review_flag": "llm_generated"
    }
  ]
}
```

---

### 步骤 8：准备基础数据

| 项目 | 说明 |
|------|------|
| **执行者** | Claude |
| **输入** | `tender_parsed.json` |
| **核心逻辑** | 从章节中提取项目基本信息 |

**产出文件**：

| 文件 | 路径 | 说明 |
|------|------|------|
| 项目基本信息 | `output/basic_info.json` | project_name、bid_no、deadline、purchaser、budget 等 |

> **注**：企业信息（company_info）由管道内部 `MaterialLibraryProfileLoader` 确定性生成，不再需要 Claude 手动构造。

---

### 步骤 9：运行管道

| 项目 | 说明 |
|------|------|
| **执行者** | Python 脚本 `run_bid_pipeline.py` |
| **输入** | 步骤 1-8 的所有产出文件 + 招标文件原件 |
| **核心逻辑** | 8 个子步骤串联执行 |

**前置门禁**：

```bash
python bid-skill/scripts/pre_pipeline_check.py --output-dir output/
```

如果检查失败，禁止运行管道。

**管道命令**：

```bash
python bid-skill/scripts/run_bid_pipeline.py \
  --tender-path <招标文件.docx> \
  --requirements-spec output/requirements_spec.json \
  --search-config output/search_config.json \
  --materials output/materials.json \
  --content-overrides output/content_overrides.json \
  --basic-info output/basic_info.json \
  --manifest 素材库skill/manifest.json \
  --output-dir output/
```

**管道内部 8 个子步骤**：

| 子步骤 | 操作 | 关键脚本/模块 | 产出 |
|--------|------|--------------|------|
| 1/8 | 解析招标文件（或 `--skip-parse` 复用） | `tender_parser.py` | `tender_parsed.json` |
| 2/8 | 加载 Claude 提供的素材 | — | `materials.json`（复制到 output） |
| 3/8 | 校验素材完整性 | `validate_materials.py` | `validation_report.json` |
| 4/8 | 构建 instruction | `build_instruction.py` | `instruction.json` |
| 5/8 | 自动生成 section_overrides | `run_bid_pipeline.py` 内置逻辑 | 更新 `instruction.json` |
| 5.5/8 | 校验 instruction 完整性 | 内置 `_validate_instruction_completeness` | 通过/中止 |
| 5.6/8 | 校验 builder 图片路径 | 内置 `_validate_builder_image_paths` | 通过/中止 |
| 6/8 | 生成 fill_actions | `template_filler.py` | `fill_actions.json` |
| 7/8 | 渲染标书 | `docx_renderer.py` | **`generated_bid.docx`** |
| 8/8 | 自动审核 | `bid_reviewer.py` | `review_checklist.json` |

**管道内部关键模块**：

```
build_instruction.py
  ├── FieldPackBuilder          # 构造字段包（公司名、法代、联系方式等）
  ├── MaterialMappingRules      # 素材映射规则
  └── MaterialLibraryProfileLoader  # 确定性加载企业信息

template_filler.py
  ├── DocTypeClassifier         # section → doc_type 分类
  ├── DocTypeRegistry           # doc_type → Builder 注册表
  └── 18 个 Builder             # 各类型 section 的专用生成器
      ├── LetterOfBidBuilder
      ├── ServiceTeamBuilder     (纯渲染：数据由 Claude 传入)
      ├── PerformanceCasesBuilder(纯渲染：数据由 Claude 传入)
      ├── ServicePlanBuilder     (文字填充：内容由 Claude 撰写)
      ├── FinancialReportBuilder
      └── ... (共 18 个)

docx_renderer.py
  └── MinimalDocxEditor         # 执行 fill_actions，写入 docx
```

**产出文件**：

| 文件 | 路径 | 说明 |
|------|------|------|
| 指令文件 | `output/instruction.json` | 企业信息 + 项目信息 + 素材 + section_overrides |
| 填充动作 | `output/fill_actions.json` | 所有填充动作列表 |
| **最终标书** | **`output/generated_bid.docx`** | **★ 最终产出物 ★** |
| 审核清单 | `output/review_checklist.json` | 自动审核结果 |
| 校验报告 | `output/validation_report.json` | 素材完整性校验 |

---

### 步骤 10：自动检查

| 项目 | 说明 |
|------|------|
| **执行者** | Claude |
| **输入** | `generated_bid.docx` + `review_checklist.json` |
| **核心逻辑** | 逐 section 验内容 + 逐条处理审核问题 |

**关键要求**：
- **必须打开 docx 检查实际内容**，不能只看 exit code
- 阅读 `review_checklist.json`，逐条处理问题项
- 如有问题，修正输入文件后重跑管道

**产出文件**：无独立产出（如有问题则触发修正 → 重跑管道）

---

### 步骤 11：Claude 语义审核

| 项目 | 说明 |
|------|------|
| **执行者** | Claude |
| **输入** | `requirements_spec.json` + `material_match_report.json` + `fill_actions.json` + `review_checklist.json` |
| **核心逻辑** | 三个审核块 |

**三个审核块**：

| 块 | 输入 | 输出 | 说明 |
|----|------|------|------|
| 资质验证 | qualification_requirements + qualification_match + fill_actions | `qualification_verification` | 逐条确认 verified / missing / mismatch |
| 评分预估 | scoring_matrix + scoring_match + fill_actions | `scoring_estimate` | 逐项 breakdown，给出得分区间 |
| 风险识别 | 前两块结果 + review_checklist | `risk_items` + `section_status` + `human_action_required` | severity 分 high/medium/low |

**产出文件**：

| 文件 | 路径 | 说明 |
|------|------|------|
| 语义审核报告 | `output/semantic_review.json` | qualification_verification、scoring_estimate、risk_items、section_status、human_action_required |

---

### 步骤 12：输出综合质检报告

| 项目 | 说明 |
|------|------|
| **执行者** | Claude |
| **输入** | `review_checklist.json` + `semantic_review.json` + `material_match_report.json` |
| **核心逻辑** | 合并三份报告 → 评级 → 展示可读摘要 |

**合并规则**：

| 字段 | 来源 |
|------|------|
| `scoring_estimate` | 从 semantic_review.json 复制 |
| `risk_summary` | 汇总 semantic_review.risk_items，按 severity 统计 |
| `section_completion` | 汇总 semantic_review.section_status，按状态统计 |
| `human_action_required` | 合并三个来源（material_match + semantic_review + auto_check）并去重 |

**评级标准**：

| 等级 | 条件 |
|------|------|
| **A** | 无 high severity 风险 且 pending_human / total_sections < 10% |
| **B** | high severity ≤ 1 且 pending_human / total_sections < 20% |
| **C** | 其他 |

**产出文件**：

| 文件 | 路径 | 说明 |
|------|------|------|
| 综合质检报告 | `output/quality_report.json` | overall_grade、scoring_estimate、risk_summary、human_action_required、recommendation |

---

## 全流程文件产出汇总

```
output/
│
│  ── 步骤 1 产出 ──
├── tender_parsed.json            # 招标文件解析结果
├── template_structure.json       # 模板结构 sidecar
├── section_ranges.json           # section 段落范围
│
│  ── 步骤 2 产出 ──
├── requirements_spec.json        # 需求规格书
│
│  ── 步骤 5 产出 ──
├── search_config.json            # 检索策略记录
├── materials.json                # 素材清单 + 结构化数据 + 方案内容
│
│  ── 步骤 6 产出 ──
├── material_match_report.json    # 素材匹配报告
│
│  ── 步骤 7 产出 ──
├── content_overrides.json        # 文字内容 overrides
│
│  ── 步骤 8 产出 ──
├── basic_info.json               # 项目基本信息
│
│  ── 步骤 9 管道产出 ──
├── validation_report.json        # 素材校验报告
├── instruction.json              # 最终指令文件
├── fill_actions.json             # 填充动作列表
├── generated_bid.docx            # ★ 最终标书文件 ★
├── review_checklist.json         # 自动审核清单
│
│  ── 步骤 11 产出 ──
├── semantic_review.json          # 语义审核报告
│
│  ── 步骤 12 产出 ──
└── quality_report.json           # 综合质检报告
```

---

## 已注册 Builder 列表

管道通过 `doc_type_registry.py` 将 section 的 `doc_type` 映射到对应的 Builder：

| doc_type | Builder | 数据来源 |
|----------|---------|---------|
| `letter_of_bid` | LetterOfBidBuilder | 规则生成 |
| `authorization_letter` | AuthorizationLetterBuilder | 规则生成 |
| `commitment_letter` | CommitmentLetterBuilder | 规则生成 |
| `bid_bond_refund_account` | BidBondRefundAccountBuilder | 规则生成 |
| `attachment_placeholder` | AttachmentPlaceholderBuilder | 规则生成 |
| `bid_summary_table` | BidSummaryTableBuilder | basic_info |
| `bid_cover` | BidCoverBuilder | basic_info + company_info |
| `integrity_commitment` | IntegrityCommitmentBuilder | 规则生成 |
| `related_party_disclosure` | RelatedPartyDisclosureBuilder | 规则生成 |
| `qualification_certificate` | QualificationCertificateBuilder | materials.attachments |
| `management_certification` | ManagementCertificationBuilder | materials.attachments（结构化） |
| `enterprise_credit` | EnterpriseCreditBuilder | materials.attachments |
| `years_of_experience` | YearsOfExperienceBuilder | materials.attachments |
| `financial_report` | FinancialReportBuilder | materials.attachments |
| `bidder_introduction` | BidderIntroductionBuilder | company_info |
| `service_team` | ServiceTeamBuilder | **Claude 传入结构化 roster**（纯渲染） |
| `performance_cases` | PerformanceCasesBuilder | **Claude 传入结构化案例**（纯渲染） |
| `service_plan` | ServicePlanBuilder | **Claude 撰写的方案内容**（纯渲染） |

---

## 多重门禁机制

管道设计了多层校验，确保数据质量：

```
Claude 步骤 5 完整性检查
         │
         ▼
pre_pipeline_check.py          ← 步骤 9 前置门禁
         │
         ▼
Schema 验证 (validate_pipeline_inputs)
         │
         ▼
血缘校验 (parse_run_id 一致性)
         │
         ▼
素材完整性校验 (validate_materials)
         │
         ▼
instruction 完整性校验 (_validate_instruction_completeness)
         │
         ▼
Builder 图片路径校验 (_validate_builder_image_paths)
         │
         ▼
fill_actions 占位符检查
         │
         ▼
自动审核 (bid_reviewer.py)
         │
         ▼
Claude 语义审核（步骤 11）
         │
         ▼
综合质检报告（步骤 12）
```

任何一层校验失败（非警告级别），管道将中止执行并给出明确的修复建议。
