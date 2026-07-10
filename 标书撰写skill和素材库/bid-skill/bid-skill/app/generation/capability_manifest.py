"""Capability Manifest 生成模块

从 doc_type_registry.py 的 _ROUTES 和各 Builder 类的元数据自动生成
capability_manifest.json，用于 Plan Agent 的 DocType 匹配。
"""

from __future__ import annotations

import importlib
import json
import re
from pathlib import Path
from typing import Any


# DocType 分类映射
DOC_TYPE_CATEGORIES: dict[str, str] = {
    # 封面与函件类
    "bid_cover": "cover_letters",
    "letter_of_bid": "cover_letters",
    "authorization_letter": "cover_letters",
    "commitment_letter": "cover_letters",
    "integrity_commitment": "cover_letters",
    "bid_bond_refund_account": "cover_letters",
    # 基础资质类
    "qualification_certificate": "basic_qualifications",
    "management_certification": "basic_qualifications",
    "enterprise_credit": "basic_qualifications",
    "years_of_experience": "basic_qualifications",
    "financial_report": "basic_qualifications",
    "related_party_disclosure": "basic_qualifications",
    # 核心内容类
    "service_team": "core_content",
    "performance_cases": "core_content",
    "service_plan": "core_content",
    "bidder_introduction": "core_content",
    "local_service": "core_content",
    "confidentiality_measures": "core_content",
    "consulting_service": "core_content",
    "customer_satisfaction": "core_content",
    # 偏离表类
    "tech_deviation_table": "deviation_tables",
    "contract_deviation_table": "deviation_tables",
    "p2p_response": "deviation_tables",
    "requirement_response_table": "deviation_tables",
    # 报价类
    "pricing_table": "pricing",
    "bid_summary_table": "pricing",
    # 其他
    "attachment_placeholder": "other",
    "review_index": "other",
    "fallback_anchor_fill": "other",
}

# 分类中文名
CATEGORY_NAMES: dict[str, str] = {
    "cover_letters": "封面与函件类",
    "basic_qualifications": "基础资质类",
    "core_content": "核心内容类",
    "deviation_tables": "偏离表类",
    "pricing": "报价类",
    "other": "其他",
}


def _extract_class_docstring(import_path: str) -> str | None:
    """从 Builder 类中提取 docstring。"""
    if not import_path:
        return None
    try:
        module_name, class_name = import_path.split(":", 1)
        module = importlib.import_module(module_name)
        cls = getattr(module, class_name)
        return cls.__doc__ or None
    except (ImportError, AttributeError):
        return None


def _extract_required_fields(import_path: str) -> list[str]:
    """从 Builder 类中提取 required_fields。"""
    if not import_path:
        return []
    try:
        module_name, class_name = import_path.split(":", 1)
        module = importlib.import_module(module_name)
        cls = getattr(module, class_name)
        # 创建临时实例获取 required_fields
        instance = cls()
        return list(getattr(instance, "required_fields", []))
    except (ImportError, AttributeError):
        return []


def _extract_optional_fields(import_path: str) -> list[str]:
    """从 Builder 类中提取 optional_fields。"""
    if not import_path:
        return []
    try:
        module_name, class_name = import_path.split(":", 1)
        module = importlib.import_module(module_name)
        cls = getattr(module, class_name)
        instance = cls()
        return list(getattr(instance, "optional_fields", []))
    except (ImportError, AttributeError):
        return []


def _generate_display_name(doc_type: str) -> str:
    """从 doc_type 生成中文显示名。"""
    # 特殊映射
    special_names = {
        "letter_of_bid": "投标函",
        "authorization_letter": "法定代表人授权书",
        "commitment_letter": "承诺函",
        "bid_bond_refund_account": "投标保证金退款账户",
        "attachment_placeholder": "附件占位符",
        "bid_summary_table": "投标报价汇总表",
        "bid_cover": "投标文件封面",
        "integrity_commitment": "诚信承诺书",
        "related_party_disclosure": "关联方披露",
        "qualification_certificate": "资质证书",
        "management_certification": "管理体系认证",
        "enterprise_credit": "企业信用",
        "years_of_experience": "从业年限",
        "financial_report": "财务报告",
        "bidder_introduction": "投标人介绍",
        "service_team": "服务团队",
        "performance_cases": "业绩案例",
        "service_plan": "服务方案",
        "tech_deviation_table": "技术偏离表",
        "contract_deviation_table": "合同偏离表",
        "local_service": "本地化服务",
        "p2p_response": "逐条响应",
        "requirement_response_table": "需求响应表",
        "confidentiality_measures": "保密措施",
        "consulting_service": "咨询服务",
        "pricing_table": "报价表",
        "review_index": "评审索引",
        "customer_satisfaction": "客户满意度",
        "fallback_anchor_fill": "锚点填充回退",
    }
    return special_names.get(doc_type, doc_type.replace("_", " ").title())


