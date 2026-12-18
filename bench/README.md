# 基准集

核对过的定理列表，用来给卡片打分。第一版目标约 100 条：分析 50 条、线性代数 50 条。

现有 100 条：分析 50 条、线性代数 50 条，都由 Claude 起草，核对人记在各条的 `checked_by`。正式文件里的每一条都要核对过，没核对的先放 `drafts/`，见下文。

- **an-001..015、la-001..015（30 条）：** 有人核对过，共 64 个 Mathlib 名字，逐条对照 Mathlib 文档（commit `6b0789bd`，2026-12-12）核对过类型、陈述、假设和 `trap`（la-005 的 `Matrix.invertibleEquivDetInvertible` 是判第一次评测时补的，对照的是 `5948a652`）。
- **an-016..050、la-016..050（70 条）：** 2026-12-17 起草。每个 `lean` 名字和 `trap` 里提到的名字都对照 Mathlib commit `863b4fa6`（2026-12-16）的源码查过存在、没被弃用；#42 里标出的条目由 libinyam 定了判定口径。`checked_by` 是 `claude (AI, adversarial x3)`：核对的是 AI，做了三轮对抗审核（见下文“AI 对抗审核”），没有人逐条看过。libinyam 在 2026-12-18 决定把它们从 `drafts/` 移进正式文件。

## 条目格式

每个领域一个 JSONL 文件（`analysis.jsonl`、`linear_algebra.jsonl`），一行一条：

```json
{
  "id": "la-001",
  "domain": "linear_algebra",
  "query": "a linear map between spaces of the same finite dimension is injective iff surjective",
  "query_type": "natural",
  "expected": {
    "statement": "A linear map between finite-dimensional spaces of the same dimension is injective iff it is surjective.",
    "source": {"type": "lean", "id": "mathlib4/LinearMap.injective_iff_surjective_of_finrank_eq_finrank", "title": "Mathlib.LinearAlgebra.FiniteDimensional.Lemmas", "url": "https://leanprover-community.github.io/mathlib4_docs/Mathlib/LinearAlgebra/FiniteDimensional/Lemmas.html#LinearMap.injective_iff_surjective_of_finrank_eq_finrank"},
    "hypotheses": ["...", "..."],
    "lean": ["LinearMap.injective_iff_surjective_of_finrank_eq_finrank"]
  },
  "trap": "Mathlib's version is stated for division rings, more general than most textbooks",
  "checked_by": "your-github-name",
  "checked_on": "2026-12-09"
}
```

上面这条只演示格式。

- `query_type`：`natural`（自然语言）、`latex`（公式）或 `lean`（Lean 目标）。
- `expected.source`：`lean` 列表里第一个名字在 Mathlib 文档里的页面，`title` 是它所在的模块，`url` 是页面地址加上 `#` 和名字。不写教材章节：凭记忆写容易错，也没法自动核对。`mathcite bench sources` 会打开每个页面，查这个名字在不在。
- `expected.statement`：一句参考陈述。评测时拿它判断论文、论坛这类没有 Lean 名的结果算不算命中。
- `expected.hypotheses`：完整的假设列表，包括藏在全局约定里的（比如“实值函数”“在 ℝⁿ 里”）。口径：写 `statement` 需要的教材层面的条件，常见推广可以在括号里注明，如 “over a field (or a division ring)”；Mathlib 特有的推广（类型类、半范数空间等）写进 `trap`。
- `expected.lean`：算作命中的 Mathlib 名字，列表里任何一个出现都算。Mathlib 常把一条定理拆成几条（比如存在和唯一），或者分别给矩阵版和线性映射版。收哪些按下面的“判定口径”。名字要在当前 Mathlib 里查得到，旧名写进 `trap`。编译器自动生成的实例名（`inst…`）不收：类型类参数一变，名字就变。
- `trap`：这条容易出错的地方，比如漏掉的假设、Mathlib 版本更一般、同名定理有多个版本，以及哪些说法算或者不算命中。可以不写。

## 判定口径

一条结果算不算命中，Lean 名字和论文、论坛的陈述都按这里判。条目的 `trap` 里单独写明的，以 `trap` 为准。

