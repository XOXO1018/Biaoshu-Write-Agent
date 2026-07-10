from __future__ import annotations

from app.agents.base import AgentContext, BaseAgent
from app.contracts.enterprise_profile import EnterpriseProfile, QualificationRecord


class EnterpriseIngestAgent(BaseAgent):
    name = "enterprise-ingest-agent"

    def run(self, context: AgentContext) -> dict:
        profile = EnterpriseProfile()
        raw = context.payload.get("enterprise_profile", {})
        profile.basic.company_name = raw.get("company_name")
        profile.basic.legal_representative = raw.get("legal_representative")
        profile.basic.unified_social_credit_code = raw.get("unified_social_credit_code")
        profile.basic.address = raw.get("address")
        profile.basic.phone = raw.get("phone")
        profile.basic.email = raw.get("email")
        profile.basic.metadata = {
            "postal_code": raw.get("postal_code"),
            "bank_name": raw.get("bank_name"),
            "bank_account": raw.get("bank_account"),
            "legal_representative_title": raw.get("legal_representative_title"),
            "legal_representative_id": raw.get("legal_representative_id"),
            "country_or_region": raw.get("country_or_region"),
        }
        for item in raw.get("qualifications", []):
            profile.qualifications.append(
                QualificationRecord(
                    name=item.get("name", ""),
                    number=item.get("number"),
                    valid_until=item.get("valid_until"),
                    issuing_authority=item.get("issuing_authority"),
                )
            )
        profile.contacts = raw.get("contacts", {})
        profile.metadata = {"source": raw.get("source", "sample")}
        return {"enterprise_profile": profile}