def _generate_description(doc_type: str, docstring: str | None) -> str:
    """生成 DocType 描述。

    优先级：增强默认描述 > Builder docstring > 简单默认描述。
    增强描述必须足够详细以帮助 LLM 区分相似 DocType。
    """
    # 增强默认描述 — 包含详细的用途说明和与相似 DocType 的区分要点
    enhanced_descriptions = {
        "letter_of_bid": "投标函：声明投标报价总价、工期承诺、质量标准等核心商务条款的正式函件。通常位于投标文件最前面，由法定代表人或授权代表签署。区别于承诺函：投标函侧重报价和工期，承诺函侧重真实性保证",
        "authorization_letter": "法定代表人授权委托书：法定代表人授权他人代表公司签署投标文件、参与开标等事宜的正式授权文件。需附法定代表人和被授权人身份证复印件",
        "commitment_letter": "投标承诺函：承诺投标文件真实有效、遵守招标规则、不围标串标等的综合承诺函。区别于投标函：承诺函不做价格声明，区别于诚信承诺书：承诺函是综合承诺，诚信承诺书专门针对诚信问题",
        "bid_bond_refund_account": "投标保证金退款账户信息：填写公司基本存款账户信息（开户行、账号等），以便招标方在中标结束后退还投标保证金",
        "attachment_placeholder": "附件占位符：管理需要在指定位置插入的附件材料（如营业执照副本复印件、身份证复印件、保证金凭证等）。不生成内容，只指示附件插入位置",
        "bid_summary_table": "投标报价汇总表：汇总各标项/各分项报价的表格。注意：这是汇总表，不是详细报价表（详细报价表用 pricing_table）",
        "bid_cover": "投标文件封面：包含项目名称、招标编号、投标人名称、日期等基本信息的封面页。不涉及具体内容填充。通常是投标文件的第一页",
        "integrity_commitment": "诚信承诺书：专门针对诚信问题的承诺函（无围标串标、无行贿记录、无重大违法记录等）。区别于承诺函（综合承诺）和投标人情况介绍（说明性介绍）。常见关键词：廉洁承诺书、反商业贿赂承诺书",
        "related_party_disclosure": "关联方披露表：披露投标人与其他投标人之间的关联关系、控股关系、管理关系等。适用于招标文件要求说明'单位负责人是否为同一人'或'是否存在控股关系'等情况",
        "qualification_certificate": "投标人资质证书：展示公司持有的行业从业资质证书（如房地产估价机构备案证书、土地评估资质、工程咨询资质等）。注意：区别于管理体系认证（ISO认证、环境管理等），后者用 management_certification",
        "management_certification": "管理体系认证证书：展示公司获得的标准化管理体系认证（如ISO9001质量管理、ISO14001环境管理、ISO45001职业健康安全等）。注意：区别于行业从业资质证书（qualification_certificate）",
        "enterprise_credit": "企业信用信息：展示公司信用状况，包括信用中国截图、政府采购网截图、企业信用评级证书、荣誉证书、纳税信用等级证明等",
        "years_of_experience": "从业年限证明：证明公司从业年限的材料，通常通过营业执照成立日期来证明。适用于招标文件要求'公司成立X年以上'或'从事本行业X年以上'的情况",
        "financial_report": "近三年财务报告：填写公司近三年（或指定年度）的财务审计报告关键数据，包括营业收入、净利润、纳税额等。适用于招标文件要求提供经审计的财务报告的情况",
        "bidder_introduction": "投标人情况介绍：全面介绍公司基本情况，包括公司概况、发展历程、组织架构、业务范围、技术实力、核心竞争优势、主要客户等。区别于诚信承诺书（专门承诺）、关联方披露（专门披露关联关系）",
        "service_team": "服务团队/项目团队：填写拟派项目团队人员信息表，包括姓名、职务、职称、资格证书编号、社保证明等。适用于招标文件要求提供'项目负责人'、'技术负责人'、'项目组成员'等信息。注意：即使只要求1个人（如只要求项目负责人），也使用此DocType。常见关键词：项目负责人、项目经理、技术负责人、拟派人员、服务团队",
        "performance_cases": "类似业绩案例：填写类似项目的业绩案例表格，包括项目名称、委托方、合同金额、完成时间等。可附合同关键页或验收报告扫描件。注意：需区分业绩类型（房产评估/土地评估/银行等），类型不匹配的业绩不得作为类似业绩。常见关键词：类似业绩、同类项目经验、近年完成项目",
        "service_plan": "服务方案/技术方案：针对招标文件的技术要求或服务要求，撰写详细的服务方案或技术方案。需按照评分标准逐条响应，覆盖所有评分维度。区别于 consulting_service（专门咨询方法论）和 local_service（专门本地化/驻场能力）",
        "tech_deviation_table": "技术偏离表：逐条列出招标文件中的技术/服务需求条款，标注投标人是否偏离（完全响应/部分响应/偏离）。每行包含条款编号、招标要求、投标响应、偏离说明。区别于 p2p_response（更详细的逐条实质性应答）",
        "contract_deviation_table": "合同偏离表：逐条列出招标文件中的合同条款，标注投标人是否接受或提出偏离。每行包含条款编号、条款内容、响应情况、偏离说明。适用于招标文件包含合同草案且要求偏离表的情况",
        "local_service": "本地化服务方案：说明投标人在项目所在地的服务能力，包括本地团队配置、驻场人员安排、响应时间承诺等。适用于招标文件要求'在本地设有分支机构'或'承诺驻场服务'的情况",
        "p2p_response": "逐条响应/点对点应答：对招标文件中的每一条技术或服务要求进行逐条详细响应。每条包含条款编号、要求描述、投标人如何满足该要求的详细说明。区别于 tech_deviation_table（只标注是否偏离，不展开详细应答）",
        "requirement_response_table": "需求/商务/技术响应表：对招标文件的综合需求进行逐条响应的通用表格。比 p2p_response 更通用，可用于商务条款、一般性要求等非纯技术类条款的响应",
        "confidentiality_measures": "保密措施方案：说明投标人对项目信息、数据安全的保密措施和管理制度，包括数据保护、人员保密协议、信息安全体系等。适用于涉密项目或招标文件明确要求保密措施的场合",
        "consulting_service": "咨询服务方案：专门说明咨询类服务的方法论、工作流程、质量保证措施和交付物标准。区别于 service_plan（通用方案）和 local_service（专门本地化服务）。适用于以咨询为主要服务内容的招标项目",
        "pricing_table": "详细报价表/分项报价表：列出每项服务的详细报价，包括单价、数量、小计、费用构成明细等。区别于 bid_summary_table（汇总表），pricing_table 是详细的费用明细",
        "review_index": "评审索引表：帮助评标专家快速定位投标文件中各部分内容的索引表。通常位于投标文件开头，注明各评审项（资质、业绩、方案等）对应的页码或章节",
        "customer_satisfaction": "客户满意度/客户评价：展示过往客户对投标人的评价、满意度调查结果、表扬信或获奖证明等。适用于招标文件要求'提供过往客户评价'或'客户满意度证明'的情况",
        "fallback_anchor_fill": "回退策略：当没有专用Builder时，通过段落锚点匹配直接填充内容的兜底方案。不应主动匹配此DocType，仅作为最后手段标记",
    }

    if doc_type in enhanced_descriptions:
        return enhanced_descriptions[doc_type]

    # 回退：尝试从 Builder docstring 提取
    if docstring:
        first_line = docstring.strip().split("\n")[0].strip()
        if first_line and len(first_line) > 30:
            return first_line

    # 最终回退
    return f"{_generate_display_name(doc_type)}相关文档"


