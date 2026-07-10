from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.config.project_settings import settings
from app.contracts.attachment_schema import normalize_attachments
from app.generation.skill_search_adapter import SkillSearchAdapter


class MaterialLibraryProfileLoader:
    def __init__(self, root_path: str | Path | None = None, financial_report_version: str | None = None) -> None:
        self.root_path = Path(root_path) if root_path else settings.material_library_root
        self.financial_report_version = financial_report_version or settings.financial_report_version
        # 素材库核心信息目录（硬编码路径，与素材库目录结构约定一致）
        self.core_dir = self.root_path / "00_公司核心信息"
        self.core_index_path = self.core_dir / "00_总索引_给标书智能体.md"   # 总索引，优先读取
        self.company_basic_path = self.core_dir / "company_basic.md"          # 基本信息（结构化）
        self.company_personnel_path = self.core_dir / "company_personnel.md"  # 人员信息
        self.company_info_path = self.core_dir / "COMPANY_INFO.md"            # 兼容旧格式
        self.company_branches_path = self.core_dir / "company_branches.md"    # 分公司信息
        self.company_financials_path = self.core_dir / "company_financials.md" # 财务数据
        self._skill = SkillSearchAdapter(self.root_path)

    def load(self) -> dict[str, Any]:
        sources = {
            "core_index": self._parse_markdown_file(self.core_index_path),
            "company_basic": self._parse_markdown_file(self.company_basic_path),
            "company_personnel": self._parse_markdown_file(self.company_personnel_path),
            "company_info": self._parse_markdown_file(self.company_info_path),
            "company_branches": self._parse_markdown_file(self.company_branches_path),
            "company_financials": self._parse_markdown_file(self.company_financials_path),
        }

        profile = {
            "company_name": self._pick(sources, ("company_basic", "company_name"), ("core_index", "公司全称"), ("company_info", "公司全称")),
            "legal_representative": self._pick(sources, ("company_basic", "legal_representative_name"), ("core_index", "当前法定代表人"), ("company_info", "法定代表人")),
            "unified_social_credit_code": self._pick(sources, ("company_basic", "unified_social_credit_code"), ("core_index", "统一社会信用代码"), ("company_info", "统一社会信用代码")),
            "address": self._pick(sources, ("company_basic", "contact_address"), ("company_info", "注册地址"), fallback="【待人工确认】"),
            "postal_code": self._pick(sources, ("company_basic", "postcode"), ("company_info", "邮编"), fallback="518000"),
            "phone": self._pick(sources, ("company_basic", "bid_contact_phone"), ("core_index", "投标联系电话"), ("company_info", "投标联系电话")),
            "email": self._pick(sources, ("company_basic", "bid_contact_email"), ("core_index", "投标邮箱"), ("company_info", "投标邮箱")),
            "company_phone": self._pick(sources, ("company_basic", "company_phone"), ("core_index", "公司电话")),
            "company_email": self._pick(sources, ("company_basic", "company_email"), ("core_index", "公司邮箱")),
            "legal_representative_title": self._pick(sources, ("company_basic", "legal_representative_title"), ("company_personnel", "title", "1.1 法定代表人"), ("core_index", "职务", "4.1 法定代表人")),
            "legal_representative_id": self._pick(sources, ("company_basic", "legal_representative_id"), ("company_personnel", "id_number", "1.1 法定代表人"), ("core_index", "身份证号", "4.1 法定代表人")),
            "legal_representative_birth": self._pick(sources, ("company_basic", "legal_representative_birth"), ("core_index", "法定代表人出生年月"), ("company_info", "出生日期"), fallback="【待人工确认】"),
            "company_type": self._pick(sources, ("company_basic", "company_type"), ("core_index", "企业类型"), ("company_info", "企业类型"), fallback="【待人工确认】"),
            "established_date": self._pick(sources, ("company_basic", "established_date"), ("core_index", "成立日期"), ("company_info", "成立日期"), fallback="【待人工确认】"),
            "business_term": self._pick(sources, ("company_basic", "business_term"), ("core_index", "营业期限"), ("company_info", "营业期限"), fallback="【待人工确认】"),
            "bank_name": self._pick(sources, ("company_basic", "bank_name"), ("core_index", "开户银行"), ("company_info", "开户银行")),
            "bank_account": self._pick(sources, ("company_basic", "bank_account_number"), ("core_index", "银行账号"), ("company_info", "银行账号")),
            "country_or_region": "中国",  # 授权书固定填写，如有境外公司需修改
            "contacts": {
                "authorized_representative": self._pick(sources, ("company_basic", "authorized_representative_name"), ("core_index", "当前投标授权代表"), ("company_info", "联系人 / 授权代理人")),
                "authorized_representative_title": self._pick(sources, ("company_basic", "authorized_representative_title"), ("company_personnel", "title", "1.2 投标授权代表"), ("core_index", "职务", "4.2 授权代表")),
                "authorized_representative_id": self._pick(sources, ("company_basic", "authorized_representative_id"), ("company_personnel", "id_number", "1.2 投标授权代表"), ("core_index", "身份证号", "4.2 授权代表")),
                "phone": self._pick(sources, ("company_basic", "bid_contact_phone"), ("company_personnel", "phone", "1.2 投标授权代表"), ("company_info", "联系电话")),
                "email": self._pick(sources, ("company_basic", "bid_contact_email"), ("company_personnel", "email", "1.2 投标授权代表"), ("company_info", "邮箱")),
                "fax": self._pick(sources, ("company_basic", "fax"), ("company_personnel", "fax", "1.2 投标授权代表"), ("company_info", "传真")),
                "address": self._pick(sources, ("company_basic", "contact_address"), ("company_personnel", "address", "1.2 投标授权代表"), fallback="【待人工确认】"),
                "postal_code": self._pick(sources, ("company_basic", "postcode"), ("company_personnel", "postcode", "1.2 投标授权代表"), fallback="518000"),
            },
            "branches": self._parse_branch_rows(sources.get("company_branches", {})),
        }

        legal_rep_name = profile["legal_representative"] or ""
        auth_rep_name = profile["contacts"]["authorized_representative"] or ""

        # ---- 所有图片素材查找统一走素材库 skill 检索 ----
        # 使用标准 schema 定义的键名（见 app/contracts/attachment_schema.py）
        raw_attachments = {
            "company_license": self._skill.find_first(f"营业执照 法人"),
            "legal_representative_id_front": self._skill.find_first(f"{legal_rep_name} 身份证 正面"),
            "legal_representative_id_back": self._skill.find_first(f"{legal_rep_name} 身份证 反面"),
            "authorized_representative_id_front": self._skill.find_first(f"{auth_rep_name} 身份证 正面"),
            "authorized_representative_id_back": self._skill.find_first(f"{auth_rep_name} 身份证 反面"),
            "authorized_representative_signature": self._skill.find_first(f"{auth_rep_name} 授权签字"),
            "authorized_representative_social_security_pages": self._find_social_security_pages_via_skill(auth_rep_name),
            "qualification_certificate_pages": self._find_qualification_certificate_pages_via_skill(),
            "iso_certification_pages": self._skill.find_by_category("07_资质证书", "ISO"),
            "iso_certifications": self._build_iso_certifications(),
            "credit_china_screenshot": self._skill.find_by_category("10_信用信息截图", "信用中国"),
            "enterprise_credit_screenshot": self._skill.find_by_category("10_信用信息截图", "企业信用公示"),
            "tax_credit_pages": self._skill.find_by_category("05_税收证明", exclude="旧文件"),
            "years_of_experience_pages": self._find_experience_pages_via_skill(),
            "financial_report_2023_pages": self._find_financial_report_pages("2023"),
            "financial_report_2024_pages": self._find_financial_report_pages("2024"),
            "team_cert_pages": self._find_team_cert_pages_via_skill(),
            "performance_contract_pages": self._find_performance_contract_pages_via_skill(),
            "bid_bond_deposit_receipt": None,  # 每次投标金额/收款方不同，需实际转账后人工补充
            "bank_account_info": self._skill.find_first("基本存款账户信息"),
            "bank_account_permit": self._skill.find_first("开户许可证"),
        }
        # 规范化：确保类型正确，移除 None 值
        profile["attachments"] = normalize_attachments(raw_attachments)
        profile["financial_metrics"] = self._extract_financial_metrics(sources.get("company_financials", {}))
        profile["company_introduction_text"] = self._load_introduction_text()
        profile["company_introduction_docx"] = self._find_introduction_docx()
        profile["qualifications"] = []
        profile["source"] = "material-library"
        profile["source_root"] = str(self.root_path)
        profile["source_index"] = str(self.core_index_path)

        return profile

    # ------------------------------------------------------------------
    # 通过 skill 检索的素材查找方法
    # ------------------------------------------------------------------

    def _find_social_security_pages_via_skill(self, person_name: str) -> list[str]:
        results = self._skill.search_images(f"{person_name} 社保", limit=5)
        return [r["resolved_path"] for r in results
                if person_name in r.get("image_name", "")
                and ("社保" in r.get("image_name", "") or "社保" in r.get("sub_category", ""))
                and Path(r["resolved_path"]).exists()]

    def _find_qualification_certificate_pages_via_skill(self) -> list[str]:
        """只收集招标文件要求的资质证书：房地产估价、土地评估、资产评估。
        排除分公司资质（分公司资质在投其他地区标时再单独处理）。"""
        # 按 relative_path 中的子目录名筛选（不是按文件名关键词）
        subdirs = ["房地产估价", "土地评估", "资产评估"]
        paths = []
        for r in self._skill.registry:
            if r.get("category") != "07_资质证书":
                continue
            rel = r.get("relative_path", "") or r.get("library_relative_path", "")
            # 必须在指定子目录下
            if not any(sub in rel for sub in subdirs):
                continue
            # 排除分公司
            if "分公司_" in rel:
                continue
            resolved = self._skill._resolve_path(r)
            if resolved and Path(resolved).exists():
                paths.append(resolved)
        return sorted(paths)

    def _find_experience_pages_via_skill(self) -> list[str]:
        prefix = f"{settings.experience_type}_"
        results = self._skill.find_by_category("07_资质证书", "从业年限")
        return [p for p in results if Path(p).name.startswith(prefix)]

    def _find_team_cert_pages_via_skill(self) -> dict[str, list[str]]:
        results = self._skill.find_by_category("11_人员简历及证书")
        by_person: dict[str, list[str]] = {}
        for path in results:
            parts = Path(path).parts
            # 路径格式: .../11_人员简历及证书/{人名}/文件
            try:
                idx = [i for i, p in enumerate(parts) if p == "11_人员简历及证书"][0]
                person_name = parts[idx + 1]
            except (IndexError, ValueError):
                continue
            by_person.setdefault(person_name, []).append(path)
        return by_person

    def _find_performance_contract_pages_via_skill(self) -> dict[str, list[str]]:
        results = self._skill.find_by_category("08_业绩案例")
        by_case: dict[str, list[str]] = {}
        for path in results:
            parts = Path(path).parts
            try:
                idx = [i for i, p in enumerate(parts) if p == "08_业绩案例"][0]
                case_name = parts[idx + 1]
            except (IndexError, ValueError):
                continue
            by_case.setdefault(case_name, []).append(path)
        return by_case

    # ------------------------------------------------------------------
    # 保留的非图片查找方法（文本文件、docx、财务报告目录逻辑）
    # ------------------------------------------------------------------

    def _build_iso_certifications(self) -> list[dict]:
        """按体系分组构建 ISO 认证结构化数据。"""
        systems = [
            ("ISO9001", "质量管理体系认证证书官网查验截图"),
            ("ISO14001", "环境管理体系认证证书官网查验截图"),
            ("ISO45001", "职业健康安全管理体系认证证书官网查验截图"),
        ]

        qual_source = self._parse_markdown_file(self.root_path / "00_公司核心信息" / "company_qualifications.md")
        qual_root = qual_source.get("root", {})

        def _extract_cert_name(raw: str) -> str:
            name = raw.split("（")[0].strip()
            for prefix in ("ISO9001", "ISO14001", "ISO45001"):
                if name.startswith(prefix):
                    name = name[len(prefix):]
                    break
            return name.strip() or raw

        name_map = {
            "ISO9001": _extract_cert_name(qual_root.get("iso_9001", "质量管理体系认证")),
            "ISO14001": _extract_cert_name(qual_root.get("iso_14001", "环境管理体系认证")),
            "ISO45001": _extract_cert_name(qual_root.get("iso_45001", "职业健康安全管理体系认证")),
        }
        scope_map = {
            "ISO9001": qual_root.get("iso_9001_scope", "【待人工确认】"),
            "ISO14001": qual_root.get("iso_14001_scope", "【待人工确认】"),
            "ISO45001": qual_root.get("iso_45001_scope", "【待人工确认】"),
        }

        registry_data = self._load_iso_registry_fields()

        result = []
        for iso_code, verify_prefix in systems:
            # 通过 skill 检索证书图片和查验截图
            cert_results = self._skill.search_images(f"{iso_code} 认证证书", limit=3)
            cert_image = ""
            for r in cert_results:
                if r["image_name"].startswith(f"{iso_code}_") and "官网查验截图" not in r["image_name"]:
                    if Path(r["resolved_path"]).exists():
                        cert_image = r["resolved_path"]
                        break
            if not cert_image:
                continue
            verify_results = self._skill.search_images(f"{verify_prefix}", limit=5)
            verify_screenshots = [r["resolved_path"] for r in verify_results
                                  if verify_prefix in r["image_name"] and Path(r["resolved_path"]).exists()]
            reg = registry_data.get(iso_code, {})
            issuer = reg.get("issuer", "【待人工确认】")
            valid_to = reg.get("valid_to", "【待人工确认】")
            result.append({
                "system_name": name_map.get(iso_code, "【待人工确认】"),
                "iso_code": iso_code,
                "scope": scope_map.get(iso_code, "【待人工确认】"),
                "issuer": issuer,
                "valid_to": valid_to,
                "cert_image": cert_image,
                "verify_screenshots": verify_screenshots,
            })
        return result

    def _load_iso_registry_fields(self) -> dict[str, dict[str, str]]:
        """从 skill adapter 的 registry 读取 ISO 认证证书的结构化字段。"""
        result: dict[str, dict[str, str]] = {}
        iso_prefixes = {"ISO9001": "ISO9001_", "ISO14001": "ISO14001_", "ISO45001": "ISO45001_"}
        for entry in self._skill.registry:
            name = entry.get("image_name", "")
            for code, prefix in iso_prefixes.items():
                if name.startswith(prefix) and "官网查验截图" not in name:
                    fields = entry.get("structured_fields", {})
                    issuer_val = fields.get("issuer", {}).get("value", "")
                    valid_val = fields.get("valid_to", {}).get("value", "")
                    data: dict[str, str] = {}
                    reject_values = ("待补充", "待确认", "待人工确认", "")
                    if issuer_val and issuer_val not in reject_values:
                        data["issuer"] = issuer_val
                    if valid_val and valid_val not in reject_values:
                        data["valid_to"] = valid_val
                    if data:
                        result[code] = data
                    break
        return result

    def _find_financial_report_pages(self, year: str) -> list[str]:
        """财务报告保持目录逻辑（需要区分已调整/未调整版本）。"""
        base = self.root_path / "04_财务报告"
        if not base.is_dir():
            return []
        for d in sorted(base.iterdir()):
            if d.is_dir() and year in d.name:
                preferred = d / self.financial_report_version
                fallback = d / "已调整"
                if preferred.is_dir():
                    target = preferred
                elif fallback.is_dir():
                    target = fallback
                else:
                    target = d
                results = []
                for ext in ("*.png", "*.jpg", "*.jpeg"):
                    results.extend(str(p) for p in sorted(target.rglob(ext)) if p.is_file())
                return results
        return []

    # ------------------------------------------------------------------
    # 文本/配置相关（不走图片检索）
    # ------------------------------------------------------------------

    def _pick(self, sources: dict[str, dict[str, Any]], *candidates: tuple[str, str] | tuple[str, str, str], fallback: str | None = None) -> str | None:
        for candidate in candidates:
            if len(candidate) == 2:
                source_name, key = candidate
                section = None
            else:
                source_name, key, section = candidate
            source = sources.get(source_name, {})
            value = self._lookup(source, key, section)
            if value not in (None, ""):
                return value
        return fallback

    def _lookup(self, source: dict[str, Any], key: str, section: str | None = None) -> str | None:
        if section:
            section_values = source.get("sections", {}).get(section, {})
            if key in section_values:
                return section_values[key]
        return source.get("root", {}).get(key)

    def _parse_branch_rows(self, source: dict[str, Any]) -> list[dict[str, str]]:
        text = source.get("raw_text")
        if not text:
            return []
        rows: list[dict[str, str]] = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped.startswith("|"):
                continue
            cells = [item.strip() for item in stripped.strip("|").split("|")]
            if len(cells) != 6:
                continue
            if cells[0] in {"序号", "------"}:
                continue
            rows.append(
                {
                    "sequence": cells[0],
                    "region": cells[1],
                    "branch_name": cells[1],
                    "address": cells[2],
                    "owner": cells[3],
                }
            )
        return rows

    def _parse_markdown_file(self, path: Path) -> dict[str, Any]:
        text = path.read_text(encoding="utf-8")
        root: dict[str, str] = {}
        sections: dict[str, dict[str, str]] = {}
        current_section: str | None = None

        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("#"):
                heading = line.lstrip("#").strip()
                current_section = heading if re.match(r"^\d+(\.\d+)?", heading) else current_section
                sections.setdefault(current_section or "__root__", {})
                continue
            table_match = re.match(r"^\|\s*(.+?)\s*\|\s*(.+?)\s*\|$", line)
            if table_match and "---" not in line:
                key = table_match.group(1).strip()
                value = table_match.group(2).strip()
                if key not in {"项目", "内容", "场景", "资质类型", "证书编号", "认证标准", "备注"}:
                    target = sections.setdefault(current_section or "__root__", {}) if current_section else root
                    target[key] = value
                    if current_section:
                        root.setdefault(key, value)
                continue
            bullet_match = re.match(r"^-\s*([^:：]+)\s*[：:]\s*(.+)$", line)
            if bullet_match:
                key = bullet_match.group(1).strip()
                value = bullet_match.group(2).strip().strip("`")
                target = sections.setdefault(current_section or "__root__", {}) if current_section else root
                target[key] = value
                if current_section:
                    root.setdefault(key, value)
                continue

        return {"root": root, "sections": sections, "raw_text": text}

    def _load_introduction_text(self) -> str:
        path = self.core_dir / "company_introduction.md"
        if not path.exists():
            return ""
        raw = path.read_text(encoding="utf-8")
        lines = []
        for line in raw.splitlines():
            stripped = line.strip()
            if stripped.startswith(">"):
                continue
            if stripped == "[图片]" or stripped.startswith("[图片]"):
                continue
            if stripped == "---":
                continue
            if stripped.startswith("# "):
                lines.append(stripped.lstrip("# ").strip())
                continue
            lines.append(line)
        return "\n".join(lines)

    def _find_introduction_docx(self) -> str:
        path = self.core_dir / "company_introduction.docx"
        if path.exists():
            return str(path)
        return ""

    def _extract_financial_metrics(self, financial_source: dict[str, Any]) -> dict[str, dict[str, float]]:
        """从 company_financials.md 提取结构化财务数据，支持任意年份。"""
        metrics: dict[str, dict[str, float]] = {}
        root = financial_source.get("root", {}) if isinstance(financial_source, dict) else {}

        field_map = {
            "revenue": "revenue",
            "total_assets": "total_assets",
            "net_profit": "net_profit",
        }

        # 优先读取“快速字段（机器优先）”键值，如 revenue_2024: 1718.63
        for key, raw_value in root.items():
            if not isinstance(key, str):
                continue
            m = re.match(r"^(revenue|total_assets|net_profit)_(20\d{2})$", key.strip())
            if not m:
                continue
            metric_name = field_map[m.group(1)]
            year = m.group(2)
            parsed = self._to_number(raw_value)
            if parsed is None:
                continue
            metrics.setdefault(year, {})[metric_name] = parsed

        # 兜底：从原文中解析“2024年营业收入：1718.63万元”这类描述
        raw_text = financial_source.get("raw_text", "") if isinstance(financial_source, dict) else ""
        if isinstance(raw_text, str) and raw_text:
            text_patterns = (
                (r"(20\d{2})\s*年\s*营业收入[：:]\s*([-\d\.]+)", "revenue"),
                (r"(20\d{2})\s*年\s*净利润[：:]\s*([-\d\.]+)", "net_profit"),
                (r"(20\d{2})\s*年\s*资产总计[：:]\s*([-\d\.]+)", "total_assets"),
                (r"(20\d{2})\s*年\s*资产总额[：:]\s*([-\d\.]+)", "total_assets"),
                (r"(20\d{2})\s*年\s*总资产[：:]\s*([-\d\.]+)", "total_assets"),
            )
            for pattern, metric_name in text_patterns:
                for year, number_str in re.findall(pattern, raw_text):
                    parsed = self._to_number(number_str)
                    if parsed is None:
                        continue
                    metrics.setdefault(year, {}).setdefault(metric_name, parsed)

        return metrics

    def _to_number(self, raw_value: Any) -> float | None:
        if raw_value is None:
            return None
        text = str(raw_value).strip()
        if not text:
            return None
        m = re.search(r"-?\d+(?:\.\d+)?", text)
        if not m:
            return None
        try:
            return float(m.group(0))
        except ValueError:
            return None
