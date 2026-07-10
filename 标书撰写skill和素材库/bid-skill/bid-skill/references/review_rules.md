# 语义审核与质检报告规则

> 本文档从 SKILL.md 步骤11-12下沉，定义语义审核的分块执行方式和质检报告的合并规则。

## 步骤 11：Claude 语义审核

输出 `semantic_review.json`，分三块执行（避免一次性处理过多文件导致遗漏）。

### 第一块：资质验证

- 输入：`requirements_spec.json` 的 `qualification_requirements` + `material_match_report.json` 的 `qualification_match` + `fill_actions.json`
- 输出：`qualification_verification` — 逐条确认标书中是否包含对应证据
  - 对比 `material_match_report.qualification_match` 的预期 vs `fill_actions` 的实际填充
  - 标注 `verified` / `missing` / `mismatch`

### 第二块：评分预估

- 输入：`requirements_spec.json` 的 `scoring_matrix` + `material_match_report.json` 的 `scoring_match` + `fill_actions.json`
- 输出：`scoring_estimate` — 逐项预估得分
  - 逐项 breakdown，不能只给总分
  - 区分 technical / commercial / price 三类
  - 给出 `total_range`（区间，如"72-78 / 100"）

### 第三块：风险识别 + section 状态 + 人工清单

- 输入：前两块的结果 + `review_checklist.json`
- 输出：
  - `risk_items` — severity=high/medium/low
    - high：可能导致废标或重大失分（在对话中醒目提示用户）
    - medium：可能导致扣分
    - low：建议优化但不影响投标
  - `section_status` — 每个 section 标为 `completed` / `completed_llm` / `pending_human`
  - `human_action_required` — 每项含 `action`（做什么）、`priority`（高/中/低）、`section_id`（关联 section），按 priority 排序

## 步骤 12：综合质检报告

合并 `review_checklist.json` + `semantic_review.json` + `material_match_report.json`，输出 `quality_report.json`。

### 合并规则

- `scoring_estimate`：从 `semantic_review.json` 复制（基于最终产出物的预估）
- `risk_summary`：汇总 `semantic_review.risk_items`，按 severity 统计
- `section_completion`：汇总 `semantic_review.section_status`，按状态统计
- `human_action_required`：合并以下三个来源并去重
  - `material_match_report.missing_materials`（来源标记 `material_match`）
  - `semantic_review.human_action_required`（来源标记 `semantic_review`）
  - `review_checklist.auto_checks` 中的失败项（来源标记 `auto_check`）
- `overall_grade`（基于相对比例，适应不同规模的项目）：
  - A = 无 high severity 风险 且 pending_human / total_sections < 10%
  - B = high severity <= 1 且 pending_human / total_sections < 20%
  - C = 其他
- `recommendation`：提到具体项目名称和具体建议，不使用通用模板

### 对话展示格式

```
📊 质检报告

评级：{overall_grade}（{grade_basis}）
预估得分：{total_range} / {max_possible}

⚠️ 高风险项（{N}项）：
1. {description} → 影响：{impact}
2. ...

需人工处理（{N}项）：
1. [高] {action}（{section_title}）
2. [中] {action}（{section_title}）
3. ...

建议：{recommendation}
```

模板：`templates/quality_report_template.json`
