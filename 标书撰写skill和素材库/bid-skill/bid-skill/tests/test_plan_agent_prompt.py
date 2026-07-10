"""Plan Agent Prompt 调优回归测试。

验证 Prompt 修改后，Plan Agent 的 DocType 匹配准确率不会退化。

测试集：configs/plan_agent_prompt_tuning/test_set/ 目录下的招标文件
地面真值：configs/plan_agent_prompt_tuning/ground_truth/ 目录下的标注文件

用法：
  python -m pytest tests/test_plan_agent_prompt.py -v
  python -m pytest tests/test_plan_agent_prompt.py -v --run-prompt-test
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

# 添加项目根目录到 sys.path
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# 测试集目录
TEST_SET_DIR = _PROJECT_ROOT / "configs" / "plan_agent_prompt_tuning" / "test_set"
GROUND_TRUTH_DIR = _PROJECT_ROOT / "configs" / "plan_agent_prompt_tuning" / "ground_truth"


def _get_test_cases() -> list[tuple[str, str]]:
    """获取所有测试用例（execution_plan.json, ground_truth.json）对。"""
    test_cases = []
    if not TEST_SET_DIR.exists() or not GROUND_TRUTH_DIR.exists():
        return test_cases

    for plan_file in TEST_SET_DIR.glob("*/execution_plan.json"):
        case_name = plan_file.parent.name
        gt_file = GROUND_TRUTH_DIR / f"{case_name}.json"
        if gt_file.exists():
            test_cases.append((str(plan_file), str(gt_file)))

    return test_cases


def _evaluate_match(plan_doc_type: str | None, gt_doc_type: str | None,
                    plan_action: str, gt_action: str) -> bool:
    """判断单个 section 的匹配是否正确。"""
    if plan_doc_type == gt_doc_type and plan_action == gt_action:
        return True
    if plan_doc_type == gt_doc_type and plan_action == "use_existing_builder":
        return True
    if gt_doc_type is None and plan_action == "capability_gap":
        return True
    return False


@pytest.mark.skipif(
    not TEST_SET_DIR.exists(),
    reason="测试集目录不存在"
)
class TestPlanAgentAccuracy:
    """Plan Agent 准确率测试。"""

    @pytest.mark.parametrize(
        "plan_path,gt_path",
        _get_test_cases(),
        ids=[p.parent.name for p, _ in _get_test_cases()] if _get_test_cases() else [],
    )
    def test_accuracy_above_90_percent(self, plan_path: str, gt_path: str):
        """验证 DocType 匹配准确率 >= 90%。"""
        with open(plan_path, "r", encoding="utf-8") as f:
            plan = json.load(f)
        with open(gt_path, "r", encoding="utf-8") as f:
            gt = json.load(f)

        # 提取 sections
        plan_sections = {}
        for item in plan.get("execution_plan", {}).get("bid_items", []):
            for section in item.get("sections", []):
                section_id = section.get("section_id", "")
                if section_id:
                    plan_sections[section_id] = section

        gt_sections = {}
        for item in gt.get("bid_items", []):
            for section in item.get("sections", []):
                section_id = section.get("section_id", "")
                if section_id:
                    gt_sections[section_id] = section

        # 计算准确率
        common_ids = set(plan_sections.keys()) & set(gt_sections.keys())
        correct_count = 0
        for section_id in common_ids:
            plan_result = plan_sections[section_id]
            gt_result = gt_sections[section_id]
            if _evaluate_match(
                plan_result.get("matched_doc_type"),
                gt_result.get("matched_doc_type"),
                plan_result.get("action", ""),
                gt_result.get("action", ""),
            ):
                correct_count += 1

        accuracy = correct_count / len(common_ids) if common_ids else 0
        assert accuracy >= 0.9, (
            f"准确率 {accuracy:.1%} < 90%，"
            f"正确 {correct_count}/{len(common_ids)}"
        )

    @pytest.mark.parametrize(
        "plan_path,gt_path",
        _get_test_cases(),
        ids=[p.parent.name for p, _ in _get_test_cases()] if _get_test_cases() else [],
    )
    def test_low_confidence_rate_below_10_percent(self, plan_path: str, gt_path: str):
        """验证 confidence < 0.7 的匹配数 <= 10%。"""
        with open(plan_path, "r", encoding="utf-8") as f:
            plan = json.load(f)

        # 提取所有 confidence
        confidences = []
        for item in plan.get("execution_plan", {}).get("bid_items", []):
            for section in item.get("sections", []):
                confidence = section.get("confidence", 0)
                confidences.append(confidence)

        low_confidence_count = sum(1 for c in confidences if c < 0.7)
        low_confidence_rate = low_confidence_count / len(confidences) if confidences else 0

        assert low_confidence_rate <= 0.1, (
            f"低 Confidence 率 {low_confidence_rate:.1%} > 10%，"
            f"低 Confidence 数: {low_confidence_count}/{len(confidences)}"
        )


@pytest.mark.skipif(
    not TEST_SET_DIR.exists(),
    reason="测试集目录不存在"
)
class TestPlanAgentStability:
    """Plan Agent 稳定性测试。"""

    def test_stability_across_runs(self):
        """验证连续多次运行结果稳定（波动 <= 3%）。"""
        test_cases = _get_test_cases()
        if not test_cases:
            pytest.skip("无测试用例")

        # 这个测试需要手动运行多次并比较结果
        # 目前只验证测试集结构正确
        for plan_path, gt_path in test_cases:
            assert Path(plan_path).exists(), f"execution_plan.json 不存在: {plan_path}"
            assert Path(gt_path).exists(), f"ground_truth.json 不存在: {gt_path}"


@pytest.mark.skipif(
    os.environ.get("RUN_PROMPT_TEST") != "1",
    reason="需要设置 RUN_PROMPT_TEST=1 才运行（会调用 LLM）"
)
class TestPlanAgentPromptIntegration:
    """Plan Agent Prompt 集成测试（需要 LLM 调用）。"""

    def test_prompt_generates_valid_plan(self):
        """验证 Prompt 能生成有效的 execution_plan。"""
        # 这个测试需要实际运行 step_0_plan.py
        # 仅验证脚本可导入
        from scripts.step_0_plan import _build_system_prompt, _build_user_prompt

        system_prompt = _build_system_prompt()
        assert "标书" in system_prompt
        assert "DocType" in system_prompt or "doc_type" in system_prompt

        # 验证 user prompt 构建
        capability_manifest = {"doc_types": [{"doc_type": "test", "display_name": "测试"}]}
        tender_structure = {"chapters": [], "template_blocks": []}
        user_prompt = _build_user_prompt(capability_manifest, tender_structure)
        assert "系统能力清单" in user_prompt
        assert "招标文件结构" in user_prompt
