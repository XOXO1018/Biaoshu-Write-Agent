#!/usr/bin/env python3
"""扫描 08_业绩案例/ 目录，按合同文件夹聚合多页扫描件，生成 contract_registry.jsonl。"""
import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List

from path_resolver import resolve_paths

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
TIER_PREFIXES = {
    "A_": "A_总行六大行", "B_": "B_总行股份行", "C_": "C_省分行",
    "D_": "D_农商行", "E_": "E_土地类", "F_": "F_资产评估",
    "G_": "G_房地产评估", "H_": "H_征拆", "I_": "I_森林资源",
}

# ---- 行业通用：银行分类映射 ----

BANK_CATEGORY_MAP: Dict[str, str] = {
    "工商银行": "六大行", "农业银行": "六大行", "中国银行": "六大行",
    "建设银行": "六大行", "交通银行": "六大行", "邮储银行": "六大行",
    "邮政储蓄银行": "六大行",
    "招商银行": "股份制银行", "浦发银行": "股份制银行", "中信银行": "股份制银行",
    "光大银行": "股份制银行", "华夏银行": "股份制银行", "民生银行": "股份制银行",
    "广发银行": "股份制银行", "兴业银行": "股份制银行", "平安银行": "股份制银行",
    "浙商银行": "股份制银行", "恒丰银行": "股份制银行", "渤海银行": "股份制银行",
}

_BANK_LEVEL_KEYWORDS_PROVINCE = (
    "省分行", "省行", "自治区分行", "市分行",
    "分行",  # "分行"放最后作为兜底，优先匹配更精确的
)
_BANK_LEVEL_KEYWORDS_CITY = ("支行", "分行营业部")

# ---- 行业通用：服务类型标准化映射 ----

STANDARD_SERVICE_TYPE_MAP: Dict[str, str] = {
    # 精确映射
    "房地产评估": "房地产评估服务",
    "土地评估": "土地评估服务",
    "资产评估": "资产评估服务",
    "数据服务": "数据信息服务",
    "咨询服务": "咨询服务",
    "评估督导服务": "咨询服务",
    "个人信贷业务评估": "房地产评估服务",
    "租金评估": "房地产评估服务",
    # 复合类型 → 取第一个作为主类型
    "房地产评估/土地评估": "房地产评估服务",
    "房地产评估/资产评估": "房地产评估服务",
    "房地产评估/数据服务": "房地产评估服务",
    "房地产评估/土地评估/资产评估": "综合评估服务",
    "资产评估/房地产评估/土地估价": "综合评估服务",
    "房地产、土地类评估": "房地产评估服务",
    "房地产（土地）评估": "房地产评估服务",
    "房地产土地评估服务": "房地产评估服务",
}


def infer_bank_category(client: str) -> str:
    """从甲方名称推导银行分类（行业通用）。"""
    if not client:
        return ""
    for bank_keyword, category in BANK_CATEGORY_MAP.items():
        if bank_keyword in client:
            return category
    # 非六大行/股份制 → 检查是否为农商行/城商行/其他银行
    if "农村商业银行" in client or "农商银行" in client or "农商行" in client:
        return "农商行"
    if "城市商业银行" in client or "城商银行" in client:
        return "城商行"
    if "银行" in client:
        return "其他银行"
    return "非银行"


def infer_bank_level(client: str, client_tier: str) -> str:
    """从甲方名称和目录层级推导银行层级。"""
    if not client or "银行" not in client:
        return ""
    # 优先从 client 名称判断
    for kw in _BANK_LEVEL_KEYWORDS_CITY:
        if kw in client:
            return "地市行级"
    # "分行"判断：如果 client 含"XX分行"但不含"总行"
    if "总行" in client:
        return "总行级"
    for kw in _BANK_LEVEL_KEYWORDS_PROVINCE:
        if kw in client:
            return "省分行级"
    # 从 client_tier 兜底
    if "总行" in client_tier:
        return "总行级"
    if "省分行" in client_tier:
        return "省分行级"
    # 无法判断，根据 client 名称推测
    # 如果 client 是"XX银行股份有限公司"（无分行/支行后缀）→ 总行级
    if re.search(r"银行(股份有限公司|有限公司)?$", client):
        return "总行级"
    return ""


