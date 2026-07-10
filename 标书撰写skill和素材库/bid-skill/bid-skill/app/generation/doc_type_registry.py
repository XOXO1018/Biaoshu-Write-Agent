from __future__ import annotations

from dataclasses import dataclass
import importlib
from typing import Any


@dataclass(slots=True)
class DocTypeRoute:
    doc_type: str           # 文档类型键，与 DOC_SECTION_TO_DOC_TYPE 中的值对应
    builder_name: str | None  # "module:ClassName" 格式，None 表示无专用 builder
    writer_name: str | None   # "module:ClassName" 格式，None 表示无专用 writer
    implementation_available: bool  # builder + writer 均成功实例化时为 True
    strategy: str           # "specialized" 或 "fallback_anchor_fill"
    fallback_reason: str | None = None  # 回退原因，仅 strategy==fallback 时有值
    builder: Any | None = None  # 实例化后的 builder 对象
    writer: Any | None = None   # 实例化后的 writer 对象


class DocTypeRegistry:
    # 路由表：doc_type → builder/writer 的 Python import 路径
    # 格式："module.path:ClassName"，由 _instantiate() 动态 import 并实例化
    # 新增 doc_type 时在此追加一条，同步更新 generate_requirements_skeleton.py 的映射表
    _ROUTES = {
        "letter_of_bid": {
            "builder": "app.generation.builders.letter_of_bid_builder:LetterOfBidBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "authorization_letter": {
            "builder": "app.generation.builders.authorization_letter_builder:AuthorizationLetterBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "commitment_letter": {
            "builder": "app.generation.builders.commitment_letter_builder:CommitmentLetterBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "bid_bond_refund_account": {
            "builder": "app.generation.builders.bid_bond_refund_account_builder:BidBondRefundAccountBuilder",
            "writer": "app.generation.writers.table_form_writer:TableFormWriter",
        },
        "attachment_placeholder": {
            "builder": "app.generation.builders.attachment_placeholder_builder:AttachmentPlaceholderBuilder",
            "writer": "app.generation.writers.attachment_compose_writer:AttachmentComposeWriter",
        },
        "bid_summary_table": {
            "builder": "app.generation.builders.bid_summary_table_builder:BidSummaryTableBuilder",
            "writer": "app.generation.writers.table_form_writer:TableFormWriter",
        },
        "bid_cover": {
            "builder": "app.generation.builders.bid_cover_builder:BidCoverBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "integrity_commitment": {
            "builder": "app.generation.builders.integrity_commitment_builder:IntegrityCommitmentBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "related_party_disclosure": {
            "builder": "app.generation.builders.related_party_disclosure_builder:RelatedPartyDisclosureBuilder",
            "writer": "app.generation.writers.table_form_writer:TableFormWriter",
        },
        "qualification_certificate": {
            "builder": "app.generation.builders.qualification_certificate_builder:QualificationCertificateBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "management_certification": {
            "builder": "app.generation.builders.management_certification_builder:ManagementCertificationBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "enterprise_credit": {
            "builder": "app.generation.builders.enterprise_credit_builder:EnterpriseCreditBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "years_of_experience": {
            "builder": "app.generation.builders.years_of_experience_builder:YearsOfExperienceBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "financial_report": {
            "builder": "app.generation.builders.financial_report_builder:FinancialReportBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "bidder_introduction": {
            "builder": "app.generation.builders.bidder_introduction_builder:BidderIntroductionBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "service_team": {
            "builder": "app.generation.builders.service_team_builder:ServiceTeamBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "performance_cases": {
            "builder": "app.generation.builders.performance_cases_builder:PerformanceCasesBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "service_plan": {
            "builder": "app.generation.builders.service_plan_builder:ServicePlanBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "tech_deviation_table": {
            "builder": "app.generation.builders.tech_deviation_table_builder:TechDeviationTableBuilder",
            "writer": "app.generation.writers.table_form_writer:TableFormWriter",
        },
        "contract_deviation_table": {
            "builder": "app.generation.builders.contract_deviation_table_builder:ContractDeviationTableBuilder",
            "writer": "app.generation.writers.table_form_writer:TableFormWriter",
        },
        "local_service": {
            "builder": "app.generation.builders.local_service_builder:LocalServiceBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "p2p_response": {
            "builder": "app.generation.builders.p2p_response_builder:P2pResponseBuilder",
            "writer": "app.generation.writers.table_form_writer:TableFormWriter",
        },
        "requirement_response_table": {
            "builder": "app.generation.builders.requirement_response_table_builder:RequirementResponseTableBuilder",
            "writer": "app.generation.writers.table_form_writer:TableFormWriter",
        },
        "confidentiality_measures": {
            "builder": "app.generation.builders.confidentiality_measures_builder:ConfidentialityMeasuresBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "consulting_service": {
            "builder": "app.generation.builders.consulting_service_builder:ConsultingServiceBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "pricing_table": {
            "builder": "app.generation.builders.pricing_table_builder:PricingTableBuilder",
            "writer": "app.generation.writers.table_form_writer:TableFormWriter",
        },
        "review_index": {
            "builder": "app.generation.builders.review_index_builder:ReviewIndexBuilder",
            "writer": "app.generation.writers.table_form_writer:TableFormWriter",
        },
        "customer_satisfaction": {
            "builder": "app.generation.builders.customer_satisfaction_builder:CustomerSatisfactionBuilder",
            "writer": "app.generation.writers.paragraph_compose_writer:ParagraphComposeWriter",
        },
        "fallback_anchor_fill": {
            "builder": None,
            "writer": None,
        },
    }

    def resolve(self, doc_type: str) -> DocTypeRoute:
        route = self._ROUTES.get(doc_type, self._ROUTES["fallback_anchor_fill"])
        builder_name = route.get("builder")
        writer_name = route.get("writer")
        builder = self._instantiate(builder_name)
        writer = self._instantiate(writer_name)
        implementation_available = builder is not None and writer is not None
        return DocTypeRoute(
            doc_type=doc_type,
            builder_name=builder_name,
            writer_name=writer_name,
            implementation_available=implementation_available,
            strategy="specialized" if implementation_available else "fallback_anchor_fill",
            fallback_reason=None if implementation_available else "专用 builder / writer 尚未就绪，回退到 ContentFiller",
            builder=builder,
            writer=writer,
        )

    def _instantiate(self, import_path: str | None) -> Any | None:
        if not import_path:
            return None
        module_name, class_name = import_path.split(":", 1)
        try:
            module = importlib.import_module(module_name)
            target = getattr(module, class_name)
            return target()
        except (ImportError, AttributeError):
            return None
