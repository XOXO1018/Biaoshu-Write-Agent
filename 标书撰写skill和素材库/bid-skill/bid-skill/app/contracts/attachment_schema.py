"""附件素材标准 Schema 定义

定义 enterprise_profile.attachments 的标准键名规范，确保：
1. MaterialLibraryProfileLoader 输出的键名稳定
2. materials.json 使用相同的键名
3. 跨平台（Claude/其他模型）使用时键名一致

设计原则：
- 键名使用英文下划线命名（snake_case）
- 语义清晰，见名知意
- 分类明确（证件类、资质类、财务类、业绩类、团队类）
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AttachmentField:
    """附件字段定义"""
    key: str  # 标准键名
    display_name: str  # 中文显示名
    category: str  # 分类：license/id_card/qualification/financial/performance/team/other
    value_type: str  # 值类型：single_image/image_list/dict_of_lists/structured
    required: bool = False  # 是否必需
    description: str = ""  # 字段说明
    example: str | list[str] | dict | None = None  # 示例值


# ============================================================
# 标准 Attachment Schema 定义
# ============================================================

STANDARD_ATTACHMENT_SCHEMA: list[AttachmentField] = [
    # ── 证照类 ──
    AttachmentField(
        key="company_license",
        display_name="营业执照",
        category="license",
        value_type="single_image",
        required=True,
        description="企业营业执照扫描件（含法人）",
        example="D:/素材库/01_营业执照/营业执照_法人.jpeg",
    ),

    # ── 法定代表人证件 ──
    AttachmentField(
        key="legal_representative_id_front",
        display_name="法定代表人身份证正面",
        category="id_card",
        value_type="single_image",
        required=True,
        example="D:/素材库/02_法定代表人证件/法定代表人_身份证_正面.png",
    ),
    AttachmentField(
        key="legal_representative_id_back",
        display_name="法定代表人身份证反面",
        category="id_card",
        value_type="single_image",
        required=True,
        example="D:/素材库/02_法定代表人证件/法定代表人_身份证_反面.png",
    ),

    # ── 授权代表证件 ──
    AttachmentField(
        key="authorized_representative_id_front",
        display_name="授权代表身份证正面",
        category="id_card",
        value_type="single_image",
        required=True,
        example="D:/素材库/03_授权代表证件/授权代表_身份证_正面.png",
    ),
    AttachmentField(
        key="authorized_representative_id_back",
        display_name="授权代表身份证反面",
        category="id_card",
        value_type="single_image",
        required=True,
        example="D:/素材库/03_授权代表证件/授权代表_身份证_反面.png",
    ),
    AttachmentField(
        key="authorized_representative_signature",
        display_name="授权代表签字样本",
        category="id_card",
        value_type="single_image",
        required=False,
        example="D:/素材库/03_授权代表证件/授权代表_授权签字_01.png",
    ),
    AttachmentField(
        key="authorized_representative_social_security_pages",
        display_name="授权代表社保缴纳证明",
        category="id_card",
        value_type="image_list",
        required=False,
        description="近3-6个月社保缴纳记录截图",
        example=["D:/素材库/03_授权代表证件/授权代表_社保_2024年10月.png"],
    ),

    # ── 资质证书 ──
    AttachmentField(
        key="qualification_certificate_pages",
        display_name="资质证书",
        category="qualification",
        value_type="image_list",
        required=True,
        description="房地产估价、土地评估、资产评估等资质证书",
        example=["D:/素材库/07_资质证书/房地产估价/房地产估价机构备案证书.png"],
    ),
    AttachmentField(
        key="iso_certification_pages",
        display_name="ISO认证证书",
        category="qualification",
        value_type="image_list",
        required=False,
        description="ISO9001/14001/45001 认证证书",
        example=["D:/素材库/07_资质证书/ISO认证/ISO9001_质量管理体系认证证书.png"],
    ),
    AttachmentField(
        key="iso_certifications",
        display_name="ISO认证结构化数据",
        category="qualification",
        value_type="structured",
        required=False,
        description="ISO 认证的结构化信息（包含证书图片、查验截图、有效期等）",
        example=[{
            "iso_code": "ISO9001",
            "system_name": "质量管理体系认证",
            "scope": "房地产评估、土地评估、资产评估咨询服务",
            "issuer": "北京中大华远认证中心",
            "valid_to": "2027-03-05",
            "cert_image": "D:/素材库/07_资质证书/ISO认证/ISO9001_证书.png",
            "verify_screenshots": [],
        }],
    ),
    AttachmentField(
        key="years_of_experience_pages",
        display_name="从业年限证明",
        category="qualification",
        value_type="image_list",
        required=False,
        description="企业从业年限证明材料",
        example=["D:/素材库/07_资质证书/从业年限/房地产估价_从业年限证明.png"],
    ),

    # ── 信用信息 ──
    AttachmentField(
        key="credit_china_screenshot",
        display_name="信用中国查询截图",
        category="qualification",
        value_type="image_list",
        required=False,
        description="信用中国网站查询截图（重大税收违法、政府采购严重违法等）",
        example=["D:/素材库/10_信用信息截图/信用中国_重大税收违法查询_无记录.png"],
    ),
    AttachmentField(
        key="enterprise_credit_screenshot",
        display_name="企业信用公示查询截图",
        category="qualification",
        value_type="image_list",
        required=False,
        description="国家企业信用信息公示系统查询截图（经营异常、严重违法等）",
        example=["D:/素材库/10_信用信息截图/企业信用公示_经营异常名录_无记录.png"],
    ),

    # ── 财务报告 ──
    AttachmentField(
        key="financial_report_2023_pages",
        display_name="2023年财务审计报告",
        category="financial",
        value_type="image_list",
        required=False,
        example=["D:/素材库/04_财务报告/2023年财务审计报告/已调整/2023年财务审计报告_01.png"],
    ),
    AttachmentField(
        key="financial_report_2024_pages",
        display_name="2024年财务审计报告",
        category="financial",
        value_type="image_list",
        required=False,
        example=["D:/素材库/04_财务报告/2024年财务审计报告/已调整/2024年财务审计报告_01.png"],
    ),
    AttachmentField(
        key="tax_credit_pages",
        display_name="税收证明",
        category="financial",
        value_type="image_list",
        required=False,
        description="纳税信用等级证明、完税证明等",
        example=["D:/素材库/05_税收证明/纳税信用等级证明_A级.png"],
    ),

    # ── 银行账户 ──
    AttachmentField(
        key="bank_account_info",
        display_name="基本存款账户信息",
        category="financial",
        value_type="single_image",
        required=False,
        example="D:/素材库/06_银行账户/基本存款账户信息.png",
    ),
    AttachmentField(
        key="bank_account_permit",
        display_name="开户许可证",
        category="financial",
        value_type="single_image",
        required=False,
        example="D:/素材库/06_银行账户/开户许可证.png",
    ),
    AttachmentField(
        key="bid_bond_deposit_receipt",
        display_name="投标保证金缴纳凭证",
        category="financial",
        value_type="single_image",
        required=False,
        description="每次投标金额/收款方不同，需实际转账后人工补充",
        example=None,
    ),

    # ── 业绩合同 ──
    AttachmentField(
        key="performance_contract_pages",
        display_name="业绩合同扫描件",
        category="performance",
        value_type="dict_of_lists",
        required=False,
        description="按业绩案例分组的合同扫描件，key 为案例名称，value 为图片路径列表",
        example={
            "农行新疆分行评估合作协议": [
                "D:/素材库/08_业绩案例/C_省分行_04_农行新疆维吾尔自治区分行评估合作协议/合同_01.png",
            ],
        },
    ),

    # ── 团队证书 ──
    AttachmentField(
        key="team_cert_pages",
        display_name="团队人员证书",
        category="team",
        value_type="dict_of_lists",
        required=False,
        description="按人员姓名分组的证书/简历扫描件，key 为人员姓名，value 为图片路径列表",
        example={
            "张三": [
                "D:/素材库/11_人员简历及证书/张三/房地产估价师证书.png",
                "D:/素材库/11_人员简历及证书/张三/土地估价师证书.png",
            ],
        },
    ),
]


# ============================================================
# Schema 工具函数
# ============================================================

def get_schema_by_key(key: str) -> AttachmentField | None:
    """根据键名获取 schema 定义"""
    for field in STANDARD_ATTACHMENT_SCHEMA:
        if field.key == key:
            return field
    return None


def get_all_keys() -> list[str]:
    """获取所有标准键名"""
    return [field.key for field in STANDARD_ATTACHMENT_SCHEMA]


def get_required_keys() -> list[str]:
    """获取必需字段的键名"""
    return [field.key for field in STANDARD_ATTACHMENT_SCHEMA if field.required]


def get_keys_by_category(category: str) -> list[str]:
    """按分类获取键名"""
    return [field.key for field in STANDARD_ATTACHMENT_SCHEMA if field.category == category]


def validate_attachments(attachments: dict[str, Any]) -> dict[str, Any]:
    """验证 attachments 字典是否符合 schema

    返回：
    {
        "valid": bool,
        "missing_required": list[str],  # 缺失的必需字段
        "unknown_keys": list[str],      # 未定义的键名
        "type_errors": list[dict],      # 类型错误
    }
    """
    result = {
        "valid": True,
        "missing_required": [],
        "unknown_keys": [],
        "type_errors": [],
    }

    # 检查必需字段
    required_keys = get_required_keys()
    for key in required_keys:
        if key not in attachments or not attachments[key]:
            result["missing_required"].append(key)
            result["valid"] = False

    # 检查未知键名
    all_keys = get_all_keys()
    for key in attachments:
        if key not in all_keys:
            result["unknown_keys"].append(key)

    # 检查类型
    for key, value in attachments.items():
        schema = get_schema_by_key(key)
        if not schema:
            continue

        if schema.value_type == "single_image":
            if value and not isinstance(value, str):
                result["type_errors"].append({
                    "key": key,
                    "expected": "str (单个图片路径)",
                    "actual": type(value).__name__,
                })
                result["valid"] = False
        elif schema.value_type == "image_list":
            if value and not isinstance(value, list):
                result["type_errors"].append({
                    "key": key,
                    "expected": "list[str] (图片路径列表)",
                    "actual": type(value).__name__,
                })
                result["valid"] = False
        elif schema.value_type == "dict_of_lists":
            if value and not isinstance(value, dict):
                result["type_errors"].append({
                    "key": key,
                    "expected": "dict[str, list[str]] (分组的图片路径)",
                    "actual": type(value).__name__,
                })
                result["valid"] = False

    return result


def normalize_attachments(attachments: dict[str, Any]) -> dict[str, Any]:
    """规范化 attachments 字典

    - 移除未定义的键名
    - 将 None 值转为空字符串或空列表
    - 确保类型正确
    """
    normalized = {}
    all_keys = get_all_keys()

    for key in all_keys:
        if key not in attachments:
            continue

        value = attachments[key]
        schema = get_schema_by_key(key)
        if not schema:
            continue

        # 处理 None 值
        if value is None:
            if schema.value_type == "single_image":
                normalized[key] = ""
            elif schema.value_type in ("image_list", "structured"):
                normalized[key] = []
            elif schema.value_type == "dict_of_lists":
                normalized[key] = {}
            continue

        # 类型转换
        if schema.value_type == "single_image":
            normalized[key] = str(value) if value else ""
        elif schema.value_type == "image_list":
            if isinstance(value, list):
                normalized[key] = [str(p) for p in value if p]
            else:
                normalized[key] = [str(value)] if value else []
        elif schema.value_type == "dict_of_lists":
            if isinstance(value, dict):
                normalized[key] = {k: [str(p) for p in v] if isinstance(v, list) else [str(v)] for k, v in value.items()}
            else:
                normalized[key] = {}
        elif schema.value_type == "structured":
            normalized[key] = value  # 结构化数据保持原样

    return normalized


def generate_schema_doc() -> str:
    """生成 schema 文档（Markdown 格式）"""
    lines = ["# 附件素材标准 Schema", "", "## 字段列表", ""]

    categories = {}
    for field in STANDARD_ATTACHMENT_SCHEMA:
        categories.setdefault(field.category, []).append(field)

    category_names = {
        "license": "证照类",
        "id_card": "证件类",
        "qualification": "资质类",
        "financial": "财务类",
        "performance": "业绩类",
        "team": "团队类",
        "other": "其他",
    }

    for cat, cat_name in category_names.items():
        if cat not in categories:
            continue
        lines.append(f"### {cat_name}")
        lines.append("")
        lines.append("| 键名 | 显示名 | 类型 | 必需 | 说明 |")
        lines.append("|------|--------|------|------|------|")

        for field in categories[cat]:
            required_mark = "✓" if field.required else ""
            lines.append(f"| `{field.key}` | {field.display_name} | {field.value_type} | {required_mark} | {field.description} |")

        lines.append("")

    return "\n".join(lines)
