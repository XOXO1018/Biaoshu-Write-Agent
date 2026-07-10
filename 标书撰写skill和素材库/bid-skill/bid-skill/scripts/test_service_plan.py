"""service_plan_builder 端到端测试

用招标文件正文.docx 的真实数据测试 ServicePlanBuilder：
1. 构造真实的 block（从 template_paragraphs 提取）
2. 模拟 Claude 步骤7 撰写的方案内容（基于评分标准）
3. 调用 builder → writer → 验证 FillAction 输出
4. 渲染到 docx 并验证内容
"""
import json
import sys
import shutil
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from app.generation.builders.service_plan_builder import ServicePlanBuilder
from app.generation.writers.paragraph_compose_writer import ParagraphComposeWriter
from app.generation.doc_type_registry import DocTypeRegistry

SCRIPT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = SCRIPT_DIR.parent / "output" / "test_service_plan"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# ── 1. 验证注册 ──
print("=== 1. 验证 builder 注册 ===")
registry = DocTypeRegistry()
route = registry.resolve("service_plan")
print(f"  implementation_available: {route.implementation_available}")
print(f"  builder: {type(route.builder).__name__}")
print(f"  writer: {type(route.writer).__name__}")
assert route.implementation_available, "service_plan 未注册!"

# ── 2. 构造真实 block ──
print("\n=== 2. 构造真实 block（从 tender_parsed.json） ===")
parsed = json.loads(
    (SCRIPT_DIR.parent / "output" / "zbwjzw_new" / "tender_parsed.json").read_text(encoding="utf-8")
)
template_paras = parsed.get("template_paragraphs", [])

# 提取 p-1839 到 p-1845 的段落（服务方案正文区）
plan_paras = [p for p in template_paras if 1839 <= p.get("paragraph_index", 0) <= 1845]
print(f"  提取到 {len(plan_paras)} 个段落:")
for p in plan_paras:
    raw = (p.get("raw_text") or "").strip()
    print(f"    p-{p['paragraph_index']}: {'[空]' if not raw else raw[:80]}")

real_block = {
    "block_id": "section-1839",
    "title": "二十六、服务方案",
    "metadata": {"paragraphs": plan_paras},
}

# ── 3. 模拟 Claude 步骤7 撰写的方案内容 ──
# 基于评分标准：总体服务方案、评估流程、评估方法、进度控制、
#               响应和完成时间、沟通协作机制、服务成果质量管控
print("\n=== 3. 模拟 Claude 撰写的方案内容 ===")
service_plan_content = {
    "paragraphs": [
        "一、项目理解",
        "本项目为XX银行房地产土地评估服务采购项目，旨在为XX银行提供专业的房地产及土地抵押物评估服务。我公司作为具有房地产估价机构一级资质、土地评估机构备案资质的专业评估机构，已稳健经营二十余载，具备为本项目提供全面、高效评估服务的能力。",
        "二、总体服务方案",
        "我公司将采用'线上+线下'双轨服务模式，依托云估价SaaS平台的技术优势，结合全国19个分支机构的属地化服务网络，为贵行提供覆盖河南省全域的评估服务。线上通过自主研发的云估价平台实现快速在线估值，覆盖全国368个城市、72万楼盘、2.2亿套房屋数据；线下由持证专业评估师团队提供现场勘查和深度评估服务。",
        "我公司拥有注册房地产估价师34名、土地估价师16名、资产评估师16名，75%专业人员持有国家注册资质，60%技术骨干从业10年以上，可根据贵行业务量灵活调配人员，确保服务响应及时、质量稳定。",
        "三、评估流程",
        "我公司建立了标准化的六阶段评估流程：（1）委托受理：收到贵行评估委托后，24小时内完成委托登记、项目分配和评估师指派；（2）现场勘查：评估师在约定时间内到达现场，对标的物进行实地查勘、拍照取证、数据采集；（3）数据分析：利用云估价平台的大数据分析能力，结合市场调研数据进行比较分析；（4）估价测算：根据标的物特征选择适当的评估方法进行测算，交叉验证确保结果准确；（5）报告撰写：按照国家评估准则和贵行要求编制评估报告；（6）三级审核交付：经初审、复审、终审三级审核后交付最终报告。",
        "四、评估方法",
        "我公司将根据评估对象的特征和数据条件，灵活选用以下评估方法：市场比较法——适用于交易活跃区域的住宅和商业物业，依托我公司每年沉淀超过110万笔评估案例（占全国22%）的数据优势；收益法——适用于有稳定收益的商业物业和投资性房产；成本法——适用于新建物业或缺乏市场参照的特殊用途房产。每份报告至少采用两种方法交叉验证，确保评估结果的科学性和可靠性。",
        "五、进度控制",
        "我公司承诺严格按照以下时间节点控制项目进度：普通住宅类评估——收到委托后3个工作日内出具报告；商业及特殊物业评估——收到委托后5个工作日内出具报告；批量评估业务——根据数量协商确定，原则上不超过10个工作日。项目实施期间，指定专人负责进度跟踪，每周向贵行报告项目进展情况。如遇特殊情况需延期，提前24小时书面通知贵行并说明原因。",
        "六、响应和完成时间",
        "常规业务响应：收到评估委托后2小时内确认接收，24小时内完成评估师指派和现场勘查安排。紧急业务响应：对贵行标注为紧急的评估委托，1小时内确认接收，当日安排现场勘查，48小时内出具评估报告。我公司在河南省设有分支机构，可确保属地化快速响应。同时，总部技术团队提供7×24小时在线估值支持。",
        "七、沟通协作机制",
        "我公司将建立三级沟通机制：（1）日常沟通——指定项目经理作为贵行唯一对接窗口，通过电话、微信、邮件等方式随时响应；（2）定期汇报——每月提交服务报告，包括业务量统计、质量分析、问题反馈等；（3）高层对接——每季度安排公司管理层与贵行相关部门进行工作回顾和服务改进沟通。所有评估资料和报告严格按照贵行信息安全要求管理，评估师签署保密协议，确保客户信息安全。",
        "八、服务成果质量管控",
        "我公司已通过ISO9001质量管理体系认证、环境管理体系认证和职业健康安全管理体系认证，建立了完善的三级审核制度：初审由项目评估师自查，复审由部门技术负责人审核，终审由公司总估价师签发。公司成立二十余年来，保持零投诉、零不良记录、零违规违纪的优良记录。同时，云估价平台内置的估价风险管理系统可自动检测评估结果的合理性，对异常值进行预警提示，从技术层面保障评估质量。",
    ]
}