def _generate_applicable_scenarios(doc_type: str) -> list[str]:
    """生成适用场景列表。"""
    scenarios = {
        "letter_of_bid": [
            "招标文件要求提交投标函（或称'投标书'、'投标文件'的首页正式声明）",
            "需要在正式函件中声明投标报价总价",
            "需要声明工期承诺或服务期限",
            "需要声明质量标准或服务承诺",
        ],
        "authorization_letter": [
            "招标文件要求提交法定代表人授权委托书",
            "非法定代表人签署投标文件时需要（如授权项目经理或投标专员代为签署）",
            "投标文件中出现签字处非法定代表人亲笔签名的",
        ],
        "commitment_letter": [
            "招标文件要求提交投标承诺函",
            "需要承诺投标文件真实、准确、完整",
            "需要承诺遵守招标程序和相关法律法规",
            "需要承诺中标后按时签订合同",
        ],
        "bid_bond_refund_account": [
            "招标文件要求提供投标保证金退款账户信息",
            "需要填写公司银行基本账户信息",
            "招标文件要求附开户许可证",
        ],
        "attachment_placeholder": [
            "招标文件明确列出需要提交的附件材料清单",
            "需要在投标文件指定位置插入营业执照、身份证等复印件",
            "招标文件附录中列出了附件格式要求",
        ],
        "bid_summary_table": [
            "招标文件要求提交投标报价汇总表（或称'开标一览表'、'报价一览表'）",
            "需要汇总各分项/各标项的报价",
            "投标文件需要包含各分项报价的汇总信息",
        ],
        "bid_cover": [
            "投标文件需要封面",
            "封面需包含项目名称、招标编号、投标人名称、日期等信息",
        ],
        "integrity_commitment": [
            "招标文件要求提交诚信承诺书（或称'廉洁承诺书'、'反商业贿赂承诺书'）",
            "需要承诺近三年无行贿犯罪记录",
            "需要承诺无围标串标行为",
            "需要承诺无重大违法记录",
        ],
        "related_party_disclosure": [
            "招标文件要求披露关联方信息",
            "需要说明是否与其他投标人存在控股/管理关系",
            "需要披露单位负责人是否为同一人",
            "招标文件有'关联企业不得同时投标'条款",
        ],
        "qualification_certificate": [
            "招标文件要求提供特定行业从业资质证书（如房地产估价机构备案证书、土地评估资质、工程咨询资质等）",
            "需要附资质证书复印件或扫描件",
            "需要证明投标人具备开展特定业务的法定资质",
            "区别于管理体系认证（ISO9001等），后者属于 management_certification",
        ],
        "management_certification": [
            "招标文件要求提供ISO9001质量管理体系认证",
            "招标文件要求提供ISO14001环境管理体系认证",
            "招标文件要求提供ISO45001/OHSAS18001职业健康安全管理体系认证",
            "招标文件要求提供其他标准化管理体系认证证书",
            "区别于行业从业资质证书，后者属于 qualification_certificate",
        ],
        "enterprise_credit": [
            "招标文件要求提供企业信用信息",
            "需要附信用中国网站查询截图",
            "需要附中国政府采购网查询截图",
            "招标文件要求提供企业信用评级证书",
            "招标文件要求提供纳税信用等级证明",
        ],
        "years_of_experience": [
            "招标文件要求证明投标人从业年限（如'公司成立X年以上'、'从事本行业X年以上'）",
            "需要通过营业执照成立日期来证明从业年限",
            "评标标准中有从业年限加分项",
        ],
        "financial_report": [
            "招标文件要求提供近三年（或指定年度）财务审计报告",
            "需要提供经审计的财务报表（资产负债表、利润表、现金流量表）",
            "评标标准中有财务状况评分项（如营业收入、净利润等）",
            "需要证明投标人财务稳健、无重大亏损",
        ],
        "bidder_introduction": [
            "招标文件要求介绍投标人基本情况（或称'投标人情况介绍'、'公司简介'、'投标人概况'）",
            "需要介绍公司组织架构、业务范围、技术实力",
            "需要介绍公司发展历程和核心竞争优势",
            "区别于承诺函类文件：这是说明性介绍，不是承诺性声明",
        ],
        "service_team": [
            "招标文件要求提供拟派项目团队人员名单",
            "需要提供项目负责人（或项目经理）的资格证书和简历",
            "需要提供技术负责人的职称证书",
            "需要附人员身份证复印件和社保证明",
            "注意：即使招标文件只要求1个人（如只要求项目负责人），也属于此 DocType",
            "常见关键词：项目负责人、项目经理、技术负责人、拟派人员、服务团队、项目组成员",
        ],
        "performance_cases": [
            "招标文件要求提供类似项目业绩证明",
            "需要填写已完成类似项目的合同信息",
            "需要附合同关键页（封面、金额页、签字页）或验收报告",
            "评标标准中有业绩数量和金额加分项",
            "常见关键词：类似业绩、同类项目经验、近年完成项目、过往业绩",
        ],
        "service_plan": [
            "招标文件要求提交服务方案（或称'技术方案'、'服务实施方案'）",
            "需要针对招标文件中的技术/服务要求逐条响应",
            "需要按照评分标准的评分维度组织方案结构",
            "区别于 consulting_service：服务方案是通用的，咨询服务有专门的方法论",
            "区别于 local_service：服务方案不含专门的本地化驻场内容",
        ],
        "tech_deviation_table": [
            "招标文件要求填写技术偏离表（或称'技术条款响应表'、'技术规格偏离表'）",
            "需要逐条标注对招标文件中技术/服务需求条款的偏离情况",
            "需要使用'完全响应/部分响应/偏离'等标准措辞",
        ],
        "contract_deviation_table": [
            "招标文件要求填写合同偏离表（或称'合同条款偏离表'、'合同条款响应表'）",
            "需要逐条标注对招标文件中合同条款的接受/偏离情况",
            "商务条款（付款方式、违约责任等）的偏离声明",
        ],
        "local_service": [
            "招标文件要求说明本地化服务能力",
            "需要在项目所在地设有分支机构或承诺驻场",
            "需要说明本地响应时间和应急机制",
            "招标文件要求'在当地有固定办公场所'或'不接受外地企业独立投标'",
        ],
        "p2p_response": [
            "招标文件要求逐条响应技术要求（或称'点对点应答'、'技术需求逐条响应'）",
            "需要对招标文件中的每一条技术要求做实质性回应",
            "每条响应包含：条款编号+要求描述+投标人如何满足该要求",
            "区别于 tech_deviation_table：p2p_response 是详细的逐条回应，不是简单的偏离标注",
        ],
        "requirement_response_table": [
            "招标文件要求填写商务条款响应表",
            "招标文件要求填写一般性需求响应表",
            "需要对招标需求进行逐条响应（非纯技术类）",
            "招标文件要求'逐条响应招标文件所有要求'",
        ],
        "confidentiality_measures": [
            "招标文件要求说明保密措施（或称'信息安全方案'、'数据保护方案'）",
            "需要说明对项目相关信息和数据的保密管理制度",
            "涉密项目或政府项目的保密要求",
        ],
        "consulting_service": [
            "招标文件要求提交咨询服务方案",
            "项目内容为咨询类服务（如管理咨询、技术咨询、评估咨询等）",
            "需要说明咨询方法论、工作流程、交付物等",
        ],
        "pricing_table": [
            "招标文件要求提交详细报价表或分项报价明细",
            "需要按服务项目/产品逐项列出单价、数量、总价",
            "投标报价需要提供费用构成明细",
            "区别于 bid_summary_table：pricing_table 是明细表，bid_summary_table 是汇总表",
        ],
        "review_index": [
            "招标文件要求提供评审索引表（或称'评标索引'、'自查表'）",
            "需要注明各项评审指标在投标文件中的对应位置",
            "帮助评标专家快速定位关键信息",
        ],
        "customer_satisfaction": [
            "招标文件要求提供客户评价或满意度证明",
            "需要附过往客户的表扬信或感谢函",
            "招标文件要求'提供至少X份客户评价意见'",
            "需要证明客户对服务质量的认可程度",
        ],
        "fallback_anchor_fill": [
            "以上所有 DocType 都无法匹配的章节",
            "不应主动匹配，仅作为 Plan Agent 无法做决策时的兜底标记",
        ],
    }
    return scenarios.get(doc_type, [f"招标文件要求{_generate_display_name(doc_type)}相关材料"])


