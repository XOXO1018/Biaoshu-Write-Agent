from __future__ import annotations

from pathlib import Path

from app.models.enterprise_repository_adapter import EnterpriseRepositoryAdapter


class EnterpriseRepositoryService:
    def __init__(self) -> None:
        self.adapter = EnterpriseRepositoryAdapter()

    def fetch(self, company_id: str | None = None, source_path: str | Path | None = None, financial_report_version: str | None = None) -> dict:
        return self.adapter.load_company_profile(company_id=company_id, source_path=source_path, financial_report_version=financial_report_version)
