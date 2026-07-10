# 附件素材标准 Schema 使用指南

## 问题背景

在标书撰写系统中，`enterprise_profile.attachments` 字段用于存储企业的各类附件素材路径。之前存在以下问题：

1. **键名不一致**：`MaterialLibraryProfileLoader` 输出的键名与 Claude 手动构造的 `materials.json` 键名不一致
2. **跨平台不稳定**：切换到其他 LLM 平台时，键名容易出错
3. **缺乏验证**：无法自动检查 attachments 是否完整、类型是否正确

## 解决方案

定义标准 Schema（`app/contracts/attachment_schema.py`），确保：

- **键名统一**：所有组件使用相同的标准键名
- **类型明确**：每个字段的值类型清晰定义（单图片/图片列表/分组图片/结构化数据）
- **可验证**：提供验证工具检查数据完整性

## 标准字段列表

### 证照类

| 键名 | 显示名 | 类型 | 必需 | 说明 |
|------|--------|------|------|------|
| `company_license` | 营业执照 | single_image | ✓ | 企业营业执照扫描件（含法人） |

### 证件类

| 键名 | 显示名 | 类型 | 必需 | 说明 |
|------|--------|------|------|------|
| `legal_representative_id_front` | 法定代表人身份证正面 | single_image | ✓ | |
| `legal_representative_id_back` | 法定代表人身份证反面 | single_image | ✓ | |
| `authorized_representative_id_front` | 授权代表身份证正面 | single_image | ✓ | |
| `authorized_representative_id_back` | 授权代表身份证反面 | single_image | ✓ | |
| `authorized_representative_signature` | 授权代表签字样本 | single_image | | |
| `authorized_representative_social_security_pages` | 授权代表社保缴纳证明 | image_list | | 近3-6个月社保缴纳记录截图 |

### 资质类

| 键名 | 显示名 | 类型 | 必需 | 说明 |
|------|--------|------|------|------|
| `qualification_certificate_pages` | 资质证书 | image_list | ✓ | 房地产估价、土地评估、资产评估等资质证书 |
| `iso_certification_pages` | ISO认证证书 | image_list | | ISO9001/14001/45001 认证证书 |
| `iso_certifications` | ISO认证结构化数据 | structured | | ISO 认证的结构化信息（包含证书图片、查验截图、有效期等） |
| `years_of_experience_pages` | 从业年限证明 | image_list | | 企业从业年限证明材料 |
| `credit_china_screenshot` | 信用中国查询截图 | image_list | | 信用中国网站查询截图（重大税收违法、政府采购严重违法等） |
| `enterprise_credit_screenshot` | 企业信用公示查询截图 | image_list | | 国家企业信用信息公示系统查询截图（经营异常、严重违法等） |

### 财务类

| 键名 | 显示名 | 类型 | 必需 | 说明 |
|------|--------|------|------|------|
| `financial_report_2023_pages` | 2023年财务审计报告 | image_list | | |
| `financial_report_2024_pages` | 2024年财务审计报告 | image_list | | |
| `tax_credit_pages` | 税收证明 | image_list | | 纳税信用等级证明、完税证明等 |
| `bank_account_info` | 基本存款账户信息 | single_image | | |
| `bank_account_permit` | 开户许可证 | single_image | | |
| `bid_bond_deposit_receipt` | 投标保证金缴纳凭证 | single_image | | 每次投标金额/收款方不同，需实际转账后人工补充 |

### 业绩类

| 键名 | 显示名 | 类型 | 必需 | 说明 |
|------|--------|------|------|------|
| `performance_contract_pages` | 业绩合同扫描件 | dict_of_lists | | 按业绩案例分组的合同扫描件，key 为案例名称，value 为图片路径列表 |

### 团队类

| 键名 | 显示名 | 类型 | 必需 | 说明 |
|------|--------|------|------|------|
| `team_cert_pages` | 团队人员证书 | dict_of_lists | | 按人员姓名分组的证书/简历扫描件，key 为人员姓名，value 为图片路径列表 |

## 值类型说明

- **single_image**: 单个图片路径（字符串）
  ```json
  "company_license": "D:/素材库/01_营业执照/营业执照_法人.jpeg"
  ```

- **image_list**: 图片路径列表
  ```json
  "qualification_certificate_pages": [
    "D:/素材库/07_资质证书/房地产估价/证书1.png",
    "D:/素材库/07_资质证书/土地评估/证书2.png"
  ]
  ```

- **dict_of_lists**: 分组的图片路径（按案例/人员分组）
  ```json
  "team_cert_pages": {
    "张三": [
      "D:/素材库/11_人员简历及证书/张三/房地产估价师证书.png",
      "D:/素材库/11_人员简历及证书/张三/土地估价师证书.png"
    ],
    "李四": [
      "D:/素材库/11_人员简历及证书/李四/房地产估价师证书.png"
    ]
  }
  ```

