# 改造提案：让课程质量由流程决定，而不是由模型决定

> 致：neon（实施者）
> 基线：`main@1a2fe10`（v0.2.0 之后的长课/预算版本）
> 状态：待实施
> 背景证据：`delivered-course/`（芯片全流程 14 天课）在现有全部门禁 **通过** 的情况下，人工审读发现 ≈19/42 题解析与选项错位、≥7 处事实错误、Day8 q3 考未教内容、约半数干扰项荒谬、练习无答案。现有 80+ 测试全部通过。

---

## 0. 问题诊断

现在的流程本质上是 **“一个模型一次性写完整份 plan.json → 程序只查形状”**：

```mermaid
flowchart LR
  M["作者模型（一次写完）"] --> P["plan.json"] --> V["validate_plan：形状"] --> L["lint_pedagogy：答案位置/复习间隔/映射存在"] --> B["build_course：出页面"]
```

因此：

1. **质量上限 = 作者模型的单次输出质量**。程序检查的全是“有没有”，不查“对不对”。
2. **最容易出错的环节交给了模型手工完成**：挪动正确答案位置（导致解析错位）、手算数值、自评覆盖。
3. **复核是可选的**：`--review` 不传时 `content_review_status: not_performed` 仍能生成正式课程。
4. **没有反例基准**：没有“已知坏课程必须被拦下”的回归集，所以无法衡量换模型后质量是变好还是变坏。

## 1. 设计原则（所有改动都要满足）

| # | 原则 | 含义 |
|---|---|---|
| P1 | **能算的不让模型写** | 选项打乱、正确索引、数值答案、干扰项数值、题量/时间配比、练习答案 → 全部由脚本产生或复算。 |
| P2 | **一步只做一件窄事** | 写课拆成可单独检查的小阶段，每阶段产物落盘、带指纹，下一步只读上一步产物。 |
| P3 | **生成与核验分离** | 写题者不能给自己判卷；核验者看不到标准答案（盲答）。推荐核验用与作者**不同的模型**。 |
| P4 | **事实必须挂证据** | 关键断言/数字链接到可定位的原文摘录；程序能机械检查“摘录真的在来源里”“数字真的在摘录里”。 |
| P5 | **门禁默认关闭** | 正式交付必须通过内容复核；只有显式 `--draft` 才能跳过，并在页面与报告中标“草稿”。 |
| P6 | **用反例衡量** | 维护一组已知缺陷课程，任何改动后都必须仍能全部拦截；新模型上线先跑基准。 |
| P7 | **向后兼容** | `schema_version: 1` 的旧课程照常构建；新字段走 `schema_version: 2`，读取时可把 v1 升级到内存中的 v2。 |

## 2. 目标流程

```mermaid
flowchart TD
  S0["S0 资料清点与证据卡 evidence.json"] --> S1["S1 知识点图 concepts.json"]
  S1 --> S2["S2 课次大纲 outline.json"]
  S2 --> S3["S3 正文写作（每批≤3课）"]
  S3 --> S4["S4 出题（题干+正确项+误解型干扰项）"]
  S4 --> C["程序编译 compile_items.py：打乱/复算/配比"]
  C --> R1["R1 盲答核验（不看答案）"]
  C --> R2["R2 事实核验（对照证据卡）"]
  C --> R3["R3 仅凭本课正文作答（先教后考）"]
  R1 --> G["quality_gate.py 汇总"]
  R2 --> G
  R3 --> G
  G -->|全部通过| B["build_course.py 正式课程"]
  G -->|有未决项| F["退回 S3/S4 修订"] --> C
```

S0–S4 是“作者角色”，R1–R3 是“核验角色”，C 与 G 是纯程序。模型只在小任务里发挥，且每一步都有程序或另一角色兜底。

---

## 3. 具体改动清单

按优先级分 4 个阶段。每项都写明文件、要做什么、验收标准。**每个阶段独立可合并、独立可发布。**

