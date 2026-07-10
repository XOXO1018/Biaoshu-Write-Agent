"""匹配规则更新生成器：从匹配经验中自动生成 material_matching_rules.md 的补充规则草案。

读取 configs/match_experience.jsonl，分析正向/负向经验，
生成补充规则草案（Markdown），供人工 review 后合入。

用法：
  # 生成补���规则草案
  python scripts/generate_match_rules_update.py

  # 指定经验文件路径
  python scripts/generate_match_rules_update.py --experience configs/match_experience.jsonl

  # 限制分析范围
  python scripts/generate_match_rules_update.py --min-samples 5 --days 90

输出：
  - configs/match_rules/draft_update_{timestamp}.md  # 补充规则草案
"""

import _path_setup  # noqa: F401 — 必须第一行

import argparse
import json
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


# ── 常量 ──

EXPERIENCE_PATH = Path("configs/match_experience.jsonl")
OUTPUT_DIR = Path("configs/match_rules")
MIN_SAMPLES_FOR_RULE = 3  # 至少需要 3 个样本才生成一条规则


# ── 经验分析 ──


def _load_experiences(path: Path, days: int | None = None) -> list[dict]:
    """加载匹配经验记录，可选时间范围过滤。"""
    if not path.exists():
        return []

    cutoff = None
    if days:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    experiences = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            exp = json.loads(line)
            if cutoff:
                ts = exp.get("timestamp", "")
                try:
                    exp_dt = datetime.fromisoformat(ts)
                    if exp_dt < cutoff:
                        continue
                except (ValueError, TypeError):
                    pass
            experiences.append(exp)

    return experiences


def _group_by_material_type(experiences: list[dict]) -> dict[str, list[dict]]:
    """按素材类型分组。"""
    groups = defaultdict(list)
    for exp in experiences:
        mat_type = exp.get("material_type", "other")
        groups[mat_type].append(exp)
    return dict(groups)


def _analyze_positive_patterns(experiences: list[dict]) -> list[dict]:
    """分析正向经验中的成功模式。"""
    positive = [e for e in experiences if e.get("experience_type") == "positive"]
    if len(positive) < MIN_SAMPLES_FOR_RULE:
        return []

    patterns = defaultdict(list)
    for exp in positive:
        reason = exp.get("decision_reason", "")
        # 提取关键决策因素
        keywords = []
        if "一级" in reason or "等级" in reason:
            keywords.append("证书等级匹配")
        if "有效期" in reason or "截止日" in reason or "到期" in reason:
            keywords.append("有效期校验")
        if "类型" in reason or "类别" in reason:
            keywords.append("类型匹配")
        if "年份" in reason or "年度" in reason or "近三" in reason:
            keywords.append("时间范围")
        if "客户" in reason or "委托方" in reason:
            keywords.append("客户/委托方匹配")
        if not keywords:
            keywords.append("综合匹配")

        for kw in keywords:
            patterns[kw].append(exp)

    return [
        {
            "pattern": pattern,
            "count": len(exps),
            "confidence": len(exps) / len(positive),
            "example_reason": exps[0].get("decision_reason", "") if exps else "",
        }
        for pattern, exps in patterns.items()
        if len(exps) >= MIN_SAMPLES_FOR_RULE
    ]


def _analyze_negative_patterns(experiences: list[dict]) -> list[dict]:
    """分析负向经验中的失败模式。"""
    negative = [e for e in experiences if e.get("experience_type") == "negative"]
    if len(negative) < MIN_SAMPLES_FOR_RULE:
        return []

    patterns = defaultdict(list)
    for exp in negative:
        reason = exp.get("decision_reason", "")
        alternatives = exp.get("alternatives", [])

        # 提取失败原因
        issues = []
        if "二级" in reason or "等级不够" in reason or "不符合" in reason:
            issues.append("证书等级不匹配")
        if "过期" in reason or "失效" in reason:
            issues.append("证书已过期")
        if "类型不匹配" in reason or "类别错误" in reason:
            issues.append("素材类型错误")
        if alternatives and len(alternatives) > 0:
            alt_text = str(alternatives[0])
            if "二级" in alt_text or "不符合" in alt_text:
                issues.append("选择了不符合要求的替代项")
        if not issues:
            issues.append("匹配质量不足")

        for issue in issues:
            patterns[issue].append(exp)

    return [
        {
            "pattern": pattern,
            "count": len(exps),
            "severity": "high" if len(exps) >= 5 else "medium",
            "example_reason": exps[0].get("decision_reason", "") if exps else "",
        }
        for pattern, exps in patterns.items()
        if len(exps) >= MIN_SAMPLES_FOR_RULE
    ]


