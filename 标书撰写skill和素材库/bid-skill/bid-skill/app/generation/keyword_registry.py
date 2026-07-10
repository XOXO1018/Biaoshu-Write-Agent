"""共享关键词注册表：TemplateAgent 和 DocTypeClassifier 的单一数据源。

所有 doc_type ↔ 关键词的映射集中在此文件维护，两个消费方通过工厂函数获取各自需要的格式。

规则：
  - 顺序敏感：具体关键词必须在宽泛关键词之前（如 "廉洁承诺书" 在 "承诺书" 之前）
  - 最长匹配优先：两个消费方都使用最长关键词匹配策略
  - block_types：仅 DocTypeClassifier 使用，TemplateAgent 忽略
"""
from __future__ import annotations

# (doc_type, keywords, block_types)
# - doc_type: 路由到 DocTypeRegistry 的键
# - keywords: 子串匹配关键词，按优先级排列
# - block_types: DocTypeClassifier 的 block_type 兜底匹配集合
KEYWORD_REGISTRY: tuple[tuple[str, tuple[str, ...], frozenset[str]], ...] = (
    # ── 投标函/响应函 ──
    ("letter_of_bid", (
        "投标函", "应答函", "响应函", "磋商响应函",
        "（投标人全称）", "为全权代表，参加贵方组织",
        "往来通讯请寄", "与本投标有关的一切正式信函",
        "就贵行为", "签字代表", "签字人",
    ), frozenset({"bid_letter"})),

    # ── 授权委托 ──
    ("authorization_letter", (
        "法定代表人授权委托书", "法定代表人授权书",
        "法定代表人身份证明", "单位负责人身份证明",
        "单位负责人）身份证明",
        "授权委托书",
        "法定代表人身份证复印件", "授权代理人身份证复印件",
        "授权代理人社保缴纳证明",
    ), frozenset({"authorization", "legal_rep"})),

    # ── 廉洁承诺（必须在通用承诺之前）──
    ("integrity_commitment", (
        "廉洁承诺书", "廉洁承诺函", "廉政承诺书",
    ), frozenset()),

    # ── 通用承诺/声明 ──
    ("commitment_letter", (
        "代理服务费承诺书", "一致性承诺书",
        "磋商响应声明函", "信誉承诺函",
        "无重大违法记录声明",
        "数据来源承诺", "信用承诺",
        "声明函", "承诺书", "承诺函",
    ), frozenset({"commitment"})),

    # ── 保证金退款 ──
    ("bid_bond_refund_account", (
        "投标保证金", "应答保证金", "投标保证金退款账户信息", "退款账户", "退款信息",
    ), frozenset()),

    # ── 兜底锚点（其他证明文件）──
    ("fallback_anchor_fill", (
        "其他证明文件", "其他证明材料",
        "投标文件目录", "其他材料",
    ), frozenset()),

    # ── 封面 ──
    ("bid_cover", (
        "投标文件封面", "投标函封面", "响应文件封面", "封面",
    ), frozenset()),

    # ── 关联关系/控股披露 ──
    ("related_party_disclosure", (
        "投标人关联关系", "关联关系披露", "关联企业披露表", "控股及管理关系",
    ), frozenset()),

    # ── 资质证书 ──
    ("qualification_certificate", (
        "资质证书", "评估资质证书",
    ), frozenset()),

    # ── 管理体系认证 ──
    ("management_certification", (
        "管理体系认证",
    ), frozenset()),

    # ── 企业信誉 ──
    ("enterprise_credit", (
        "企业信誉列表", "企业信誉", "纳税信用等级",
        "投标人综合实力",
    ), frozenset()),

    # ── 从业年限 ──
    ("years_of_experience", (
        "从业年限",
    ), frozenset()),

    # ── 投标人介绍 ──
    ("bidder_introduction", (
        "投标人情况介绍", "供应商简介",
        "投标人基本情况表", "投标人（及原厂商）情况介绍",
        "公司资质",
    ), frozenset()),

    # ── 财务报告 ──
    ("financial_report", (
        "近两年财务状况", "近年财务状况", "财务审计报告",
        "银行资信证明", "财务报告",
    ), frozenset()),

    # ── 服务团队 ──
    ("service_team", (
        "服务团队", "团队人员一览表", "拟委任主要人员",
        "拟委任的主要人员", "主要人员汇总表",
        "项目团队", "拟派人员", "人员配备",
    ), frozenset()),

    # ── 业绩案例 ──
    ("performance_cases", (
        "业绩案例", "类似业绩", "类似项目业绩", "类似项目情况",
        "合同业绩", "项目经验", "服务案例",
        "类似案例", "合同复印件", "项目合同",
        "经营业绩证明", "经营业绩一览表", "经营业绩",
    ), frozenset()),

    # ── 方案类（content_compose）──
    ("service_plan", (
        "服务方案", "技术方案", "实施方案", "评估服务总体方案",
        "风险控制方案", "应急处理方案",
        "增值服务", "免费增值服务",
        "响应时限", "响应方案",
        "服务要求",
        "实施计划", "售后服务", "服务计划", "质量保障",
    ), frozenset()),

    # ── 偏离表（table_fill）──
    ("tech_deviation_table", (
        "技术或服务需求响应偏离表", "技术偏离表",
        "服务需求偏离表", "技术规格偏离表", "商务和技术偏差表",
        "技术服务偏离表",
        "服务规格偏离表",
    ), frozenset()),

    ("contract_deviation_table", (
        "合同条款响应偏离表", "合同偏离表", "合同条款偏离表", "商务条款偏离表",
        "商务偏离表",
    ), frozenset()),

    # ── 本地服务 ──
    ("local_service", (
        "本地服务能力", "本地化服务",
    ), frozenset()),

    # ── 点对点应答（逐条详细应答，段落或表格形式）──
    ("p2p_response", (
        "点对点应答", "点对点响应", "逐条应答", "逐条响应",
        "技术要求与服务内容",
    ), frozenset()),

    # ── 条款响应表（对采购需求逐条简短回复，纯表格形式）──
    ("requirement_response_table", (
        "商务条款响应表", "技术条款响应表",
        "商务应答表", "招标需求响应表", "响应表",
    ), frozenset()),

    # ── 保密措施 ──
    ("confidentiality_measures", (
        "服务及保密措施", "保密措施", "保密方案",
    ), frozenset()),

    # ── 咨询服务 ──
    ("consulting_service", (
        "专业咨询服务", "咨询服务",
    ), frozenset()),

    # ── 分隔页（仅 TemplateAgent 使用，Classifier 不需要）──
    ("fallback_anchor_fill", (
        "商务响应文件", "技术响应文件",
    ), frozenset()),

    # ── P2 新增 ──
    ("review_index", (
        "评审索引表",
    ), frozenset()),

    ("customer_satisfaction", (
        "客户满意度",
    ), frozenset()),

    # ── 报价类（修复：统一归 pricing_table，不再归 bid_summary_table）──
    ("pricing_table", (
        "报价表", "报价一览表", "报价承诺函", "报价函",
        "报价分册", "报价明细表", "报价明细",
        "指导价报价", "磋商报价",
    ), frozenset()),

    # ── 开标一览表（独立于报价类）──
    ("bid_summary_table", (
        "开标一览表",
    ), frozenset()),

    # ── 纯附件占位（宽泛关键词，必须在所有具体类型之后注册，
    #    防止 "附件"/"证明材料"/"凭证" 等宽词压制 performance_cases、
    #    financial_report、authorization_letter 等具体 doc_type）──
    ("attachment_placeholder", (
        "投标保证金缴纳凭证", "响应保证金", "磋商保证金",
        "信用中国", "税收和社保缴纳凭证", "社保缴纳凭证",
        "企业法人营业执照", "工商变更登记文件",
        "营业执照", "社保证明", "纳税证明",
        "资格审查资料", "资格证明文件", "资质证明文件",
        "其他资料", "其他资质文件",
        "投标保证金交纳证明",
        "附件", "证明材料", "凭证",
    ), frozenset()),
)