### 阶段 A：用程序消灭机械性错误（最高优先级，纯程序，无需模型参与）

#### A1. 题目 schema v2：选项与解析绑定

文件：`references/plan-schema.md`、`scripts/validate_plan.py`、新建 `scripts/schema_upgrade.py`

```json
{
  "id": "q1",
  "type": "single",
  "level": "apply",
  "concepts": ["sta-setup"],
  "taught_in": {"lesson": "day-005", "section": 1},
  "prompt": "……",
  "answer": {"text": "0.28 ns", "why": "2.00+0.10−(0.15+1.55+0.12)=0.28"},
  "distractors": [
    {"text": "0.08 ns", "misconception": "skew-sign-flip", "why": "把捕获端晚到当作扣减"},
    {"text": "0.43 ns", "misconception": "omit-tcq", "why": "漏掉了发送端 T_cq"},
    {"text": "0.40 ns", "misconception": "omit-tsetup", "why": "漏掉了接收端 T_setup"}
  ]
}
```

- 作者**只写** `answer` + `distractors`，不写 `options`/`correct_index`。
- `misconception` 必填，值为短 slug；同题内不重复。
- `level` ∈ `recall|understand|apply|analyze`。
- `taught_in` 指向题目所考内容实际讲解的课与节（供 A4、R3 使用）。
- `schema_upgrade.py`：v1 → v2 内存转换（`correct_index` 那项变 `answer`，其余变 `distractors`，`misconception` 填 `"legacy-unspecified"` 并产生 warning）。

验收：v1 示例课程、baseline、stem-example 仍可构建且字节不变（`tools/check_examples.py` 通过）；v2 缺 `misconception`/`level` 时 `validate_plan` 报错。

#### A2. 程序确定性打乱

文件：新建 `scripts/compile_items.py`，在 `build_course.py`/`build_learning_site.py` 中调用。

- 以 `sha256(course.id + lesson.id + question.id)` 为种子打乱，输出浏览器需要的 v1 形状（`options`、`correct_index`、`explanations`），**app.js 不需要改**。
- 打乱后整门课答案位置分布由程序保证：同选项数题目中任一位置占比 ≤ 40%，不出现 ≥4 连同位。达不到时换种子盐（最多 N 次，盐值写入报告以便复现）。
- lint 中 `answer_position_*` 三条规则对 v2 课程不再需要作者处理（保留给 v1）。

验收：同一输入两次编译字节一致；单测覆盖“选项—解析始终同步”（构造 100 道题随机打乱后逐项断言 `explanations[i]` 来自同一对象）。

#### A3. 数值题由程序计算

文件：`compile_items.py`、新建 `scripts/safe_calc.py`

```json
{
  "type": "numeric_choice",
  "params": {"T_clk": 2.00, "T_skew": 0.10, "T_cq": 0.15, "T_dmax": 1.55, "T_su": 0.12},
  "unit": "ns", "round": 2,
  "answer": {"expr": "T_clk + T_skew - (T_cq + T_dmax + T_su)", "why": "……"},
  "distractors": [
    {"expr": "T_clk - T_skew - (T_cq + T_dmax + T_su)", "misconception": "skew-sign-flip", "why": "……"},
    {"expr": "T_clk + T_skew - (T_dmax + T_su)", "misconception": "omit-tcq", "why": "……"}
  ]
}
```

- `safe_calc.py`：基于 `ast` 白名单（数字、变量、+−×÷、`**`、`sqrt/exp/log/min/max`），禁止属性访问与调用其他函数。
- 编译时算出各选项文本；**任两项四舍五入后相同 → error**（干扰项失效）；答案与作者在正文例题里写的数值冲突 → error。
- `practice` 升级为对象：`{"prompt": "...", "params": {...}, "answer_expr": "...", "solution_steps": ["..."]}`，答案由程序算并在页面“查看参考解答”中显示（app.js 需加一个折叠区）。