- **更一般的版本，算。** 同一条定理放在更一般的空间、子集或系数环上，取特殊参数或特殊情形就直接得到 `statement` 的。比如 an-012 的 `Real.tendsto_atTop_csSup_of_monotoneOn_bddAbove_nat_Ici` 只要求从第 k 项起单调，取 k = 0 就是教科书的说法。
- **条件更强的特例或退化推论，不算。** 比如 la-002 只讲 V → V、la-007 只讲实对称矩阵、an-013 只讲非负函数、an-015 要求 `g'(a) ≠ 0` 的整邻域版。an-009 和 an-014 的光滑版是例外，写在它们的 `trap` 里。
- **另一条有自己名字的定理，不算**，哪怕取特殊情形能推出 `statement`。比如用拉格朗日中值定理答罗尔定理（an-005），用柯西中值定理答中值定理（an-004），用 Hölder 不等式答 Cauchy–Schwarz（la-014）。这是第一条的例外。
- **只证了一半，看这一半是不是这条定理特有的内容。** 讲的是这条定理自己的对象或过程，算，没用到定理的全部假设也算，比如 la-026 的 `span_gramSchmidt` 不要求线性无关；到处都成立的一般事实，不算，比如 la-029 的 `orthogonal_disjoint` 对任何子空间都成立。
- **只省略了文献里默认的约定，算。** 比如没写度量空间非空、没写两个向量空间在同一个域上。这里测的是有没有找到这条定理；假设写得全不全是另一个指标（假设完整率）。
- **陈述残缺，要看还读不读得出这条定理。** 抽取时丢了关键的逻辑词、意思变了的（比如丢了 iff），或者要靠论文前文的假设才知道在说什么的（比如“在假设 (A1)–(A3) 下”），不算，在 `note` 里写原因。只是 LaTeX 宏没展开（`\R`、`\norm{x}`），不影响读懂的，算。

### 2026-12-17 审核时补的口径

下面几条是对抗审核里裁判定下的，判草稿和召回结果都按它们来。

- **只对某个域成立。** `statement` 明说对更大的系数域（比如“ℝ 或 ℂ”）成立，只讲 ℝ 或只讲 ℂ 的结果不算；`statement` 没提域，只讲一个域的算；`query` 自己指定了域，讲那个域的算。
- **结论少了一部分。** `trap` 允许，或者缺的部分一行就推出来的，算；缺的是实质内容（比如“是 f 的多项式”），不算。
- **正则性稍强。** 比 `statement` 多要一点光滑性或可微性的，不算，除非 `trap` 接受；取参数特例就得到 `statement` 的更一般版本，算。
- **换了结构。** max-plus 代数、非标准分析里的 *G、综合微分几何的 R、离散微积分这类不同的数学结构，不算；非标准分析书里讲普通实数的陈述照常判；只有一个次数的分次空间算作更一般的版本。
- **def 算不算。** 一个 def 同时满足三条才算：假设不比 `statement` 多；它构造的就是定理说的那个对象（看定义体和 rfl、simp 引理）；它的类型加上不带额外假设的配套引理就是定理的结论。只是展开 def 的 simp 引理不算；对任意输入陈述结论的引理按普通定理判。

## 草稿（`drafts/`）

还没核对的新条目先放在 `drafts/analysis.jsonl` 或 `drafts/linear_algebra.jsonl`（正式评测不会读）。核对一条：

1. 看 `statement`、`hypotheses`，补上 `source`（`lean` 第一个名字的文档页，见上文）。
2. 点开 Lean 名在 Mathlib 文档里的页面，看它说的是不是这条定理，`trap` 写得对不对。
3. 填 `checked_by`、`checked_on`，把这一行移到上一级目录的 `analysis.jsonl` 或 `linear_algebra.jsonl`。

## AI 对抗审核

70 条草稿和它们的 127 条 TheoremSearch 召回判定，在 2026-12-17 由 Claude 做了三轮对抗审核，代替人工逐条核对。每个审核员是一个单独的 Claude 子会话，只看给它的输入，看不到前面的结论。

