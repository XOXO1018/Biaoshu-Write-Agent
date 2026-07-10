# Builder 参考与数据格式

## 已注册 builder

| doc_type | builder |
|----------|---------|
| letter_of_bid | LetterOfBidBuilder |
| authorization_letter | AuthorizationLetterBuilder |
| commitment_letter | CommitmentLetterBuilder |
| bid_bond_refund_account | BidBondRefundAccountBuilder |
| attachment_placeholder | AttachmentPlaceholderBuilder |
| bid_summary_table | BidSummaryTableBuilder |
| bid_cover | BidCoverBuilder |
| integrity_commitment | IntegrityCommitmentBuilder |
| related_party_disclosure | RelatedPartyDisclosureBuilder |
| qualification_certificate | QualificationCertificateBuilder |
| management_certification | ManagementCertificationBuilder |
| enterprise_credit | EnterpriseCreditBuilder |
| years_of_experience | YearsOfExperienceBuilder |
| financial_report | FinancialReportBuilder |
| bidder_introduction | BidderIntroductionBuilder |
| service_team | ServiceTeamBuilder |
| performance_cases | PerformanceCasesBuilder |
| service_plan | ServicePlanBuilder（通用内容撰写：服务方案/技术方案等） |
| tech_deviation_table | TechDeviationTableBuilder（技术或服务需求响应偏离表） |
| contract_deviation_table | ContractDeviationTableBuilder（合同条款响应偏离表） |
| local_service | LocalServiceBuilder（本地服务能力） |
| p2p_response | P2pResponseBuilder（点对点应答：《技术要求与服务内容》逐条应答） |
| confidentiality_measures | ConfidentialityMeasuresBuilder（服务及保密措施） |
| consulting_service | ConsultingServiceBuilder（专业咨询服务） |
| pricing_table | PricingTableBuilder（报价表：折扣率/费率/单价，按行填入） |
| review_index | ReviewIndexBuilder（评审索引表：评审标准对应页码） |
| customer_satisfaction | CustomerSatisfactionBuilder（客户满意度评价：证明材料图片插入） |
| requirement_response_table | RequirementResponseTableBuilder（条款响应表：商务/技术条款逐条简短回复，纯表格） |

## 关键词注册表

所有 doc_type 与关键词的映射集中在 `app/generation/keyword_registry.py` 维护。TemplateAgent 和 DocTypeClassifier 均从此文件获取关键词，确保两套分类器 100% 同步。

**添加新 doc_type 的步骤：**
1. 在 `keyword_registry.py` 的 `KEYWORD_REGISTRY` 元组中添加新条目
2. 在 `doc_type_registry.py` 的 `_ROUTES` 中注册对应的 Builder+Writer
3. 实现 Builder 和 Writer 类

**添加新关键词到已有 doc_type：**
1. 在 `keyword_registry.py` 中找到对应 doc_type 的条目，追加关键词
2. 注意顺序：具体关键词在宽泛关键词之前（如"廉洁承诺书"在"承诺书"之前）
3. 两个消费方都使用最长关键词匹配策略，无需担心顺序冲突

**关键词映射规则：**
- "报价表/报价一览表/报价承诺函/报价函" → `pricing_table`（报价类）
- "开标一览表" → `bid_summary_table`（开标汇总表，独立于报价类）

## materials.json 结构化数据要求

部分 builder 需要结构化数据，不能只给扁平图片列表：

| attachments 字段 | 格式 | builder |
|-----------------|------|---------|
| `iso_certifications` | `[{iso_code, system_name, scope, issuer, valid_to, cert_image, verify_screenshots}]` | ManagementCertificationBuilder |
| `performance_contract_pages` | `{合同名: [图片路径]}` | PerformanceCasesBuilder |
只给扁平列表时，builder 会走回退路径，表格不填、截图不插。

> **注意**：`service_team` 和 `performance_cases` 已改为纯渲染架构，
> 数据不再通过 materials.json 的 attachments 传递，而是由 Claude 在
> 步骤 5 准备好结构化数据，直接写入 instruction.json 的顶层字段
> （`service_team` / `performance_cases`），详见下方格式说明。

## content_overrides 支持的 mode