验收：对芯片课 Day1 动态功耗、Day5 Slack、Day14 良率三类题写成 v2 后程序复算全部正确；构造一题 distractor 与 answer 相等的用例必须报错。

#### A4. 新增确定性 lint 规则

文件：`scripts/lint_pedagogy.py`（+ `test_pedagogy.py` 对应用例）

| code | 级别 | 规则 |
|---|---|---|
| `explanation_mismatch` | error | （v1 课程）正确项解析以“错误/并非/而非/不是/不能”开头，或包含其他选项前 6 字 → 报错。v2 结构上不可能发生，规则只为旧课程兜底。 |
| `taught_before_tested` | error | 题目 `taught_in` 指向的课 > 本课；或题干+正确项中的关键术语（≥2 字的中文词/英文缩写，取 `concepts` 对应的 `terms`）在本课及之前课的 sections 中一次都没出现。 |
| `practice_without_answer` | error | `practice` 存在但没有 `answer_expr` 或 `solution_steps`。 |
| `quiz_time_mismatch` | warning | `quiz` 分钟 < 门槛题数 × 1.0（可配置 `--minutes-per-question`）。 |
| `level_distribution` | warning | 每课 recall 占比 > 40%，或整课没有 apply 及以上。 |
| `lesson_question_count` | warning | 门槛题 < `max(3, 目标数×2)`。 |
| `implausible_distractor` | warning | 干扰项长度 < 正确项 40%，或命中可配置荒谬词表（`references/implausible-terms.txt`）。 |
| `unsourced_number` | warning | 正文/例题中出现百分比、倍数、年份、带单位精确数且该句未通过 `evidence` 引用（见 B1）。 |
| `assessment_concentration` | warning | 目标映射中所有 `assessed_by` 都是 q1，或核心目标仅 1 题评估。 |

验收：把 `delivered-course/plan.json` 放入 `evals/negative/chip-course-v1/`，lint 至少报出：`explanation_mismatch` ≥ 10 处、`taught_before_tested`（Day8 q3）、`practice_without_answer` 14 处、`implausible_distractor` ≥ 10 处。

### 阶段 B：证据先行，事实可机械核对

#### B1. 证据卡 `evidence.json`

文件：新建 `references/evidence-standard.md`、`scripts/check_evidence.py`

```json
{
  "plan_sha256": "...",
  "cards": [{
    "id": "ev-sync-mtbf",
    "source_id": "src-cummings-cdc",
    "locator": "p.3 §2.2",
    "quote": "Adding a second flip-flop … greatly increases the MTBF",
    "claim": "双触发器同步器显著提高 MTBF",
    "numbers": []
  }]
}
```

- `sections[].claims[]`：`{"text": "...", "evidence": ["ev-sync-mtbf"]}`，或在 body 中用 `[[ev-sync-mtbf]]` 行内标记（编译时剥除，页面显示为可展开的“来源”角标）。
- `check_evidence.py`：
  - 来源有本地文件（`path`）时：`quote` 归一化（去空白/全半角）后必须是来源文本的子串 → 否则 error（**这一条完全不依赖模型**）。
  - 来源为 URL 且宿主环境可抓取时：缓存抓取文本到 `sources-cache/` 再做同样检查；不能抓取则标记 `quote_unverified` warning。
  - `claim` 中出现的每个数字必须出现在 `quote` 中（数值归一化后比较）→ 否则 error。
  - 标注 `"illustrative": true` 的示意数字允许无证据，但页面必须显示“示意”。
- SKILL.md 第 1 节改为：**先产出 evidence.json，再写正文**；不允许“书名+章节范围”作为唯一来源定位。

验收：芯片课按新规则重做时，Day7 MTBF 表述若写成“降低”，`claim` 与 `quote` 方向不一致会在 R2 被拦；仅凭书名、无 quote 的来源直接报错。

#### B2. 知识点图 `concepts.json`

