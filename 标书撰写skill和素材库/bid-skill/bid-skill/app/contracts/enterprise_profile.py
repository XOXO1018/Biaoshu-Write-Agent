from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class EnterpriseBasicInfo:
    """企业基本信息，从素材库 00_公司核心信息/ 加载。"""
    company_name: str | None = None                # 公司全称
    legal_representative: str | None = None        # 法定代表人姓名
    unified_social_credit_code: str | None = None  # 统一社会信用代码
    address: str | None = None                     # 注册地址
    phone: str | None = None                       # 联系电话
    email: str | None = None                       # 联系邮箱
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class QualificationRecord:
    """资质证书记录。"""
    name: str                                      # 资质名称（如"资产评估资质"）
    number: str | None = None                      # 证书编号
    valid_until: str | None = None                 # 有效期至
    issuing_authority: str | None = None           # 发证机关
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class PersonnelRecord:
    """团队人员记录。"""
    name: str                                      # 姓名
    role: str | None = None                        # 角色/职位
    certificate_name: str | None = None            # 持有证书名称
    certificate_number: str | None = None          # 证书编号
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class EnterpriseProfile:
    """企业完整画像，贯穿整个管道。"""
    basic: EnterpriseBasicInfo = field(default_factory=EnterpriseBasicInfo)
    qualifications: list[QualificationRecord] = field(default_factory=list)  # 资质证书列表
    personnel: list[PersonnelRecord] = field(default_factory=list)           # 团队人员列表
    performances: list[dict[str, Any]] = field(default_factory=list)         # 业绩案例列表
    finance: dict[str, Any] = field(default_factory=dict)                    # 财务数据
    contacts: dict[str, Any] = field(default_factory=dict)                   # 联系人信息（嵌套 dict）
    metadata: dict[str, Any] = field(default_factory=dict)
