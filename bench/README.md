# 基准集

人工核对过的定理列表，用来给卡片打分。第一版目标约 100 条：分析 50 条、线性代数 50 条。

**现在还没有条目。** 每一条都要有人对着原文核对过，不能用模型生成。

## 条目格式

每个领域一个 JSONL 文件（`analysis.jsonl`、`linear_algebra.jsonl`），一行一条：

```json
{
  "id": "la-001",
  "domain": "linear_algebra",
  "query": "a linear map between spaces of the same finite dimension is injective iff surjective",
  "query_type": "natural",
  "expected": {
    "source": {"type": "textbook", "id": "...", "label": "Theorem ..."},
    "hypotheses": ["...", "..."],
    "lean": "LinearMap.injective_iff_surjective_of_finrank_eq_finrank"
  },
  "trap": "Mathlib's version is stated for division rings, more general than most textbooks",
  "checked_by": "your-github-name",
  "checked_on": "2026-12-09"
}
```

上面这条只演示格式，出处和 Lean 名都没有核对过。

- `query_type`：`natural`（自然语言）、`latex`（公式）或 `lean`（Lean 目标）。
- `expected.hypotheses`：完整的假设列表，包括藏在全局约定里的。
- `trap`：这条容易出错的地方，比如漏掉的假设、Mathlib 版本更一般、同名定理有多个版本。可以不写。

## 指标

见 [docs/design.md](../docs/design.md#卡片质量评测)：召回@5、出处准确率、假设完整率、Lean 对应准确率、核验诚实度。评测脚本还没写。
