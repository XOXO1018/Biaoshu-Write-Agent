from __future__ import annotations

from typing import Any


class MaterialMappingRules:
    def map_fields(self, requirement_fields: list[str], enterprise_profile: dict[str, Any]) -> dict[str, Any]:
        mapped = {}
        missing = []
        aliases = {
            "company_name": ["company_name"],
            "legal_representative": ["legal_representative"],
            "unified_social_credit_code": ["unified_social_credit_code"],
        }
        for field in requirement_fields:
            value = None
            for alias in aliases.get(field, [field]):
                value = enterprise_profile.get(alias)
                if value:
                    break
            if value:
                mapped[field] = value
            else:
                missing.append(field)
        return {
            "mapped_fields": mapped,
            "missing_fields": missing,
            "blocking": bool(missing),
        }
