# CLAUDE.md — 素材库

---

## 1. 项目结构

| 角色 | 路径 |
|------|------|
| 素材库 Skill（索引/复判/搜索/回写） | `图片素材库skill/` |
| 脚手架（仅迁移/校验） | `../image-material-library/` |
| Manifest 模板 | `../image-material-library/templates/asset_library_manifest.template.json` |

素材库日常操作（建索引、复判、回写、搜索）统一在 skill 目录执行。脚手架仅用于初始化新素材库和迁移校验。

---

## 2. 核心数据流（必须遵守）

```
build_image_registry.py → run_llm_review.py → writeback_review_results.py → search_image_registry.py
       (seed)                  (复判)               (安全回写)                   (检索)

build_text_registry.py → search_text_registry.py
     (文字索引构建)            (文字检索)
```

- **build**：扫描素材库 → 生成 `image_registry.jsonl` + `llm_review_queue.jsonl`
- **build_text**：扫描 `00_公司核心信息/*.md` → 生成 `text_registry.jsonl`（按 section/人员/财务/业绩/分支/证书拆成可搜索记录）
- **review**：对 `needs_review` 记录做 LLM 视觉复判 → 输出到 `llm_review_runs/<batch>/results.jsonl`
- **writeback**：满足安全条件的字段回写到主索引（条件见下方）
- **search**：读取主索引，结构化完整度越高排序越前
- **search_text**：读取文字索引，支持关键词 + 类型过滤（person/financial_year/performance/branch/certificate/section）

**入库全链路必须自动闭环**：build 完成后自动对本次新增的 `needs_review` 记录跑复判 + 回写，不需要手动分步执行。

---

## 3. 安全回写条件

只有同时满足以下所有条件的字段才能自动回写到主索引：

- `reviewed = true`
- `manual_check_required = false`
- `llm_confidence >= 0.95`
- `field_status = confirmed`
- 值不是 `待人工确认 / 待补充 / 待确认`

不满足条件的结果保留在 `llm_review_results.jsonl`，不进入主索引。

---

## 4. 结构化字段数据契约

`image_registry.jsonl` 中 `structured_fields` 的 `field_status` 规则：

- **有真实值** → `confirmed`（下游可用）
- **占位符** → `needs_review`（下游不可用）
- **禁止使用 `seeded` 状态**

当前只正式支持 4 个字段：`doc_title`、`certificate_number`、`issuer`、`valid_to`

当前 doc_type 范围：`management_system_certificate`、`qualification_certificate`、`qualification_notice`、`software_copyright_certificate`、`honor_credit_certificate`、`unknown_qualification`

不要急着扩展更多字段（持证主体、发证日期、等级等），未知证书保守落为 `unknown_qualification` + `needs_review = true`。

---

## 5. 操作规则

### 5.1 目录修改后必须同步索引
任何文件移动/重命名/删除/新增后，自动运行：
```bash
cd 图片素材库skill/scripts && python sync_indexes.py --manifest ../manifest.json --apply --rebuild
```
若修改的是 `00_公司核心信息/*.md` 文字主档，还必须同步重建文字索引：
```bash
cd 图片素材库skill/scripts && python build_text_registry.py --root ".."
```
不需要用户要求，操作完直接执行。如果 skill 检索命中不到原有素材，视为未完成。

### 5.2 脚本修改后必须先编译检查
```bash
python -m py_compile "图片素材库skill/scripts/run_llm_review.py"
```
先过编译再跑真实复判，避免浪费 API 调用。

### 5.3 Manifest 使用
系统只认命令里 `--manifest` 明确传入的文件，不会自动选择。判断当前生效的 manifest 看命令参数或脚本输出的 `manifest_path`。

### 5.4 千问模型必须走 OpenAI SDK
千问端点只兼容 OpenAI 协议。`run_llm_review.py` 检测到 `qwen` 开头模型名时自动切换。`--model` 默认从 manifest 的 `llm_classification.model` 读取。

### 5.5 标书生成取素材必须走 skill
生成标书时需要素材库素材，必须通过"素材库 skill"获取，禁止直接硬编码路径查找文件。