1. **第一轮。** 三个角色分头找问题：A 查陈述和假设有没有错；B 对照 Mathlib 源码（commit `863b4fa6`）查每个 Lean 名字存不存在、说的是不是这条定理；C 不看已有判定，自己把 127 条召回结果重判一遍，找判得太松或太紧的。所有分歧交给一个裁判，裁判定下上面前四条口径，改了 27 条草稿，改判 15 条召回结果。
2. **第二轮。** 换一批审核员：两个盲判互不知道对方，各自判完还没判过的 98 条召回结果，影响名次的判定全部一致；另一个复查员查第一轮改过的条目，挑出 15 处问题，交给新裁判，定下 def 那条口径，又改了 13 条（都在那 27 条里）。
3. **第三轮。** 再换一个复查员查第二轮改过的 13 条：没有新的错误，只有 4 处措辞或口径疑问，其中两处措辞已改。

每轮记录在 `reviews/2026-12-17-adversarial.md`，包括还有争议的地方。

**局限。** 所有审核员和裁判都是同一家公司的同一个模型。它们可能有共同的盲点：同一个误解在几轮里都不会被挑出来，“几轮都同意”不等于“对”。所以这 70 条的 `checked_by` 都带 `adversarial`，以后要找人复核，从这些条目开始。还有争议的 11 条召回判定见审核记录。

## 指标

见 [docs/design.md](../docs/design.md#卡片质量评测)：召回@5、出处准确率、假设完整率、Lean 对应准确率、核验诚实度。现在能测的是召回，见下一节。

## 跑评测

`mathcite bench run` 把每条查询联网发给 TheoremSearch、LeanSearch 和 TheoremGraph。`search_theorems` 问前两家；`find_formal` 问后两家，再把排名合起来，合起来的结果报告里没有单独一行。limit 分别取 3、5、10，各问一次，结果写进一个运行目录（默认是 `bench/runs/<日期>`，这个目录不进 git）。每个 limit 都单独问，所以 limit 为 k 时的命中率，就是 agent 用 `limit=k` 时实际看到的。

- 只跑填了 `checked_by` 的条目。`--drafts` 跑 `drafts/` 里的草稿，只用来调通流程。
- `--only an-001,la-002` 只跑这几条。
- 运行目录里有缓存，一周内重跑不会再联网。

判定写在运行目录的 `judgments.csv` 里，一行是一条结果（同一条结果在几个 limit 里出现，只算一行）：

- **LeanSearch 和 TheoremGraph 的结果按名字自动判**：在 `expected.lean` 里就是 `y`，否则是 `n`，`by` 列写 `auto`。名字只差一个命名空间的判 `?`，留给人看：Mathlib 把 `Basis` 改成了 `Module.Basis`，LeanSearch 的索引可能还是旧名。确认是同一条定理的旧名，就改判 `y`，在 `note` 写 `renamed in newer Mathlib`；已经从 Mathlib 删掉的旧名（会被自动判成 `n`）也一样。这里测的是有没有找对定理，名字现在还在不在由 `verify_source` 查。
- **TheoremSearch 的结果留空**：对照 `expected` 列（条目的参考陈述）、`trap` 列（哪些说法不算）和 `found` 列（论文和它的那条陈述），填 `y` 或 `n`。`in_words` 列是上游自己写的白话概括，agent 在卡片上也看得到；它只帮助读懂，判定以 `found` 里的陈述为准。
- **人填了或改了判定，就在 `by` 写上自己的名字。** 再跑 `bench run` 时，`by` 是 `auto` 的会重新判，其余的保留。

判完以后，`mathcite bench report <运行目录>` 重新生成 `report.md`：每家上游在各个 limit 下的命中率、limit 从 5 降到 3 会丢掉哪几条、limit 10 时第一个正确结果排第几。没判完的条目不算进命中率。

- 每条查询从上往下判，判到第一个 `y` 就可以先停，再生成一次报告。上游在不同 limit 下的顺序可能不同，所以停下以后偶尔还有一两行会影响数字：报告的“还要判的”一节会列出来，`hit` 是 `?` 的行也在里面。这一节没有了，数字才算定下来。
- 排名写成“≤ r”，是因为它前面还有没判的结果，第一个正确结果可能更靠前。
- 报告会列出按名字判为 `n`、但排在第一个命中之前的 Lean 结果。名单只收了 `expected.lean` 里的名字，同一条定理的另一种写法（比如更一般的版本）会被判成 `n`，这几条值得人再看一眼。
