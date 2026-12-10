# 独立核验角色与门禁规范（R1–R4）

正式课程的交付必须由**作者之外的独立核验角色**基于隔离核验包完成审查，并经 `quality_gate.py` 汇总通过后才可由 `build_course.py` 交付。推荐至少为 R1/R2 更换与作者不同的模型。

## 1. 生成隔离核验包

```bash
python3 <skill-dir>/scripts/make_review_packets.py \
  --plan /abs/plan.json \
  --evidence /abs/evidence.json \
  --output /abs/packets \
  --overwrite
```

输出文件严禁包含标准答案或解析（R1/R3 严格盲测）：
- `r1_blind_solve.jsonl`：仅题干与程序打乱后的选项（无 `correct_index`、无 `explanations`）。
- `r2_fact_check.jsonl`：待核对断言及其绑定的 `evidence.json` 原文摘录。
- `r3_taught_in_lesson.jsonl`：仅第 1 至本课的 `sections` 与 `takeaways` 正文及题目，用于检验“是否先教后考”。
- `r4_explanation_align.jsonl`：题干 + 单个选项 + 对应解析，用于不看正确标号独立判断立场与对齐性（旧版 v1 课程兜底尤佳）。

## 2. 核验角色提示词与输出格式（JSONL）

### R1 盲答核验（Blind Solver）
> 你是一名独立审题员。下面每条数据只含 `prompt` 和打乱后的 `options`。在不参考外部答案的情况下作答；若发现存在两个及以上都可辩护的正确选项，将 `ambiguous` 设为 `true`。按每行一条 JSON 输出：
> `{"packet_id": "...", "plan_sha256": "...", "reviewer_model": "<你的模型名>", "selected_index": 0, "confidence": "high|medium|low", "ambiguous": false, "rationale": "..."}`

### R2 事实核验（Evidence Checker）
> 只对比 `statement` 与给出的 `evidence[].quote`。如果摘录明确支持断言，填 `"supported"`；如果矛盾（含数字或结论方向相反），填 `"contradicted"`；如果摘录不足以支持断言，填 `"not_in_evidence"`。不得靠记忆补全证据中不存在的事实。输出：
> `{"packet_id": "...", "plan_sha256": "...", "reviewer_model": "<你的模型名>", "verdict": "supported|contradicted|not_in_evidence", "reason": "..."}`

### R3 先教后考核验（Scope/Prerequisite Checker）
> **仅根据**本条提供的 `context_text`（不要使用你的课外先验知识）回答题目。如果 `context_text` 缺少回答该题所需的定义、公式或背景，必须将 `answerable_from_text` 设为 `false` 并填写 `missing_concept`。输出：
> `{"packet_id": "...", "plan_sha256": "...", "reviewer_model": "<你的模型名>", "answerable_from_text": true, "selected_index": 0, "missing_concept": ""}`

### R4 解析对齐核验（Explanation Aligner）
> 阅读 `prompt`、`option` 和 `explanation`。判断该解析是否在解释这一选项（`aligned`），并判断解析的立场是支持该选项正确（`supports_option`）还是驳斥该选项错误（`refutes_option`）。输出：
> `{"packet_id": "...", "plan_sha256": "...", "reviewer_model": "<你的模型名>", "aligned": true, "stance": "supports_option|refutes_option|unclear", "reason": "..."}`

## 3. 汇总门禁与交付

```bash
python3 <skill-dir>/scripts/quality_gate.py \
  --plan /abs/plan.json \
  --packets-manifest /abs/packets/manifest.json \
  --reviews /abs/r1.jsonl /abs/r2.jsonl /abs/r3.jsonl \
  --evidence /abs/evidence.json \
  --concepts /abs/concepts.json \
  --goal-map /abs/goal-map.json \
  --author-model "<作者模型>" \
  --output /abs/quality-gate.json
```

`quality_gate.py` 存在任意 `open_issues`（包括盲答不匹配、R1 双人/双模型分歧、歧义题、R2 不支持、R3 未教先考、指纹过期或任何确定性 `error`）时退出码为 2，`build_course.py` 拒绝交付。

如果用户显式要求先看未核验草稿，必须在 `build_course.py` 传入 `--draft`；页面顶部将强制显示“草稿：内容未经独立核验”横幅，且 `delivery_status` 标记为 `draft`。