### 5.6 搜索结果中的"待确认"
build 阶段的 `QUALIFICATION_MAP` 对部分证书内置了保守 seed 值（如 `issuer = 待补充`），这不是识别失败。需区分 build 种子值、review 复判值、回写后的 confirmed 值。

### 5.7 升级工具后必须同步更新 SKILL.md 流程并按新流程验证
新增或修改任何工具脚本后，对应 SKILL.md 的工作流程**必须同步更新**，把新工具的使用写成**必须步骤**，不能写"可选"。验证时必须严格按新流程逐步执行，不能走旧流程捷径。**验证标准是产出物质量（如标书内容），不是"管道跑通了"。** 工具能跑 ≠ 功能完成。



---

## 6. 素材入库规范

### 文件命名
- 格式：`证书类型_编号或关键标识[_序号].ext`
- 禁止保留 `_page_N`、`(1)`、`_副本`、`_copy` 后缀
- 多页文件用统一前缀 + `_01`/`_02` 序号
- **人员证书与协会截图必须区分命名**：
  - 证书实体：`{人名}_{证书类型}.ext`（如 `张三_房地产估价师注册证书.png`）
  - 协会查验截图：`{人名}_协会查验截图_{证书简称}.ext`（如 `张三_协会查验截图_房地产估价师.png`）
  - 禁止用 `_02` 后缀把协会截图伪装成证书分页

### 子目录归类
新素材必须放入对应子目录，不能散落在一级分类根目录。规则通过 `auto_classify_by_content.py` 的 `SUB_CATEGORY_RULES` 控制：

| 一级分类 | 归类逻辑 |
|----------|----------|
| 04_财务报告 | 年份目录 → `已调整/`（默认版本）或 `未调整/` |
| 07_资质证书 | 按证书类型（土地评估/ISO认证/...），分公司放 `分公司_XX/` 子目录 |
| 业绩合同 | 按客户类型（A_总行六大行/B_总行股份行/...） |
| 评估报告 | 按类型（01_房产类/02_土地类/...） |
| 制度文件 | 按类别（01_行政管理制度/ 至 06_质量管理制度/） |
| 人员 | 按姓名（11_人员简历及证书/{人名}/） |

### 入库后必须完成
1. 在 references 主题分册 md 中写入推荐图路径、结构化语义、使用规则
2. 重建索引（`build_image_registry.py`）→ 自动触发 review → writeback
3. 用关键词搜索验证 skill 能命中新文件

### LLM 分类
- 模型：`qwen3.5-plus`，配置在 `manifest.json` 的 `llm_classification` 字段
- 运行：`python scripts/run_llm_classification.py --manifest manifest.json`

---

## 7. 验证命令参考

```bash
# 1. 验证 manifest（脚手架工具）
python "../image-material-library/scripts/verify_library_setup.py" --manifest "<manifest_path>"

# 2. 重建图片索引（素材库 skill）
python "图片素材库skill/scripts/build_image_registry.py" --manifest "<manifest_path>"

# 3. 重建文字索引（素材库 skill）
python "图片素材库skill/scripts/build_text_registry.py" --root "."

# 4. 小批量复判（素材库 skill）
python "图片素材库skill/scripts/run_llm_review.py" --manifest "<manifest_path>" --usage-type "资质证书" --priority high --limit 3

# 5. 安全回写（素材库 skill）
python "图片素材库skill/scripts/writeback_review_results.py" --manifest "<manifest_path>" --batch-dir "<batch_dir>"

# 6. 图片搜索验证（素材库 skill）
python "图片素材库skill/scripts/search_image_registry.py" --manifest "<manifest_path>" --query "<关键词>"

# 7. 文字搜索验证（素材库 skill）
python "图片素材库skill/scripts/search_text_registry.py" --query "<关键词>" --root "."
# 支持 --type 过滤: person, person_roster, financial_year, performance, branch, certificate, section
# 支持 --source 过滤来源文件名
```

---

## 8. 开发方向

**当前主线：高价值类型先闭环（build → review → writeback → search），已知稳定结构化，未知明确待人工确认。**

- 第一优先：收稳资质证书（优化 conflicted 处理、抽样核验、细化回写规则）
- 第二优先：扩展到信用截图
- 暂不做：全库全字段结构化、低频图片复杂抽取、大而全 schema