- **structured**: 结构化数据（复杂对象）
  ```json
  "iso_certifications": [
    {
      "iso_code": "ISO9001",
      "system_name": "质量管理体系认证",
      "scope": "房地产评估、土地评估、资产评估咨询服务",
      "issuer": "北京中大华远认证中心",
      "valid_to": "2027-03-05",
      "cert_image": "D:/素材库/07_资质证书/ISO认证/ISO9001_证书.png",
      "verify_screenshots": []
    }
  ]
  ```

## 使用方式

### 1. MaterialLibraryProfileLoader 自动输出

`MaterialLibraryProfileLoader.load()` 已更新为自动输出符合 schema 的 attachments：

```python
from app.generation.material_library_profile_loader import MaterialLibraryProfileLoader

loader = MaterialLibraryProfileLoader()
profile = loader.load()

# profile["attachments"] 已经符合标准 schema
attachments = profile["attachments"]
```

### 2. Claude 手动构造 materials.json

当 Claude 需要手动构造 `materials.json` 时，**必须使用标准键名**：

```json
{
  "attachments": {
    "company_license": "D:/素材库/01_营业执照/营业执照_法人.jpeg",
    "legal_representative_id_front": "D:/素材库/02_法定代表人证件/张三_身份证_正面.png",
    "legal_representative_id_back": "D:/素材库/02_法定代表人证件/张三_身份证_反面.png",
    "qualification_certificate_pages": [
      "D:/素材库/07_资质证书/房地产估价/证书1.png"
    ]
  }
}
```

### 3. 验证 attachments

使用验证脚本检查 materials.json 是否符合 schema：

```bash
# 验证 materials.json
python scripts/validate_attachment_schema.py output/materials.json

# 验证 instruction.json 中的 enterprise_profile.attachments
python scripts/validate_attachment_schema.py output/instruction.json --from-instruction

# 规范化并输出
python scripts/validate_attachment_schema.py output/materials.json --normalize --output output/materials_normalized.json
```

### 4. 在代码中验证和规范化

```python
from app.contracts.attachment_schema import validate_attachments, normalize_attachments

# 验证
validation_result = validate_attachments(attachments)
if not validation_result["valid"]:
    print("缺失的必需字段:", validation_result["missing_required"])
    print("未定义的键名:", validation_result["unknown_keys"])
    print("类型错误:", validation_result["type_errors"])

# 规范化（移除未定义的键名，确保类型正确）
normalized = normalize_attachments(attachments)
```

## 跨平台使用

当切换到其他 LLM 平台（如 Gemini、GPT）时：

1. **提供 schema 文档**：将 `attachment_schema.py` 或本文档提供给 LLM
2. **明确要求使用标准键名**：在 prompt 中强调必须使用 schema 定义的键名
3. **验证输出**：使用 `validate_attachment_schema.py` 验证 LLM 输出的 materials.json

示例 prompt：

```
请根据素材库内容构造 materials.json，必须使用以下标准键名：
- company_license（营业执照）
- legal_representative_id_front（法定代表人身份证正面）
- legal_representative_id_back（法定代表人身份证反面）
...

完整键名列表见 attachment_schema.py 的 STANDARD_ATTACHMENT_SCHEMA。
```

## 常见问题

### Q1: 为什么需要标准 schema？

**A**: 防止键名不一致导致的数据丢失。例如：
- MaterialLibraryProfileLoader 输出 `authorized_representative_social_security_pages`
- Claude 手动构造时写成 `auth_rep_social_security`
- 结果：builder 找不到社保证明，导致填充失败

### Q2: 如果素材库中某个附件不存在怎么办？

**A**: 
- `MaterialLibraryProfileLoader` 会将不存在的附件设为空字符串或空列表
- `normalize_attachments()` 会自动处理 None 值
- 验证脚本会报告缺失的**必需字段**，但不会报告缺失的可选字段

### Q3: 如何添加新的附件字段？

**A**: 在 `attachment_schema.py` 的 `STANDARD_ATTACHMENT_SCHEMA` 中添加新的 `AttachmentField`：

```python
AttachmentField(
    key="new_field_name",
    display_name="新字段显示名",
    category="qualification",  # 选择合适的分类
    value_type="single_image",  # 或 image_list/dict_of_lists/structured
    required=False,
    description="字段说明",
    example="示例值",
)
```

然后更新 `MaterialLibraryProfileLoader.load()` 中的 `raw_attachments` 字典。

## 总结

通过标准 Schema：

✓ **键名统一**：MaterialLibraryProfileLoader 和 materials.json 使用相同键名  
✓ **类型明确**：每个字段的值类型清晰定义  
✓ **可验证**：自动检查数据完整性和类型正确性  
✓ **跨平台稳定**：切换 LLM 平台时键名保持一致  
✓ **易于维护**：新增字段只需修改 schema 定义