```json
{"concepts": [{"id": "sta-setup", "name": "建立时间检查", "terms": ["Setup", "建立时间", "T_setup"], "prereq": ["ff-timing"], "evidence": ["ev-sta-1"]}]}
```

- lesson 与 question 通过 `concepts` 引用；lint 检查：课次顺序满足 prereq 拓扑序；每个 core 概念有教、练、考、复习四类定位（可替代目前手写的 goal-map 大部分内容，goal-map 由程序从 concepts 派生）。
- `terms` 供 A4 `taught_before_tested` 使用。

### 阶段 C：独立核验角色 + 强制门禁

#### C1. 三类核验任务（模型执行，程序汇总）

文件：新建 `references/review-roles.md`（含每个角色的完整提示词模板）、`scripts/make_review_packets.py`、`scripts/quality_gate.py`

`make_review_packets.py` 从编译后的课程生成**互相隔离**的核验包（JSONL，一行一题/一节）：

| 角色 | 输入（只给这些） | 输出 | 判定 |
|---|---|---|---|
| **R1 盲答** | 题干 + 打乱后的选项（**无答案、无解析**） | 选择 + 置信度 + “是否存在第二个可辩护答案” | 与 `correct_index` 不一致、或报告多解 → 待处理 |
| **R2 事实核验** | 每条 claim / 正确项解析 + 对应证据卡 quote | supported / contradicted / not_in_evidence | 非 supported → 待处理 |
| **R3 先教后考** | **仅**本课及之前课的 sections 文本 + 题目 | 能否仅凭这些文本作答 + 选择 | 不能作答或答错 → 待处理 |
| R4 解析对齐（v1 兜底） | 单个“选项 + 解析”对 | 解析是否在解释这个选项 | 否 → 待处理 |

- 每条核验结果带 `plan_sha256`、`packet_id`、`reviewer_model`；`quality_gate.py` 拒绝指纹不符或缺包的结果。
- **推荐 R1/R2 使用与作者不同的模型**，`quality_gate.py` 在 `reviewer_model == author_model` 时给 warning（作者模型记录在 `run.json`）。
- 两个独立 R1 结果不一致时视为“题目歧义”，强制修订。

#### C2. 门禁默认开启

文件：`scripts/build_course.py`

- 新增必需参数 `--quality-gate /path/quality-gate.json`（由 `quality_gate.py` 生成）。其中任一项 `open` → 拒绝生成。
- 新增 `--draft`：允许跳过 C1，但 `delivery_status: draft`，页面顶部显示“草稿：内容未经独立核验”横幅（app.js + style.css 小改）。
- `delivery-report.json` 增加统计：盲答一致率、证据覆盖率、各 lint code 计数、`reviewer_model`/`author_model`。

验收：对芯片课，R1/R4 能稳定标出解析错位题；不传 `--quality-gate` 也不传 `--draft` 时 `build_course.py` 退出码 2。

### 阶段 D：题量结构与基准

#### D1. 三层题量

- lesson 新增：`questions`（门槛，计入通过，默认 4–6 题，按目标数×2 推荐）、`practice_pool`（加练，不计入通过，默认 6–10 题）、`review_pull`（复习抽题规则，如 `{"from": [-1, -3, -7], "count": 3, "prefer": "wrong"}`）。
- app.js：答错门槛题后推送 `practice_pool` 中同 `concepts`/同 `misconception` 的变式；首页显示“今日复习 N 题”（从历史错题与 `review_pull` 抽）。复习与加练单独计数，不影响“唯一答题数”的既有口径（遵守 dashboard-standard 中的去重规则）。
- Day7/Day14 这类复盘课支持 `checkpoint: true`，门槛题上限放宽到 20。
- 预算：`estimate.json` 的 quiz 分钟按门槛题数计算；加练与复习标为可选，不占每日硬预算。
- SKILL.md 第 54 行“默认每课3道单选题”改为上述规则。

验收：`test_runtime.cjs` 新增：错题推送变式、复习抽题去重、加练不改变通过状态、旧备份导入兼容。