def _generate_not_applicable_scenarios(doc_type: str) -> list[str]:
    """生成不适用场景列表。"""
    not_applicable = {
        "service_team": [
            "仅要求提供项目经理一人信息（此时应考虑简化版）",
        ],
        "performance_cases": [
            "招标文件明确不要求业绩证明",
            "新成立公司无业绩时",
        ],
        "service_plan": [
            "招标文件无技术方案要求",
            "仅需提交价格文件的项目",
        ],
        "financial_report": [
            "招标文件无财务报告要求",
            "政府简化采购项目",
        ],
        "qualification_certificate": [
            "招标文件无资质要求",
            "通用类采购项目",
        ],
    }
    return not_applicable.get(doc_type, [])


def _generate_limitations(doc_type: str) -> list[str]:
    """生成能力限制列表。"""
    limitations = {
        "service_team": [
            "不支持动态行数超过模板行数（已通过row_extend解决）",
            "人员头像照片当前不支持",
        ],
        "performance_cases": [
            "业绩表格行数受模板限制",
            "合同图片需通过素材库检索获取",
        ],
        "service_plan": [
            "方案内容依赖LLM生成，质量受Prompt影响",
            "不支持自动插入图表",
        ],
        "pricing_table": [
            "价格计算依赖外部数据",
            "不支持自动汇率转换",
        ],
        "bid_cover": [
            "封面格式受模板限制",
            "不支持自定义Logo插入",
        ],
    }
    return limitations.get(doc_type, [])


