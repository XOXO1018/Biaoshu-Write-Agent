# 标书撰写 Skill 优化计划：上下文拆分与多模型适配

> 创建时间：2026-04-13
> 状态：待实施
> 前置完成项：服务团队字段统一、业绩案例素材库优化 + Builder column_mapping 改造

---

## 一、问题背景

当前步骤 2（提取需求规格书）将整个 `tender_parsed.json`（~50 万 tokens）一次性交给 LLM 处理，存在两个问题：

1. **上下文超限**：Claude Opus 200K、GPT-4o 128K、千问 128K，均无法装下全文
2. **模型适配性差**：即使装得下，上下文越大决策质量越不稳定，换小模型/开源模型更明显

## 二、解决方案：按章节分步 + 上下文串联

### 核心思路

- **不写预聚合脚本**（硬编码关键词不通用，LLM 聚合又绕回原问题）
- **利用招标文件的行业固定章节结构**作为天然拆分边界
- 每步只读 1-2 个章节（<25K tokens），**上一步的结构化输出作为下一步的输入**串联跨章节依赖
- 步骤 2 的最终输出（`requirements_spec.json`）格式不变，下游步骤 3-12 零影响

### 招标文件章节结构（行业固定，不因项目而变）

| 章节 | 固定含义 | 大小（本标书） |
|------|---------|--------------|
| 第一章 招标公告 | 项目基本信息 | ~6K tokens |
| 第二章 投标人须知 | 资质门槛 + 程序要求 | ~22K tokens |
| 第三章 评标办法 | 评分规则 | ~7K tokens |
| 第四章 技术要求 | 服务内容 + 技术指标 | ~11K tokens |
| 第五章 采购合同 | 合同模板 | ~36K tokens |
| 第六章 附件 | 投标文件格式模板 | ~22K tokens |
| template_blocks | section 列表 | ~7K tokens |
| template_tables | 模板表格 | ~3K tokens |

### 步骤 2 拆分方案

```
步骤 2.1: 读 chapters[0]（招标公告）
  输入：~6K tokens
  输出：project_info（项目名称、编号、截止日期、预算）

步骤 2.2: 读 chapters[2]（评标办法）
  输入：~7K tokens
  输出：scoring_matrix（评分项、分值、计分规则、证明材料）
        + invalid_bid_conditions（废标条件，如果在此章）

步骤 2.3: 读 chapters[1]（投标人须知）+ 步骤 2.2 的 scoring_matrix
  输入：scoring_matrix（~1K）+ 第二章（~22K）= ~23K tokens
  任务：对照 scoring_matrix 每一项，在第二章中查找更严格的门槛要求
  输出：qualification_requirements（资质要求，带 scoring_link 关联评分项）
        + invalid_bid_conditions 补充

步骤 2.4: 读 chapters[3]（技术要求）+ 步骤 2.2 的 scoring_matrix
  输入：scoring_matrix（~1K）+ 第四章（~11K）= ~12K tokens
  任务：对照 scoring_matrix 中方案类评分项，提取具体服务要求
  输出：technical_requirements（方案类 section 的要求清单）

步骤 2.5: 读 template_blocks（~7K tokens）+ 步骤 2.2-2.4 的输出
  输入：template_blocks（~7K）+ 前置输出摘要（~3K）= ~10K tokens
  任务：为每个 section 标注 type + doc_type
  输出：section_requirements

步骤 2.6: 合并 → requirements_spec.json（格式与现有完全一致）
```

### 每步上下文大小

| 子步骤 | 上下文 | 任何 128K 模型？ | 任何 32K 模型？ |
|--------|--------|----------------|----------------|
| 2.1 项目基本信息 | ~6K | ✅ | ✅ |
| 2.2 评分矩阵 | ~7K | ✅ | ✅ |
| 2.3 资质要求 | ~23K | ✅ | ✅ |
| 2.4 技术要求 | ~12K | ✅ | ✅ |
| 2.5 section 标注 | ~10K | ✅ | ✅ |
| 2.6 合并 | ~5K | ✅ | ✅ |

### 跨章节依赖的解决方式

**不靠关键词聚合，靠"上一步输出传递到下一步输入"：**

