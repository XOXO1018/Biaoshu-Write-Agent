# 智能素材匹配规则

> 本文档是 SKILL.md 步骤 4 的详细规则参考。Claude 在执行素材匹配时必须遵循以下规则。

## 1. 确定素材类型

对每个 section，判断它需要的是：
- **图片附件**（证书、合同、截图等扫描件）
- **文字内容**（公司简介、方案正文、财务数据等）
- **混合**（先填文字再插图片）
- **builder 已覆盖**（封面、投标函等有专用 builder 的）
- **无需素材**（格式性 section，如目录页）

## 2. 检索策略映射表

基于素材库能力图谱，为每类素材选择**最精确的检索路径**：

| section 需要的 | 检索策略 | 不要做的 |
|---------------|---------|---------|
| 营业执照 | 读 `company_license.md` 取标准推荐图；batch_search 时必须指定 `sub_category: "总公司"` 或 `exclude_sub_category: "分公司"` | 不要用关键词"营业执照"全库搜，不要省略 sub_category 导致匹配到分公司执照 |
| 法代/授权代表身份证 | 读 `company_identity.md` 取推荐图，或用证据组取正反面 | 不要搜"身份证"导致跨人混用 |
| 资质证书 | 先读 `company_qualifications_images.md` 确认有哪些证书和推荐图，再按 category=07_资质证书 精确搜索 | 不要全库搜"资质"导致混入其他类别 |
| ISO 认证 | 读 `company_qualifications_images.md` 取结构化信息（编号、有效期），配合 category 过滤搜索 | 不要只搜"ISO"不加类别限制 |
| 信用截图 | 读 `company_credit_images.md` 取标准推荐图，配合 category=10_信用信息截图 | 不要搜"信用"导致 ISO 证书混入 |
| 纳税证明 | 读 `company_finance_images.md`，配合 category=05_税收证明 | 不要全库搜"纳税信用" |
| 社保证明 | 区分单位社保和个人社保，按 subject-name 过滤 | 不要搜"社保"不区分人员 |
| 团队成员证书 | **优先用 `search_personnel_cert_registry.py`** 按 cert_type + valid_after 精确检索；降级策略：读 `TEAM_ROSTER.md` 确定人员名单，再逐人按 subject-name 搜索 | 不要一次搜"资格证书"不分人 |
| 业绩合同 | **优先用 `search_contract_registry.py`** 按 service_type + date 精确检索；降级策略：读 `PERFORMANCE_RECORDS.md` 按业绩类别匹配招标需求 | 不要全库搜合同名混淆项目 |
| 从业年限证明 | 读 `company_qualifications_images.md` 的「4.5 从业年限证明」章节，从 `07_资质证书/从业年限证明/` 取专用证明材料，按文件名前缀区分房产土地类和资产类 | 不要用 `08_业绩案例` 的合同图片充当从业年限证明——业绩合同是业绩评分(S2)的素材，从业年限有独立的证明文件 |
| 财务报告 | 按年份从 `04_财务报告/` 对应子目录取，默认用"已调整"版 | 不要混合年份 |
| 公司简介 | 从 `company_profile.md` 或 `company_introduction.md` 取文字 | 不要用图片搜索找文字素材 |
| 制度文件 | 从 `13_公司制度文件/` 按子类别取 | — |
| 投标保证金及银行材料 | 从 `14_投标保证金及银行材料/` 取 | — |

## 3. 搜索结果验证清单

对每次搜索结果，Claude 必须验证：

**必查项：**
- [ ] 返回的素材的 `category` 与期望类别一致？（不一致则丢弃）
- [ ] 返回的素材的 `subject_name` 与期望人员一致？（人员类素材必查）
- [ ] 素材路径指向的文件实际存在？
- [ ] 同一张图没有被分配到多个不相关的 section？

**资质类额外检查：**
- [ ] `structured_fields.valid_to` 的有效期覆盖投标截止日？
- [ ] `structured_fields.field_status` 是 `confirmed` 而非 `needs_review`？

**业绩类额外检查：**
- [ ] 业绩类型与招标要求的"类似项目"匹配？
- [ ] 业绩数量不超过评分规则的上限？
- [ ] 同一项目的合同页没有混入其他项目的？

**业绩合同 registry 检索（contract_registry.jsonl）：**

