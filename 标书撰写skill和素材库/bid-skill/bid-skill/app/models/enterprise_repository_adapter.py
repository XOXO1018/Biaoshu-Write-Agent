from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config.project_settings import settings
from app.generation.material_library_profile_loader import MaterialLibraryProfileLoader


class EnterpriseRepositoryAdapter:
    MATERIAL_LIBRARY_ROOT = settings.material_library_root

    def load_company_profile(self, company_id: str | None = None, source_path: str | Path | None = None, financial_report_version: str | None = None) -> dict[str, Any]:
        if source_path:
            path = Path(source_path)
            return {
                "mode": "file",
                "source_path": str(path),
            }
        if self.MATERIAL_LIBRARY_ROOT.exists():
            profile = MaterialLibraryProfileLoader(self.MATERIAL_LIBRARY_ROOT, financial_report_version=financial_report_version).load()
            return {
                "mode": "material_library",
                "company_id": company_id,
                "profile": profile,
                "source_path": profile.get("source_index"),
            }
        return {
            "mode": "repository",
            "company_id": company_id,
        }