```
问题：服务团队要求散落在第二章（门槛）+ 第三章（评分）+ 第四章（技术）

解法：
  步骤 2.2 从第三章提取 → scoring_matrix[S5] = {name: "服务团队", rule: "8名..."}
  步骤 2.3 带着 S5 去读第二章 → 发现"至少5名持证"→ 补充到 qualification_requirements
  步骤 2.4 带着 S5 去读第四章 → 发现"需XX地区经验"→ 补充到 technical_requirements
  
  最终 requirements_spec.json 中 S5 关联了三个章节的要求，完整且无遗漏
```

## 三、步骤 5 拆分方案

步骤 5 同样按 section 拆分，每个 section 独立执行素材匹配：

```
步骤 5.1: 服务团队
  输入：requirements_spec 中 doc_type=service_team 的要求（~1K）
       + company_personnel.md（~4K）
       + 模板表格 table_index=27 的表头（~200字）
  上下文：~6K tokens
  输出：service_team 数据（roster + column_mapping + 定位信息）

步骤 5.2: 业绩案例  
  输入：requirements_spec 中 doc_type=performance_cases 的要求（~1K）
       + search_contract_registry.py 搜索结果（~5K）
       + 模板表格的表头（~300字）
  上下文：~7K tokens
  输出：performance_cases 数据（cat1/cat2 + case_table_config + field_mapping）

步骤 5.3-5.N: 其他 section
  每个 section 独立处理，上下文 2K-10K
```

## 四、步骤 7 拆分方案

步骤 7（撰写文字内容）按方案类 section 拆分：

```
步骤 7.1: 服务方案
  输入：scoring_matrix 中该方案的评分标准（~500字）
       + technical_requirements 中的服务要求（~2K）
       + 公司素材（company_introduction.md 摘要 ~2K）
  上下文：~5K tokens
  输出：service_plan.sections["section-1162"].paragraphs

步骤 7.2-7.N: 其他方案类 section
  每个独立写
```

## 五、影响范围评估

| 组件 | 是否需要修改 | 说明 |
|------|------------|------|
| SKILL.md 步骤 2 | ✅ 需要 | 从"逐章阅读"改为"分步读取 + 上下文串联" |
| SKILL.md 步骤 5 | ✅ 需要 | 细化每个 section 的独立处理流程 |
| SKILL.md 步骤 7 | ✅ 需要 | 细化每个方案的独立撰写流程 |
| requirements_spec.json 格式 | ❌ 不变 | 最终输出格式完全一致 |
| materials.json 格式 | ❌ 不变 | |
| instruction.json 格式 | ❌ 不变 | |
| tender_parser.py | ❌ 不变 | 已按章节输出结构化 JSON |
| Builder / Writer | ❌ 不变 | 纯渲染，不关心上游提取方式 |
| 管道脚本 | ❌ 不变 | |
| 素材库 skill | ❌ 不变 | |
| pre_pipeline_check.py | ❌ 不变 | |

**改动范围仅限 SKILL.md 的工作流描述。所有代码和数据格式均不变。**

## 六、实施顺序

1. **更新 SKILL.md 步骤 2**：拆分为 2.1-2.6 子步骤，每步明确输入来源和上下文大小
2. **更新 SKILL.md 步骤 5**：按 section 拆分，每个 section 独立处理
3. **更新 SKILL.md 步骤 7**：按方案类 section 拆分
4. **用当前招标文件端到端测试**：验证拆分后的流程产出与拆分前一致
5. **（可选）用千问模型测试**：验证多模型适配性

## 七、设计原则总结

| 原则 | 说明 |
|------|------|
| 章节结构是行业固定的 | 不需要写代码发现章节边界，招标文件规范已经定义好了 |
| 不靠关键词聚合 | 硬编码关键词换标书就失效，不通用 |
| 上下文通过输出传递串联 | 步骤 2.2 的评分矩阵作为步骤 2.3 的输入，解决跨章节依赖 |
| 最终输出格式不变 | 下游零影响，只改 SKILL.md 指令编排 |
| 每步 <25K tokens | 任何 32K+ 窗口的模型都能跑 |
