# 需求规格书字段规则

> 本文档从 SKILL.md 步骤2下沉，定义 `section_requirements` 的字段格式和 `doc_type` 判断方法。

## section_requirements 字段格式

```json
{
  "section_requirements": [
    {
      "section_id": "section-1626",
      "title": "二十一、服务团队",
      "type": "table_fill",
      "doc_type": "service_team",
      "requirements": ["提供服务团队人员列表", "附人员资质证书及社保证明"],
      "scoring_link": ["S5"],
      "evidence_list": ["人员资格证书", "社保缴纳证明"]
    }
  ]
}
```

### 字段说明

- `section_id`: 从 `template_blocks[].block_id` 复制
- `title`: 从 `template_blocks[].title` 复制
- `type`: 根据 section 内容判断
  - `table_fill`: 需要填表格（如服务团队、业绩案例、开标一览表）
  - `evidence_attach`: 需要插入证书图片（如资质证书、财务报告）
  - `content_compose`: 需要 LLM 撰写文字（如技术方案、实施计划）
  - `skip`: 留空或不需要处理
- `doc_type`: 如果该 section 需要专用 builder，标注对应值。可选值：
  - `service_team` - 服务团队
  - `performance_cases` - 业绩案例
  - `financial_report` - 财务报告
  - `years_of_experience` - 从业年限
  - `enterprise_credit` - 企业信誉
  - `management_certification` - 管理体系认证
  - `qualification_certificate` - 资质证书
  - `bid_summary_table` - 开标一览表
  - `bid_cover` - 封面
  - `authorization_letter` - 授权书
  - `service_plan` - 需要撰写文字内容的 section（服务方案、技术方案等通用方案类）
  - `tech_deviation_table` - 技术或服务需求响应偏离表
  - `contract_deviation_table` - 合同条款响应偏离表
  - `local_service` - 本地服务能力
  - `p2p_response` - 点对点应答（《技术要求与服务内容》逐条应答）
  - `confidentiality_measures` - 服务及保密措施
  - `consulting_service` - 专业咨询服务
  - 其他见 `app/generation/doc_type_registry.py`
- `requirements`: 该 section 的具体要求（从"注"说明中提取）
- `scoring_link`: 关联的评分项 ID（如有）
- `evidence_list`: 需要附的证明材料列表

### doc_type 判断方法

1. section 标题包含"服务团队"、"项目团队"、"拟派人员" → `service_team`
2. section 标题包含"业绩"、"类似项目"、"合同" → `performance_cases`
3. section 标题包含"财务报告"、"审计报告" → `financial_report`
4. section 标题包含"从业年限"、"成立时间" → `years_of_experience`
5. section 标题包含"企业信誉"、"诚信记录" → `enterprise_credit`
6. section 标题包含"管理体系"、"ISO"、"质量认证" → `management_certification`
7. section 标题包含"资质证书"、"营业执照" → `qualification_certificate`
8. section 标题包含"技术或服务需求响应偏离表"、"技术偏离" → `tech_deviation_table`
9. section 标题包含"合同条款响应偏离表"、"合同偏离" → `contract_deviation_table`
10. section 标题包含"本地服务能力"、"本地化服务" → `local_service`
11. section 标题包含"点对点应答"、"逐条应答" → `p2p_response`
12. section 标题包含"保密措施"、"服务及保密" → `confidentiality_measures`
13. section 标题包含"专业咨询服务"、"咨询服务" → `consulting_service`
14. section 的 type 为 `content_compose`（且不匹配以上规则）→ `service_plan`
15. 其他根据内容判断