| mode | 用途 | 渲染方式 |
|------|------|---------|
| `content_compose` | LLM 撰写文字 | 多行文本填入空段落区域 |
| `docx_merge` | 合并现有 docx | 保留图片和排版 |
| `evidence_attach` | 插入证书/合同图片 | 逐张插入 |
| `skip` | 跳过此 section | 过滤 builder 已产生的 action |

**override 格式示例：**

```json
{
  "section_overrides": [
    {
      "section_id": "section-xxx",
      "mode": "content_compose",
      "paragraphs": ["段落1", "段落2"],
      "anchor_paragraph_index": 525,
      "review_flag": "llm_generated"
    },
    {
      "section_id": "section-yyy",
      "mode": "evidence_attach",
      "images": ["path/to/img1.png"],
      "anchor_paragraph_index": 540
    },
    {
      "section_id": "section-zzz",
      "mode": "skip",
      "anchor_paragraph_index": 1500,
      "paragraph_range_end": 1520
    }
  ]
}
```

**构造 override 时必须验证：**
- `anchor_paragraph_index` 指向空段落（从 template_paragraphs 确认 raw_text 为空）
- `content_compose` 段落数不超过可用空段落数
- 素材路径指向实际存在的文件
- `evidence_attach` 数量不超过评分规则限制

## 已知问题 checklist

构造输入文件时逐条检查：

| # | 检查项 | 处理方式 |
|---|--------|---------|
| 1 | 封面 logo | 模板 deepcopy 已包含；缺失时用 evidence_attach 补 |
| 2 | 身份证不能混入社保列表 | 授权代表社保列表只放社保截图 |
| 3 | builder 会放错位置的 section | 用 skip mode 跳过 |
| 4 | 从业年限 | 用 evidence_attach 指定全部图片路径 |
| 5 | 财务报告表格 | 用 content_compose 从审计报告（已调整版）提取数据 |
| 6 | 服务团队表格 | instruction.json 的 `service_team` 字段传入结构化 roster |
| 7 | 业绩案例 | instruction.json 的 `performance_cases` 字段传入结构化案例 |
| 8 | 尾部未覆盖 sections | 逐个判断 mode，不能整块跳过 |
| 9 | **builder 内置图片插入的 section 禁止用 evidence_attach override** | 以下 builder 自身会根据段落文本定位并插入图片，**不得**在 `search_config.section_material_mapping` 中为其配置 `material_fields`，否则 override 会额外插入一次导致图片重复或位置错误：`attachment_placeholder`（营业执照等）、`authorization_letter`（身份证+社保）。正确做法：在 `materials.json` 的 `attachments` 中提供素材路径（builder 从 context 读取），但 `section_material_mapping` 的 `material_fields` 留空 |

## 输出文件清单

| 文件 | 来源 |
|------|------|

## builder 专用数据格式（instruction.json 顶层字段）

以下字段由 Claude 在步骤 5 准备，直接写入 instruction.json，
template_filler.py 会透传到 context，builder 从 context 中读取。
**Builder 本身不读取素材库、不调用检索脚本、不做业务判断。**

### service_team