def _generate_input_schema_ref(doc_type: str) -> str:
    """生成输入 Schema 引用。"""
    return f"{doc_type}_schema"


def _generate_output_format(doc_type: str, writer_type: str) -> str:
    """生成输出格式描述。"""
    format_map = {
        "paragraph_compose_writer": "段落组合填充",
        "table_form_writer": "表格表单填充",
        "attachment_compose_writer": "附件组合插入",
    }
    base_format = format_map.get(writer_type, "内容填充")
    return f"{base_format} + 渲染指令"


def generate_capability_manifest(
    routes: dict[str, dict[str, str | None]],
    include_fallback: bool = False,
) -> dict[str, Any]:
    """从 doc_type_registry._ROUTES 生成 capability_manifest.json 内容。

    Args:
        routes: doc_type_registry._ROUTES 字典
        include_fallback: 是否包含 fallback_anchor_fill

    Returns:
        capability_manifest 字典
    """
    doc_types = []

    for doc_type, route in routes.items():
        if doc_type == "fallback_anchor_fill" and not include_fallback:
            continue

        builder_path = route.get("builder")
        writer_path = route.get("writer")

        # 提取 Builder 类元数据
        docstring = _extract_class_docstring(builder_path) if builder_path else None
        required_fields = _extract_required_fields(builder_path) if builder_path else []
        optional_fields = _extract_optional_fields(builder_path) if builder_path else []

        # 从 writer_path 提取 writer_type
        writer_type = "paragraph_compose"
        if writer_path:
            if "table_form" in writer_path:
                writer_type = "table_form"
            elif "attachment_compose" in writer_path:
                writer_type = "attachment_compose"

        # 生成各字段
        category = DOC_TYPE_CATEGORIES.get(doc_type, "other")
        display_name = _generate_display_name(doc_type)
        description = _generate_description(doc_type, docstring)

        doc_type_entry = {
            "doc_type": doc_type,
            "display_name": display_name,
            "description": description,
            "category": category,
            "category_name": CATEGORY_NAMES.get(category, "其他"),
            "requires": required_fields,
            "optional": optional_fields,
            "applicable_scenarios": _generate_applicable_scenarios(doc_type),
            "not_applicable_scenarios": _generate_not_applicable_scenarios(doc_type),
            "input_schema_ref": _generate_input_schema_ref(doc_type),
            "output_format": _generate_output_format(doc_type, writer_type),
            "writer_type": writer_type,
            "builder_available": builder_path is not None,
            "limitations": _generate_limitations(doc_type),
        }

        doc_types.append(doc_type_entry)

    # 按 category 排序
    category_order = list(CATEGORY_NAMES.keys())
    doc_types.sort(key=lambda x: (category_order.index(x["category"]), x["doc_type"]))

    return {
        "version": "1.0",
        "generated_by": "generate_capability_manifest.py",
        "total_count": len(doc_types),
        "categories": CATEGORY_NAMES,
        "doc_types": doc_types,
    }


def save_capability_manifest(
    manifest: dict[str, Any],
    output_path: str | Path,
) -> Path:
    """保存 capability_manifest.json 到文件。

    Args:
        manifest: generate_capability_manifest 的输出
        output_path: 输出文件路径

    Returns:
        保存的文件路径
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    return output_path
