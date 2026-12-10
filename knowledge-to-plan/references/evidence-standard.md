# 证据卡与概念图规范（S0–S1）

编写正式课程正文与题目之前，先按本规范固化事实证据卡（`evidence.json`）与知识点依赖图（`concepts.json`）。不允许仅把“书名 + 章节范围”作为唯一来源定位。

## 1. 证据卡 `evidence.json`

```json
{
  "schema_version": 1,
  "plan_sha256": "可选；在 plan.json 定稿后绑定",
  "cards": [
    {
      "id": "ev-sync-mtbf",
      "source_id": "src-cummings-cdc",
      "locator": "p.3 §2.2",
      "quote": "Adding a second flip-flop ... greatly increases the MTBF",
      "claim": "双触发器同步器显著提高 MTBF",
      "numbers": [],
      "illustrative": false
    }
  ]
}
```

校验脚本 `check_evidence.py` 自动检查：
- **来源真实定位**：`source_id` 必须存在；非示意卡片必须提供 `locator`（明确页码、节号或段落）与原文摘录 `quote`。
- **本地文本子串核对**：若来源 `path` 指向本地文件（或提供了 `--cache-dir` 缓存的网页文本），`quote` 归一化后（按 `...`/`…` 切分）必须按顺序出现在原文中，否则阻断。
- **数字一致性核对**：非示意卡片中，`claim` 里出现的所有阿拉伯数字（不含“第N天/第N课”序号）都必须出现在 `quote`（或经核对在 `quote` 中存在的 `numbers`）内，防止作者模型编造数字。
- **示意数字标注**：虚构例题/算例数字可将 `illustrative` 设为 `true`，但需在 `claim`/`locator` 中明确注明“示意”，且正文中也需标明为示意。

在 `schema_version: 2` 正文中可通过 `sections[].claims[]` 或行内 `[[ev-id]]` 引用证据卡；编译时自动剥除 `[[ev-id]]` 标记，并在页面中提供可展开的“事实依据与摘录”列表。

## 2. 知识点依赖图 `concepts.json`

```json
{
  "schema_version": 1,
  "concepts": [
    {
      "id": "sta-setup",
      "name": "建立时间检查与裕量",
      "goal_id": "sta-goal",
      "terms": ["Setup", "建立时间", "T_clk", "Slack"],
      "core": true,
      "prereq": ["ff-timing"],
      "evidence": ["ev-sta-1"]
    }
  ]
}
```

校验脚本 `check_concepts.py` 自动检查：
- `prereq` 无环且全部依赖已定义概念；
- **先修拓扑序**：若概念 B 依赖 A，则首次讲解 B 的课次不得早于首次讲解 A 的课次；
- **先教后考术语支持**：`terms` 列表提供给 `lint_pedagogy.py`，检查每道题所考概念的关键术语是否确已在本课或之前课次的正文中出现；
- **派生 `goal-map.json`**：传入 `--derive-goal-map` 可由程序从 `concepts.json` 与 `plan.json` 自动生成并绑定 `goal-map.json`，减少手工维护失误。