```json
{
  "service_team": {
    "roster": [
      {
        "name": "张三",
        "role": "项目负责人",
        "evaluation_work_years": "10年",
        "certificates": "注册资产评估师",
        "age": "35",
        "education": "本科",
        "images": [
          "E:/biaoshu/素材库/05_人员资质/张三/资格证书.png",
          "E:/biaoshu/素材库/05_人员资质/张三/社保证明.png"
        ]
      }
    ],
    "table_index": 5,
    "column_mapping": {
      "0": {"field": "_seq"},
      "1": {"field": "name"},
      "2": {"field": "age"},
      "3": {"field": "education"},
      "4": {"field": "certificates"},
      "5": {"field": "evaluation_work_years", "format": "从事评估工作{value}"},
      "6": {"field": "role"}
    },
    "stamp_paragraph_index": 1850,
    "date_paragraph_index": 1852,
    "proof_anchor_indexes": [1800, 1805]
  }
}
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `roster` | ✅ | 拟派团队人员列表 |
| `roster[].name` | ✅ | 姓名 |
| `roster[].role` | 可选 | 角色/职务/本项目承担的责任 |
| `roster[].evaluation_work_years` | 可选 | 从事评估工作年限（与 company_personnel.md 同名） |
| `roster[].certificates` | 可选 | 持有资质证书（与 company_personnel.md 同名） |
| `roster[].age` | 可选 | 年龄 |
| `roster[].education` | 可选 | 学历 |
| `roster[].images` | 可选 | 该人员的所有图片（证书+社保），由 Claude 通过素材库 skill 匹配 |
| `table_index` | 推荐 | 人员表格在模板中的 table_index。Claude 从 template_tables 中识别后传入 |
| `column_mapping` | 推荐 | 列映射。key 为列号（字符串），value 含 `field`（roster 字段名）和可选 `format`。`_seq` 自动填序号 |
| `stamp_paragraph_index` | 推荐 | 签章段落的 paragraph_index。Claude 从 template_paragraphs 中识别后传入 |
| `date_paragraph_index` | 推荐 | 日期段落的 paragraph_index。Claude 从 template_paragraphs 中识别后传入 |
| `proof_anchor_indexes` | 推荐 | 图片锚点段落的 paragraph_index 列表 |

**Claude 步骤5构造方法**：
1. 读 `template_tables`，找到人员表格 → 记录 `table_index`，读表头行构造 `column_mapping`
2. 读 `template_paragraphs`，找到签章段落 → 记录 `stamp_paragraph_index`
3. 读 `template_paragraphs`，找到日期段落 → 记录 `date_paragraph_index`
4. 读 `template_paragraphs`，找到资质文件锚点 → 记录 `proof_anchor_indexes`
5. 从素材库读取花名册、匹配图片 → 构造 `roster`
   - **图片必须通过素材库 skill 检索获得，不得直接扫描目录**
   - 必须优先使用搜索结果中的 `resolved_path` 作为绝对路径
   - 必须过滤掉与当前用途无关的文件（如身份证、劳动合同）
   - 构造完后必须逐条验证 `Path(path).exists()` 为 True

以上所有字段不传时 builder 会 fallback 到关键字自动检测，但 fallback 依赖硬编码关键字，
换标书可能匹配不到。**正常流程应全部由 Claude 显式指定。**

### performance_cases

```json
{
  "performance_cases": {
    "cat1": [
      {
        "client": "交通银行股份有限公司",
        "contract_title": "交通银行2023年云上房产评估数据采购合同",
        "contract_date": "2023-05-22",
        "bank_level": "总行级",
        "industry": "房地产评估/土地评估",
        "standard_service_type": "房地产评估服务",
        "contact_name": "李小凡",
        "contact_phone": "021-58589999-2495",
        "resolved_image_paths": ["D:/biaoshu/素材库/08_业绩案例/.../合同_01.png"]
      }
    ],
    "cat2": [],
    "case_proof_anchors": [1722, 1728, 1734],
    "field_mapping": {
      "contract_name": "contract_title",
      "sign_time": "contract_date",
      "level": "bank_level",
      "service_content": "standard_service_type",
      "images": "resolved_image_paths"
    }
  }
}
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `cat1`, `cat2`... | ✅ | 业绩类别，key 由 Claude 根据评标办法命名 |
| `[].client` | ✅ | 甲方名称（与 contract_registry 同名，无需映射） |
| `[].contract_title` | ✅ | 合同名称（registry 字段名，通过 field_mapping 映射到 Builder 的 `contract_name`） |
| `[].contract_date` | ✅ | 签约时间（registry 字段名 YYYY-MM-DD，通过 field_mapping 映射到 Builder 的 `sign_time`） |
| `[].bank_level` | 可选 | 银行层级（registry 字段名，通过 field_mapping 映射到 Builder 的 `level`） |
| `[].industry` | 可选 | 案例所属行业（与 registry 同名，无需映射） |
| `[].standard_service_type` | 可选 | 标准化服务类型（registry 字段名，通过 field_mapping 映射到 Builder 的 `service_content`） |
| `[].contact_name` | 可选 | 联系人姓名（与 registry 同名，无需映射） |
| `[].contact_phone` | 可选 | 联系人电话（与 registry 同名，无需映射） |
| `[].resolved_image_paths` | 可选 | 合同图片路径列表（registry `--with-images` 返回的字段名，通过 field_mapping 映射到 Builder 的 `images`） |
| `case_proof_anchors` | 推荐 | 合同图片插入锚点的 paragraph_index 列表 |
| `field_mapping` | 推荐 | 字段名映射表。key=Builder 内部字段名，value=case dict 实际 key。不传时 Builder 使用默认字段名（向后兼容）。只需列出名称不同的字段 |