```bash
# 按标准化服务类型 + 银行分类 + 时间范围精确搜索，附带图片路径
python search_contract_registry.py --manifest <manifest> \
  --bank-category "六大行" \
  --bank-level "总行级,省分行级" \
  --standard-service-type "房地产评估服务" \
  --date-from <截止日-3年> \
  --confirmed-only \
  --with-images \
  --sort-by date_desc

# 降级：用原始 service_type 子串匹配（标准化字段搜不到时）
python search_contract_registry.py --manifest <manifest> --service-type <评估类型> --date-from <截止日-3年> --confirmed-only
```

- 优先用 `--standard-service-type` 精确匹配（枚举值：房地产评估服务/土地评估服务/资产评估服务/数据信息服务/咨询服务/综合评估服务）
- 用 `--bank-category` 按银行分类过滤（六大行/股份制银行/农商行/城商行/其他银行/非银行）
- 用 `--bank-level` 按银行层级过滤（总行级/省分行级/地市行级，逗号分隔多值）
- 按 `contract_date` 筛选时间范围
- 用 `--with-images` 直接获取合同图片绝对路径，不需要二次搜索 image_registry
- 优先级：六大行 > 股份制银行 > 农商行

**人员证书 registry 检索（personnel_cert_registry.jsonl）：**

```bash
# 搜索指定类型证书 + 有效期覆盖投标截止日
python search_personnel_cert_registry.py --manifest <manifest> --cert-type <证书类型> --valid-after <投标截止日> --confirmed-only
```

- 按 `cert_type` 匹配招标文件团队要求的资质名称
- 按 `valid_to` 验证有效期覆盖投标截止日
- `is_association_screenshot=false` 的记录用于证书附件
- `is_association_screenshot=true` 的记录用于佐证材料

**搜索失败处理：**
- 主策略搜不到 → 尝试降级策略（如从主题分册降级到全量搜索 + category 过滤）
- 降级也搜不到 → 标记该 section 为 `"status": "missing"` + `"note": "素材库中未找到XXX"`
- **绝对不要用不相关的素材凑数**

## 4. 全局素材分配表

Claude 在匹配过程中维护一张**全局分配表**，防止重复和混乱：

```json
{
  "allocation_table": [
    {
      "image_path": "素材库/01_营业执照/营业执照_法人.jpeg",
      "assigned_to_sections": ["section-资质证明"],
      "purpose": "营业执照附件"
    }
  ]
}
```

**分配规则：**
- 同一张图可以出现在有明确关联的多个 section（如营业执照可能在资质证明和附件中各需一份）
- 同一张图**不能**出现在无关的 section（如 ISO 证书不能出现在纳税信用字段）
- 发现冲突时，优先分配给评分权重更高的 section

## 5. 输出格式

匹配完成后输出三个文件：

**material_selection.json** — AI 的素材选择决策（`batch_search_for_bid.py` 的输入）：

```json
{
  "parse_run_id": "xxx",
  "attachments": {
    "company_license": {},
    "qualification_certificate_pages": {"keywords": ["房地产估价", "土地评估"]},
    "team_cert_pages": {"persons": ["张三", "张三"]},
    "performance_contract_pages": {"cases": ["交行湖北省分行合作协议书"]},
    "bid_bond_deposit_receipt": {"skip": true, "reason": "需人工补充"}
  },
  "service_team": { "roster": [...] },
  "performance_cases": { "cat1": [...] }
}
```

**规则：每个 attachment 值必须是 dict。** 空 `{}` 表示用脚本内置默认策略。AI 不需要判断输出类型（str/list/dict），脚本根据 `FIELD_SPEC` 映射表自动决定。详见 [`pipeline_data_contracts.md`](pipeline_data_contracts.md) K 节。

然后运行 `batch_search_for_bid.py` 生成：

**materials.json** — 脚本检索后的素材清单（格式由脚本保证正确）：

```json
{
  "parse_run_id": "xxx",
  "attachments": {
    "company_license": "<素材库绝对路径>/01_营业执照/营业执照_法人.jpeg",
    "qualification_certificate_pages": ["<绝对路径>/资质1.png", "..."],
    "team_cert_pages": {"张三": ["<绝对路径>/证书1.png", "..."]},
    ...
  },
  "service_team": { ... },
  "performance_cases": { ... },
  "validation_summary": { ... }
}
```