def standardize_service_type(raw_service_type: str) -> str:
    """将 LLM 提取的自由文本 service_type 标准化为枚举值。"""
    if not raw_service_type:
        return ""
    # 精确匹配
    standard = STANDARD_SERVICE_TYPE_MAP.get(raw_service_type)
    if standard:
        return standard
    # 模糊兜底
    lower = raw_service_type
    if "房地产" in lower and "土地" in lower:
        return "综合评估服务"
    if "房地产" in lower:
        return "房地产评估服务"
    if "土地" in lower:
        return "土地评估服务"
    if "资产" in lower:
        return "资产评估服务"
    if "数据" in lower:
        return "数据信息服务"
    if "征" in lower or "拆" in lower:
        return "征收补偿评估服务"
    if "森林" in lower:
        return "森林资源评估服务"
    return raw_service_type  # 无法标准化时保留原值


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if not path.exists():
        return rows
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def sha1_text(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def infer_tier(dirname: str) -> str:
    for prefix, tier in TIER_PREFIXES.items():
        if dirname.startswith(prefix):
            return tier
    return "未分类"


def build_image_id_index(registry_path: Path) -> Dict[str, str]:
    """从 image_registry.jsonl 建立 relative_path -> image_id 的索引。"""
    index = {}
    for row in load_jsonl(registry_path):
        rel = row.get("library_relative_path") or row.get("relative_path") or ""
        if rel:
            index[rel.replace("\\", "/")] = row["image_id"]
    return index


def scan_contracts(library_root: Path, image_id_index: Dict[str, str]) -> List[Dict[str, Any]]:
    contract_dir = library_root / "08_业绩案例"
    if not contract_dir.exists():
        return []
    records = []
    seq = 0
    for subdir in sorted(contract_dir.iterdir()):
        if not subdir.is_dir():
            continue
        images = sorted(f for f in subdir.iterdir() if f.suffix.lower() in IMAGE_EXTS)
        if not images:
            continue
        seq += 1
        rel_dir = subdir.relative_to(library_root).as_posix()
        image_ids = []
        for img in images:
            rel_path = img.relative_to(library_root).as_posix()
            iid = image_id_index.get(rel_path, sha1_text(rel_path)[:16])
            image_ids.append(iid)
        client_tier = infer_tier(subdir.name)
        records.append({
            "contract_id": f"contract_{seq:03d}",
            "client": "",
            "client_tier": client_tier,
            "bank_category": "",
            "bank_level": "",
            "contract_date": "",
            "amount": "",
            "service_type": "",
            "standard_service_type": "",
            "image_ids": image_ids,
            "source_dir": rel_dir,
            "source_dirname": subdir.name,
            "page_count": len(images),
            "field_status": "needs_review",
            "reviewed": False,
            "llm_confidence": 0.0,
        })
    return records


def enrich_records(records: List[Dict[str, Any]]) -> int:
    """为已有记录补充 bank_category / bank_level / standard_service_type。

    只在对应字段为空或不存在时填充，不覆盖已有值。
    返回更新的记录数。
    """
    updated = 0
    for r in records:
        changed = False
        client = r.get("client", "")
        client_tier = r.get("client_tier", "")
        service_type = r.get("service_type", "")

        # bank_category
        if not r.get("bank_category") and client:
            r["bank_category"] = infer_bank_category(client)
            changed = True

        # bank_level
        if not r.get("bank_level") and client:
            r["bank_level"] = infer_bank_level(client, client_tier)
            changed = True

        # standard_service_type
        if not r.get("standard_service_type") and service_type:
            r["standard_service_type"] = standardize_service_type(service_type)
            changed = True

        # 顺便修复 client_tier 为"未分类"的记录
        if r.get("client_tier") == "未分类":
            dirname = r.get("source_dirname", "")
            new_tier = infer_tier(dirname)
            if new_tier != "未分类":
                r["client_tier"] = new_tier
                changed = True

        if changed:
            updated += 1
    return updated


def main() -> None:
    parser = argparse.ArgumentParser(description="构建业绩合同 registry")
    parser.add_argument("--manifest", default="")
    parser.add_argument("--root", default="")
    parser.add_argument("--data-root", dest="data_root", default="")
    parser.add_argument("--enrich", action="store_true",
                        help="不重建，只为已有 registry 补充 bank_category/bank_level/standard_service_type")
    args = parser.parse_args()

    resolved = resolve_paths(
        manifest_path=args.manifest or None,
        library_root=args.root or None,
        data_root=args.data_root or None,
    )
    image_registry_path = resolved.indexes_root / "image_registry.jsonl"
    output_path = resolved.indexes_root / "contract_registry.jsonl"

    if args.enrich:
        # 只补充新字段，不重建
        records = load_jsonl(output_path)
        if not records:
            print(json.dumps({"error": "contract_registry.jsonl 不存在或为空，请先运行不带 --enrich 的全量构建"}, ensure_ascii=False))
            return
        updated = enrich_records(records)
        write_jsonl(output_path, records)
        # 统计新字段覆盖率
        bc_filled = sum(1 for r in records if r.get("bank_category"))
        bl_filled = sum(1 for r in records if r.get("bank_level"))
        sst_filled = sum(1 for r in records if r.get("standard_service_type"))
        print(json.dumps({
            "mode": "enrich",
            "output": str(output_path),
            "total_records": len(records),
            "updated_records": updated,
            "bank_category_filled": bc_filled,
            "bank_level_filled": bl_filled,
            "standard_service_type_filled": sst_filled,
        }, ensure_ascii=False, indent=2))
    else:
        # 全量重建
        image_id_index = build_image_id_index(image_registry_path)
        records = scan_contracts(resolved.library_root, image_id_index)
        write_jsonl(output_path, records)
        print(json.dumps({
            "mode": "full_build",
            "output": str(output_path),
            "contract_count": len(records),
            "total_pages": sum(r["page_count"] for r in records),
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