**field_mapping 的作用**：解耦 Builder 的"标书表格语义"和素材库的"数据管理语义"。
Claude 从 `search_contract_registry.py --with-images` 拿到的结果直接传入 cat1/cat2，
只需附上 field_mapping 告诉 Builder 如何读取，**不需要做字段名转换或重命名**。

**Claude 步骤5构造方法**：
1. 读评标办法确定业绩类别数量和时间范围约束
2. 用 `search_contract_registry.py --bank-category --bank-level --standard-service-type --date-from --with-images` 精确搜索
3. 搜索结果直接作为 cat1/cat2 的案例数据，附上 field_mapping
   - **图片路径来自 `--with-images` 返回的 `resolved_image_paths`**
   - 构造完后必须逐条验证 `Path(path).exists()` 为 True
4. 读 `template_paragraphs`，找到合同图片插入锚点 → 记录 `case_proof_anchors`

### service_plan

通用内容撰写 builder，适配"服务方案"、"技术方案"、"实施方案"等通用方案类 section。
**注意**：保密措施、咨询服务、本地服务能力已拆分为独立 builder，不再路由到 service_plan。

**结构 A — 单方案（标书中只有一个方案 section）：**

```json
{
  "service_plan": {
    "paragraphs": [
      "一、项目理解",
      "本项目为XXX采购项目，旨在...",
      "二、总体服务方案",
      "我们将采用以下方案为贵单位提供专业评估服务...",
      "三、评估流程",
      "..."
    ]
  }
}
```

**结构 B — 多方案（标书中有多个方案 section，按 block_id 区分）：**

```json
{
  "service_plan": {
    "sections": {
      "section-1162": {
        "paragraphs": ["一、项目理解", "本项目旨在...", "二、实施方案", "..."]
      },
      "section-1500": {
        "paragraphs": ["一、增值服务概述", "我们额外提供...", "二、增值服务内容", "..."]
      }
    }
  }
}
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `paragraphs` | 二选一 | 方案内容段落列表，每项对应 docx 中一个段落。优先使用 |
| `content` | 二选一 | 方案内容字符串，用换行符分隔段落。`paragraphs` 不存在时使用 |
| `source_docx` | 可选 | 如果有预制的方案 docx 文件，优先整体合并（保留排版和图片） |
| `sections` | 可选 | 多方案模式：key 为 block_id，value 为上述字段。同一标书有多个方案 section 时使用 |

**Claude 步骤5构造方法**：
1. 读评标办法中该方案 section 的评分标准，提取所有评分维度
2. 针对每个评分维度撰写对应章节内容，确保完整性和针对性
3. 内容应结合公司实际情况（从 `enterprise_profile` 和 `company_introduction` 获取）
4. 评分维度因项目而异，常见的如：总体方案、评估流程、评估方法、进度控制、响应时间、沟通机制、质量管控
5. 每个维度建议 2-5 段内容，确保方案的完整性和科学性
6. 将撰写好的内容写入 `materials.json` 的 `service_plan` 字段
7. 如果标书中有多个方案 section（如"服务方案"+"增值服务方案"），使用结构 B 按 block_id 分组

**注意**：`paragraphs` 和 `content` 二选一，优先 `paragraphs`。如果有 `source_docx`，
则使用 docx_merge 模式整体合并，忽略 `paragraphs` 和 `content`。

### confidentiality_measures / local_service / consulting_service

三个内容类 builder，数据格式与 `service_plan` 相同，只有顶层 key 不同。

```json
{
  "confidentiality_measures": {
    "paragraphs": [
      "一、保密制度",
      "我司建立了完善的保密管理制度...",
      "二、技术保密措施",
      "在评估过程中，我司将采取以下技术措施..."
    ]
  }
}
```

**Claude 步骤 8 构造方法**：读评标办法中该 section 的评分标准 → 针对评分维度撰写内容 → 写入 `materials.json` 对应顶层字段。

### tech_deviation_table / contract_deviation_table / p2p_response

三个表格类 builder，数据格式相同，只有顶层 key 不同。

```json
{
  "tech_deviation_table": {
    "rows": [
      {"seq": "1", "response": "完全响应", "deviation": "无偏离", "note": "/"},
      {"seq": "2", "response": "完全响应", "deviation": "无偏离", "note": "/"}
    ]
  }
}
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `rows` | ✅ | 逐行应答数据列表 |
| `rows[].seq` | ✅ | 序号，与模板表格第一列匹配 |
| `rows[].response` | 可选 | 投标文件响应，默认"完全响应" |
| `rows[].deviation` | 可选 | 偏离情况，默认"无偏离"（偏离表专用） |
| `rows[].note` | 可选 | 备注/说明，默认"/" |
| `sections` | 可选 | 多 section 模式：key 为 block_id |