#### D2. 质量基准集（衡量“换模型”的影响）

目录：`evals/quality-bench/`

- `negative/`：已知缺陷课程（至少：芯片课原版；人为注入的解析错位、答案计算错误、未教先考、荒谬干扰项、无来源数字、事实反转各 1 份）。每份附 `expected-findings.json`。
- `positive/`：经人工复核的高质量小课 2–3 份（可用已有 SI/Python 课程按 v2 重写）。
- `evals/run_quality_bench.py`：对每份运行 A/B 阶段全部确定性检查，断言 negative 全部被拦、positive 无 error；输出召回率表。加入 CI。
- `docs/model-comparison.md`（可选）：同一份输入资料、同一流程，用不同作者模型各生成一次，对比 delivery-report 中的统计指标。**目标是让不同模型产物的指标差距明显小于现在**——这就是“流程决定质量”的量化证据。

---

## 4. SKILL.md 工作流改写要点

把第 3–4 节改写为分阶段，每步一个产物、一个检查命令：

```text
S0 evidence.json      → check_evidence.py
S1 concepts.json      → lint（拓扑/覆盖）
S2 outline.json       → budget_evidence.py（沿用）
S3 正文（每批≤3课）    → validate_plan.py + check_evidence.py
S4 题目（每批≤3课）    → compile_items.py（打乱/复算/配比）+ lint
R1–R3 核验包          → make_review_packets.py → 交给核验角色（建议不同模型）
G  quality_gate.py    → build_course.py --quality-gate …
```

并明确写入：
- 作者不得手写 `options`/`correct_index`（v2）。
- 作者不得手算数值答案，统一用 `expr`。
- 没有 quote 的事实不得写成确定陈述；示意数字必须标注。
- 文风：禁止“必死/暴毙/至高艺术”类夸张修辞（加入 `implausible-terms.txt` 同目录的 `hype-terms.txt`，lint warning）。

## 5. 非目标（本轮不做）

- 不实现论述/代码题自动评分。
- 不承诺 `facts_verified: true`；核验结论仍按“范围 + 版本 + 核验者”记录。
- 不内置联网抓取；URL 证据核对依赖宿主可用工具，不可用时降级为 warning。

## 6. 交付与验收总表

| 阶段 | 必须通过 |
|---|---|
| A | 现有全部测试 + `check_examples.py` 字节不变；新单测：打乱同步、safe_calc 白名单、数值去重；芯片课进入 negative 集并被 A4 规则拦截 |
| B | `check_evidence.py` 单测：quote 子串、数字一致、示意标注；SKILL.md 来源规则更新 |
| C | 无门禁文件时 build 失败；`--draft` 横幅；quality_gate 指纹校验单测 |
| D | runtime 测试新增 4 类；quality-bench 进 CI 且 negative 召回 100% |

每阶段一个 PR，PR 描述列出：改动文件、新增/修改的 lint code、兼容性说明、基准结果。更新 `CHANGELOG.md` 与 `docs/implementation-status.md`。

## 7. 给 neon 的启动指令（可直接复制）

> 请阅读 `docs/proposals/model-independent-quality.md`，从**阶段 A** 开始实施（A1→A2→A3→A4 顺序）。约束：保持 `schema_version: 1` 课程完全兼容，`tools/check_examples.py` 必须字节一致；每完成一个子项运行
> `python3 -m unittest discover -s knowledge-to-plan/scripts -p 'test_*.py'`、`node knowledge-to-plan/scripts/test_runtime.cjs`、`python3 evals/check_evals.py`、`python3 evals/check_long_course.py`、`python3 tools/check_examples.py`。
> 把 `delivered-course/plan.json` 复制到 `evals/quality-bench/negative/chip-course-v1/` 作为第一个反例，并写 `expected-findings.json`。阶段 A 完成后停下，汇报：改动文件清单、新增 lint code 及其在芯片课上的命中数、所有测试结果，再等待确认进入阶段 B。