print(f"  共 {len(service_plan_content['paragraphs'])} 段")

# ── 4. 调用 builder ──
print("\n=== 4. 调用 ServicePlanBuilder.build() ===")
builder = ServicePlanBuilder()
context = {
    "service_plan": service_plan_content,
    "basic_info": {"sign_date": {"display_default": "2026年4月13日"}},
}
mapped_fields = {"company_name": "XX土地房地产资产评估咨询有限公司"}

result = builder.build(
    block=real_block,
    mapped_fields=mapped_fields,
    field_packs={},
    context=context,
)

print(f"  doc_type: {result.doc_type}")
print(f"  mode: {result.metadata.get('mode')}")
print(f"  title_keyword: {result.metadata.get('title_keyword')}")
print(f"  covered_fields: {result.covered_fields}")
print(f"  paragraph_actions: {len(result.render_plan.get('paragraph_actions', []))}")

# ── 5. 调用 writer ──
print("\n=== 5. 调用 ParagraphComposeWriter.write() ===")
writer = ParagraphComposeWriter()
write_result = writer.write(render_plan=result.render_plan, context=context)
print(f"  actions: {len(write_result.actions)}")
print(f"  insertions: {len(write_result.insertions)}")

for action in write_result.actions:
    field = action.field_name
    mode = action.metadata.get("render_mode", "?")
    pidx = action.metadata.get("paragraph_index", "?")
    val_preview = action.value[:60] if action.value else ""
    print(f"  [{mode}] p-{pidx} {field}: {val_preview}...")

# ── 6. 保存结果 ──
print("\n=== 6. 保存测试结果 ===")
result_data = {
    "doc_type": result.doc_type,
    "metadata": result.metadata,
    "covered_fields": result.covered_fields,
    "render_plan": result.render_plan,
    "fill_actions": [
        {
            "anchor_id": a.anchor_id,
            "field_name": a.field_name,
            "value": a.value[:200] + "..." if len(a.value) > 200 else a.value,
            "target_type": a.target_type,
            "status": a.status,
            "metadata": a.metadata,
        }
        for a in write_result.actions
    ],
}
out_path = OUTPUT_DIR / "test_service_plan_result.json"
out_path.write_text(json.dumps(result_data, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"  结果已保存: {out_path}")

# ── 7. 渲染到 docx ──
print("\n=== 7. 渲染到 docx ===")
from app.generation.minimal_docx_editor import MinimalDocxEditor
from app.generation.content_filler import FillAction

tender_path = str(SCRIPT_DIR.parent / "output" / "run_user_20260410" / "招标文件正文.docx")
output_docx = OUTPUT_DIR / "service_plan_test.docx"

# 构造 FillAction 对象列表
fill_actions_objs = write_result.actions  # 已经是 FillAction 对象

# 加载 ordered_template_nodes
ordered_nodes = parsed.get("ordered_template_nodes", [])

editor = MinimalDocxEditor()
editor.render_from_source(
    source_doc_path=tender_path,
    output_path=str(output_docx),
    ordered_template_nodes=ordered_nodes,
    actions=fill_actions_objs,
)
print(f"  docx 已生成: {output_docx}")

# ── 8. 验证 docx 内容 ──
print("\n=== 8. 验证 docx 内容 ===")
from docx import Document
doc = Document(str(output_docx))
print("  服务方案区域 (p-1839 ~ p-1845):")
for i in range(1839, 1850):
    if i < len(doc.paragraphs):
        text = doc.paragraphs[i].text.strip()
        if text:
            print(f"    p-{i}: {text[:100]}{'...' if len(text) > 100 else ''}")
        else:
            print(f"    p-{i}: [空]")

print("\n=== 测试完成 ===")