**Claude 步骤 8 构造方法**：读招标文件中对应章节的条款列表 → 逐条判断是否完全响应 → 写入 `materials.json` 对应顶层字段。

<!-- APPEND_MARKER -->

### pricing_table

报价表 builder，按行序号匹配 context 数据填入表格最后一列空单元格。

```json
{
  "pricing_table": {
    "tables": [
      {
        "section_id": "section-726",
        "rows": [
          {"seq": "1", "value": "108,000"},
          {"seq": "2", "value": "95,000"}
        ]
      },
      {
        "section_id": "section-694",
        "rows": [
          {"seq": "1", "value": "939,500"},
          {"seq": "大写", "value": "玖拾叁万玖仟伍佰元整"}
        ]
      }
    ]
  }
}
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `tables` | 推荐 | 按 section_id 分组的报价数据（多个报价表时使用） |
| `tables[].section_id` | ✅ | 对应 requirements_spec 中的 section_id |
| `tables[].rows` | ✅ | 该表格的行数据 |
| `rows` | 可选 | 扁平模式（只有一个报价表时直接放顶层） |
| `rows[].seq` | ✅ | 序号或第一列文本，用于匹配模板表格行 |
| `rows[].value` | ✅ | 填入值（金额/费率/折扣率） |

**Claude 步骤 6 构造方法**：
1. 读 requirements_spec 中所有 `doc_type=pricing_table` 的 section
2. 读 tender_parsed 中对应表格结构，确认行数和列含义
3. 根据用户提供的报价策略，计算每行金额
4. 如有多个报价表 section，使用 `tables[]` 按 section_id 分组

### review_index

评审索引表 builder，填入评分标准对应的页码引用。

```json
{
  "review_index": {
    "rows": [
      {"seq": "1", "item": "业界排名", "page_ref": "见附件12第X页"},
      {"seq": "2", "item": "报告样本", "page_ref": "见附件12第X页"}
    ]
  }
}
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `rows` | ✅ | 索引行列表 |
| `rows[].seq` | ✅ | 序号 |
| `rows[].page_ref` | ✅ | 页码引用文本 |

**注意**：页码只有在 docx 渲染完成后才能确定。通常填"见附件X"作为引用，具体页码需人工补充。

<!-- APPEND_MARKER_2 -->

### customer_satisfaction

客户满意度评价 builder，插入满意度证明材料图片。

```json
{
  "customer_satisfaction": {
    "evidence_images": [
      "D:/biaoshu/素材库/09_客户评价/银行A_满意度调查表.png",
      "D:/biaoshu/素材库/09_客户评价/银行B_满意度调查表.png"
    ]
  }
}
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `evidence_images` | ✅ | 满意度证明图片路径列表（绝对路径） |

**Claude 步骤 6 构造方法**：通过素材库 skill 检索"客户满意度"/"客户评价"相关图片 → 验证路径存在 → 写入 materials.json。

### requirement_response_table

条款响应表 builder（简化版偏离表），逐条简短回复商务/技术条款。

```json
{
  "requirement_response_table": {
    "rows": [
      {"seq": "1", "response": "满足", "note": "按招标文件要求执行"},
      {"seq": "2", "response": "满足", "note": "/"}
    ]
  }
}
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `rows` | ✅ | 逐行应答数据 |
| `rows[].seq` | ✅ | 序号 |
| `rows[].response` | ✅ | 响应内容 |
| `rows[].note` | 可选 | 备注说明 |
| `sections` | 可选 | 多 section 模式：key 为 block_id |