**search_config.json** — section 到素材的映射（AI 直接产出）：

```json
{
  "parse_run_id": "xxx",
  "section_material_mapping": [
    {"section_id": "section-1337", "material_field": "company_license", "mode": "evidence_attach"}
  ]
}
```

`section_material_mapping` 必须是 **list[dict]**（不是 dict）。

## 6. Builder 内置图片插入的 section 不能配置 evidence_attach

以下 builder 自身会根据模板段落文本精确定位并插入图片。如果在 `search_config.section_material_mapping` 中为这些 section 配置了 `material_fields`，管道会额外生成 evidence_attach override，导致图片重复插入或位置错误。

| doc_type | builder | 内置行为 | section_material_mapping |
|----------|---------|---------|--------------------------|
| `attachment_placeholder` | AttachmentPlaceholderBuilder | 按 section 标题匹配图片，插入到"注"之后 | `material_fields` 留空 |
| `authorization_letter` | AuthorizationLetterBuilder | 按"法定代表人身份证复印件"等标题分别插入 | `material_fields` 留空 |

正确做法：在 `materials.json` 的 `attachments` 中提供素材路径（builder 从 context 读取），但 `section_material_mapping` 中这些 section 的 `material_fields` 留空。

**禁止示例（错误）：**
```json
{"section_id": "section-1357", "material_fields": ["legal_representative_id_front", "authorized_representative_id_front"], "mode": "evidence_attach"}
```
↑ `authorization_letter` 的 section 绝对不能出现在 `section_material_mapping` 中。否则管道会在 preferred_anchor（通常是"注："后的空行）额外插入身份证图片，与 builder 在正确位置（"法定代表人身份证复印件"/"授权代理人身份证复印件"标题处）的插入重复，导致图片出现两次且位置错误。

**正确做法：** 该 section 不在 `section_material_mapping` 中出现。身份证图片路径写入 `materials.json` 的 `attachments` 字段（`legal_representative_id_front`/`legal_representative_id_back`/`authorized_representative_id_front`/`authorized_representative_id_back`），`AuthorizationLetterBuilder` 自动从 context 读取并插入到正确位置。

## 7. 拆分 agent 执行素材匹配时的格式约束

如果将素材匹配拆分为多个并行 agent 执行，每个 agent 的 prompt 中需要包含 `builder_reference.md` 中对应字段的完整 JSON 示例（不能只给描述），否则 agent 会按自己的理解输出不同格式，导致需要二次重构。具体要求：

- service_team agent：prompt 中贴入 `service_team` 的完整 JSON 示例（含 roster、table_index、column_mapping）
- performance_cases agent：prompt 中贴入 `performance_cases` 的完整 JSON 示例（含 cat1/cat2、field_mapping）
- attachments agent：明确说明 `material_selection.json` 中每个 attachment 值必须是 dict（空 `{}` 或含过滤参数），脚本根据 FIELD_SPEC 决定输出类型

## 8. batch_search_for_bid.py 使用注意事项

`batch_search_for_bid.py` 通过 `material_selection.json` 驱动批量检索。以下场景容易出错，必须在 selection spec 中显式防护：

### 8.1 总公司 vs 分公司素材区分

素材库中同一 category 下可能同时存在总公司和分公司的素材（如营业执照、开户许可证等）。如果不加限制，检索结果可能匹配到分公司素材。

**必须做的：**
- 营业执照：FIELD_SPEC 已内置 `"sub_category": "总公司", "exclude_sub_category": "分公司"`，写 `{}` 即可
- 如需覆盖默认策略，在 dict 中显式指定过滤参数

**material_selection.json 示例：**
```json
{
  "attachments": {
    "company_license": {},
    "company_license（如需自定义）": {
      "sub_category": "总公司",
      "keywords": ["法人"]
    }
  }
}
```

### 8.2 keywords 必须是列表

`keywords` 和 `exclude_keywords` 字段必须是列表类型。虽然脚本已做了字符串自动转列表的兼容处理，但为避免歧义，编写 selection spec 时始终使用列表格式：

```json
"keywords": ["营业执照", "法人"]     // 正确
"keywords": "营业执照"               // 可用但不推荐
```