def _generate_markdown_report(
    material_groups: dict[str, list[dict]],
    positive_patterns: list[dict],
    negative_patterns: list[dict],
    total_experiences: int,
) -> str:
    """生成 Markdown 格式的补充规则草案。"""
    lines = []
    lines.append("# 素材匹配规则补充草案")
    lines.append("")
    lines.append(f"> 自动生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"> 基于 {total_experiences} 条匹配经验")
    lines.append(f"> 涉及 {len(material_groups)} 种素材类型")
    lines.append("")
    lines.append("> **注意：** 本文档为自动生成的草案，需要人工 review 后确认是否合入 `material_matching_rules.md`。")
    lines.append("")

    # ── 统计摘要 ──
    lines.append("## 1. 统计摘要")
    lines.append("")
    lines.append("| 素材类型 | 总决策数 | 正向 | 负向 | 中性 | 正向率 |")
    lines.append("|---------|---------|------|------|------|--------|")
    for mat_type, exps in sorted(material_groups.items()):
        total = len(exps)
        pos = sum(1 for e in exps if e.get("experience_type") == "positive")
        neg = sum(1 for e in exps if e.get("experience_type") == "negative")
        neu = sum(1 for e in exps if e.get("experience_type") == "neutral")
        pos_rate = f"{pos / total * 100:.0f}%" if total > 0 else "N/A"
        lines.append(f"| {mat_type} | {total} | {pos} | {neg} | {neu} | {pos_rate} |")
    lines.append("")

    # ── 正向经验 → 建议固化规则 ──
    if positive_patterns:
        lines.append("## 2. 建议固化的正向规则")
        lines.append("")
        lines.append("以下模式在多次匹配中表现良好，建议固化为标准规则：")
        lines.append("")
        lines.append("| 模式 | 出现次数 | 置信度 | 示例 |")
        lines.append("|------|---------|--------|------|")
        for pattern in positive_patterns:
            example = pattern.get("example_reason", "")[:80]
            lines.append(
                f"| {pattern['pattern']} | {pattern['count']} | "
                f"{pattern['confidence']:.0%} | {example}... |"
            )
        lines.append("")

    # ── 负向经验 → 建议增加检查规则 ──
    if negative_patterns:
        lines.append("## 3. 建议增加的防错规则")
        lines.append("")
        lines.append("以下模式在多次匹配中导致负面结果，建议增加检查规则：")
        lines.append("")
        lines.append("| 问题模式 | 出现次数 | 严重性 | 建议规则 |")
        lines.append("|---------|---------|--------|---------|")
        for pattern in negative_patterns:
            suggestion = _suggest_rule_for_pattern(pattern["pattern"])
            lines.append(
                f"| {pattern['pattern']} | {pattern['count']} | "
                f"{pattern['severity']} | {suggestion} |"
            )
        lines.append("")

    # ── 各素材类型的详细建议 ──
    lines.append("## 4. 按素材类型的改进建议")
    lines.append("")
    for mat_type, exps in sorted(material_groups.items()):
        total = len(exps)
        neg = sum(1 for e in exps if e.get("experience_type") == "negative")
        if neg > 0:
            neg_rate = neg / total * 100
            lines.append(f"### {mat_type}")
            lines.append("")
            lines.append(f"**状态**：{total} 次决策，{neg} 次负面（{neg_rate:.0f}%）")
            lines.append("")
            neg_examples = [e for e in exps if e.get("experience_type") == "negative"][:3]
            for ne in neg_examples:
                lines.append(f"- 问题：{ne.get('decision_reason', 'N/A')[:100]}")
                if ne.get("alternatives"):
                    lines.append(f"  替代项：{ne['alternatives'][:2]}")
            lines.append("")
            lines.append("**建议**：在 `material_matching_rules.md` 中为此类型增加更严格的匹配条件。")
            lines.append("")

    # ── 合入指南 ──
    lines.append("## 5. 合入指南")
    lines.append("")
    lines.append("1. **正向规则**：人工确认无误后，将其加入 `material_matching_rules.md` 的对应章节")
    lines.append("2. **防错规则**：人工确认后，将其加入 `material_matching_rules.md` 的\"常见陷阱\"章节")
    lines.append("3. **素材类型建议**：人工评估后，更新对应 Builder 的检索策略配置")
    lines.append("4. **低正向率类型**：优先处理正向率低于 50% 的素材类型")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(f"*此草案由 `generate_match_rules_update.py` 自动生成，基于 {total_experiences} 条经验记录。*")
    lines.append(f"*下一步：运行 `python scripts/review_queue_manager.py add --type match_rules --data '<json>'` 添加到审核队列。*")

    return "\n".join(lines)


def _suggest_rule_for_pattern(pattern: str) -> str:
    """根据问题模式生成建议规则。"""
    suggestions = {
        "证书等级不匹配": "匹配时强制校验证书等级（一级/二级/三级），不匹配则降级或排除",
        "证书已过期": "匹配时检查有效期是否覆盖投标截止日期",
        "素材类型错误": "增加类型过滤条件，使用 search_contract_registry 而非全库搜索",
        "选择了不符合要求的替代项": "备选素材也需通过相同的验证规则",
        "匹配质量不足": "增加多维度评分（等级+有效期+类型+主体），总分低于阈值则标记为待人工确认",
    }
    return suggestions.get(pattern, "人工审核该类型的匹配逻辑")


def generate_rules_update(
    experience_path: Path,
    output_dir: Path,
    min_samples: int,
    days: int | None,
) -> dict[str, Any]:
    """生成匹配规则更新草案。

    Returns:
        生成结果统计
    """
    # 加载经验数据
    experiences = _load_experiences(experience_path, days)
    if not experiences:
        print("[信息] 没有匹配经验数据，无需更新")
        return {"total_experiences": 0, "generated": False}

    print(f"[信息] 加载了 {len(experiences)} 条匹配经验")

    # 按素材类型分组
    material_groups = _group_by_material_type(experiences)
    print(f"[信息] 涉及 {len(material_groups)} 种素材类型")

    # 分析正向模式
    positive_patterns = _analyze_positive_patterns(experiences)
    print(f"[信息] 发现 {len(positive_patterns)} 个正向模式")

    # 分析负向模式
    negative_patterns = _analyze_negative_patterns(experiences)
    print(f"[信息] 发现 {len(negative_patterns)} 个负向模式")

    if not positive_patterns and not negative_patterns:
        print("[信息] 样本不足，无法生成有统计意义的规则")
        return {"total_experiences": len(experiences), "generated": False}

    # 生成 Markdown 报告
    report = _generate_markdown_report(
        material_groups,
        positive_patterns,
        negative_patterns,
        len(experiences),
    )

    # 保存报告
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    output_path = output_dir / f"draft_update_{timestamp}.md"
    output_path.write_text(report, encoding="utf-8")
    print(f"[输出] 补充规则草案: {output_path}")

    # 如果存在高严重性负向模式，提示用户
    high_severity = [p for p in negative_patterns if p.get("severity") == "high"]
    if high_severity:
        print(f"\n[警告] 发现 {len(high_severity)} 个高严重性问题模式，建议优先处理")

    return {
        "total_experiences": len(experiences),
        "material_types": len(material_groups),
        "positive_patterns": len(positive_patterns),
        "negative_patterns": len(negative_patterns),
        "high_severity": len(high_severity),
        "output_path": str(output_path),
        "generated": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="匹配规则更新生成器：从匹配经验中自动生成补充规则草案"
    )
    parser.add_argument(
        "--experience",
        default=str(EXPERIENCE_PATH),
        help=f"match_experience.jsonl 路径（默认：{EXPERIENCE_PATH}）",
    )
    parser.add_argument(
        "--min-samples",
        type=int,
        default=MIN_SAMPLES_FOR_RULE,
        help=f"生成规则的最小样本数（默认：{MIN_SAMPLES_FOR_RULE}）",
    )
    parser.add_argument(
        "--days",
        type=int,
        help="只分析最近 N 天的经验（默认：全量）",
    )
    parser.add_argument(
        "--output-dir",
        default=str(OUTPUT_DIR),
        help=f"输出目录（默认：{OUTPUT_DIR}）",
    )
    args = parser.parse_args()

    output_dir = Path(args.output_dir)

    experience_path = Path(args.experience)
    if not experience_path.exists():
        print(f"[信息] match_experience.jsonl 尚不存在于 {experience_path}")
        print("  当有足够的匹配经验积累后，运行此脚本自动生成补充规则")
        return 0

    result = generate_rules_update(
        experience_path=experience_path,
        output_dir=output_dir,
        min_samples=args.min_samples,
        days=args.days,
    )

    print(f"\n[结果] 总经验: {result['total_experiences']} 条, ", end="")
    if result["generated"]:
        print(f"正向模式: {result['positive_patterns']}, 负向模式: {result['negative_patterns']}")
        if result.get("high_severity", 0) > 0:
            print(f"\n建议立即运行 review_queue_manager 添加到审核队列:")
            print(f"  python scripts/review_queue_manager.py add --type match_rules --data '{{\"draft_path\": \"{result['output_path']}\"}}'")
    else:
        print("样本不足，未生成规则")

    return 0


if __name__ == "__main__":
    sys.exit(main())