**Claude 步骤 8 构造方法**：读招标文件中对应章节的需求条款 → 逐条判断是否满足 → 写入 materials.json。

---

## 完整数据责任矩阵

**每个 builder 的数据由谁负责准备、在哪个步骤完成。**
Claude 执行步骤 5-9 时必须对照此表，确保每个 section 的数据都已准备。

| doc_type | 数据来源 | 负责步骤 | 写入文件 | 缺失后果 |
|----------|---------|---------|---------|---------|
| service_team | 素材库人员 + template_tables | 步骤 6 | materials.json | 团队表格空白 |
| performance_cases | 素材库业绩 + template_tables | 步骤 6 | materials.json | 业绩表格空白 |
| service_plan | Claude 撰写 | 步骤 8 | materials.json | 方案区域空白 |
| tech_deviation_table | 招标文件技术条款 | 步骤 8 | materials.json | 偏离表空白（可能废标） |
| contract_deviation_table | 招标文件商务条款 | 步骤 8 | materials.json | 偏离表空白（可能废标） |
| p2p_response | 招标文件逐条要求 | 步骤 8 | materials.json | 应答表空白 |
| pricing_table | 用户报价 + 招标预算 | 步骤 6 | materials.json | 报价表空白（废标） |
| review_index | 渲染后页码 | 步骤 11 | materials.json | 索引表空白 |
| customer_satisfaction | 素材库客户评价 | 步骤 6 | materials.json | 满意度证明缺失 |
| requirement_response_table | 招标文件需求条款 | 步骤 8 | materials.json | 条款响应空白 |
| local_service | Claude 撰写 | 步骤 8 | materials.json | 本地服务空白 |
| confidentiality_measures | Claude 撰写 | 步骤 8 | materials.json | 保密措施空白 |
| consulting_service | Claude 撰写 | 步骤 8 | materials.json | 咨询服务空白 |
| bid_cover | basic_info + enterprise_profile | 步骤 9 (自动) | basic_info.json | 封面字段"待确认" |
| letter_of_bid | basic_info + enterprise_profile | 步骤 9 (自动) | basic_info.json | 报价函字段"待确认" |
| bid_summary_table | basic_info (amount) | 步骤 9 | basic_info.json | 开标一览表空白 |
| authorization_letter | enterprise_profile.attachments | 步骤 6 (图片) | materials.json | 身份证图片缺失 |
| commitment_letter | enterprise_profile + mapped_fields | 步骤 9 (自动) | — | 承诺函字段"待确认" |
| bid_bond_refund_account | enterprise_profile.bank_info | 步骤 9 (自动) | — | 退款表空白 |
| attachment_placeholder | materials.attachments | 步骤 6 | materials.json | 资质图片缺失 |
| bidder_introduction | enterprise_profile.company_introduction_docx | 步骤 9 (自动) | — | 企业介绍空白 |
| financial_report | materials.attachments | 步骤 6 | materials.json | 财务报告缺失 |
| qualification_certificate | materials.attachments | 步骤 6 | materials.json | 资质证书缺失 |
| management_certification | materials.attachments.iso_certifications | 步骤 6 | materials.json | 管理体系证书缺失 |

### AUTO_HANDLED builder 所需的 basic_info 字段

以下字段必须在步骤 9 的 `basic_info.json` 中提供：

| basic_info 字段 | 使用方 | 说明 |
|----------------|--------|------|
| `project_name` | bid_cover, letter_of_bid | 项目名称 |
| `bid_no` | bid_cover, letter_of_bid | 项目编号 |
| `purchaser` | bid_cover | 采购人名称 |
| `deadline` | letter_of_bid | 投标截止时间 |
| `budget` | letter_of_bid | 预算金额 |
| `sign_date.display_default` | 所有含日期的 builder | 签署日期 |
| `bond_amount` | commitment_letter | 保证金金额 |
| `contract_period` | letter_of_bid | 合同期限 |
| `amount` | bid_summary_table | 投标总价（数字） |
| `amount_upper` | bid_summary_table | 投标总价（大写） |
| `packages` | bid_cover | 标段信息（如有） |