def build_doc_section_map() -> dict[str, str]:
    """构建 keyword → doc_section 映射字典，供 TemplateAgent 使用。"""
    mapping: dict[str, str] = {}
    for doc_type, keywords, _ in KEYWORD_REGISTRY:
        for kw in keywords:
            if kw not in mapping:
                mapping[kw] = doc_type
    return mapping


def build_keyword_rules() -> tuple[tuple[str, tuple[str, ...], frozenset[str]], ...]:
    """返回 DocTypeClassifier 需要的 (doc_type, keywords, block_types) 元组。

    合并同一 doc_type 的多条规则（如 fallback_anchor_fill 出现两次），
    保持首次出现的顺序。
    """
    seen: dict[str, int] = {}
    merged: list[tuple[str, list[str], frozenset[str]]] = []
    for doc_type, keywords, block_types in KEYWORD_REGISTRY:
        if doc_type in seen:
            idx = seen[doc_type]
            existing_kws = list(merged[idx][1])
            for kw in keywords:
                if kw not in existing_kws:
                    existing_kws.append(kw)
            merged[idx] = (doc_type, existing_kws, merged[idx][2] | block_types)
        else:
            seen[doc_type] = len(merged)
            merged.append((doc_type, list(keywords), block_types))
    return tuple((dt, tuple(kws), bt) for dt, kws, bt in merged)
