# 带不带 mathcite：agent 写证明和查文献的对比（2026-12-19）

基准集（`bench/`）测的是"检索能不能找到"。这一次测的是另一件事：agent 真去写证明、查文献时，接上 mathcite 以后引用是不是更靠得住。数据和脚本在 [`evals/agent-ab-2026-12-19/`](../evals/agent-ab-2026-12-19/)。

## 结论

对照组什么工具都没有，连网页搜索也没有。所以这次比的是“有 mathcite”和“什么都没有”，**不能说明 mathcite 比网页搜索强**。

- **查文献差别最大。** 不带 mathcite 的 agent 15 道全说找不到。带 mathcite 的给出 13 条 arXiv 引文，13 条论文都在、编号和引文都在原文里找到；两个评审判 12 条正是题目要的定理，1 条是特例。
- **写证明时不再编名字。** 不带的 37 处引用里有 3 个 Mathlib 里没有的名字，1 处把真名字的内容说错；带的 33 处引用里没有不存在的名字，评审也没判出说错的（有几处看不出来，见“结果”）。
- **Mathlib 新改的名字帮不上。** 2026 年 10–11 月 Mathlib 把 `nnnorm_*`、`nndist_*`、`continuous_subtype_val` 这一批名字改成了 `nnNorm_*`、`nnDist_*`、`continuous_subtypeVal`。5 道用到它们的题，没有一道写对现行名字：带 mathcite 的 5 道都写了旧名（已弃用，能编译但会警告），不带的 4 道写了旧名、1 道写了不存在的名字。上游的 Lean 索引还是旧名，mathcite 返回的也是旧名，`verify_source` 还报 "source passed"。见 [#67](https://github.com/libinyam/mathcite/issues/67)。

## 怎么测的

**两组，同一个模型（Claude），同样的题目和要求：**

- **A 组：** 不能用任何工具，只凭自己知道的。
- **B 组：** 只能用 mathcite 命令行：`mathcite search`（写证明问 TheoremGraph、LeanSearch、TheoremSearch，查文献只问 TheoremSearch）和 `mathcite verify`。不能上网，不能读 Mathlib 源码。

每组 6 个子 agent，每个答 5 道。题目给的是 [`prompts/`](../evals/agent-ab-2026-12-19/prompts/) 里的文字；`tasks.jsonl` 里带着答案用的名字，答题的 agent 没看过。

**题目（30 道）：**

| 组 | 题 | 想看什么 |
|---|---|---|
| R1–R5 写证明 | 用到 2026 年 10–11 月改了名的引理（`nnNorm_sum_le`、`nnNorm_inner_le_nnNorm`、`continuous_subtypeVal`、`nnNorm_mul_le`、`nnDist_eq_nnNorm`） | 模型记的是旧名，mathcite 能不能纠正 |
| N1–N5 写证明 | 不太常见的引理（Abel 分部求和、Gronwall、Banach–Alaoglu、Borel–Cantelli、有限和的 Hölder） | 模型不熟的名字 |
| B1–B5 写证明 | bench 里的名定理（Baire、Arzelà–Ascoli、行秩等于列秩、二次对偶、Fatou） | 对照：熟的题有没有差别 |
| L01–L15 查文献 | 迭代压缩映射的不动点、Darboux、积分形式的 Gronwall、Weyl 不等式、Hoffman–Wielandt、Gershgorin、Ky Fan、Kantorovich、Schur–Horn、Hardy、Bernstein、Carleman、Opial、Grüss、Perron–Frobenius | 要求给出 arXiv 号、定理号和原文 |

写证明要给出 Lean 4 证明和用到的每个 Mathlib 名字（不编译，见"局限"）；查文献没把握就答 `not_found`。

**怎么核对：**

- **Mathlib 名字**（[`scripts/lean_names.py`](../evals/agent-ab-2026-12-19/scripts/lean_names.py)）：名字在不在 Mathlib 文档的声明列表里（包括 `to_additive` 等自动生成的名字）；在的话，文档页上有没有 `deprecated` 标记、指向哪个新名字。
- **arXiv 引文**（[`scripts/arxiv_check.py`](../evals/agent-ab-2026-12-19/scripts/arxiv_check.py)）：打开 arXiv 的摘要页和全文，看论文在不在、标题对不对、编号和引文在不在原文里。按 arXiv 的 robots.txt 每次请求隔 15 秒。
- **内容对不对：** 两个互相看不到对方结论的评审 agent（一个严格、一个专门挑错）分别判。写证明的判"引用者说的内容和文档里的签名是否一致"，两组的引用混在一起、不标组别；查文献的判"引文是不是题目要的定理"。两人的判定完全一致（67 + 13 条）。

## 结果

### 写证明（15 道）

| | A：不带 | B：带 mathcite |
|---|---|---|
| 引用的名字 | 37 | 33 |
| Mathlib 里没有的名字 | 3 | 0 |
| 已弃用的旧名 | 7 | 8 |
| 名字对、内容说错 | 1 | 0 |
| 名字对、内容有小出入 | 1 | 1 |
| 名字对、评审看不出内容对不对 | 5 | 3 |
| 关键引理用的是现行名字 | 10/15 | 9/15 |
| 其中改名题 | 0/5 | 0/5 |
| mathcite 命令 | 0 | 34 |

- A 组编出的 3 个名字：`nnnorm_inner_le_nnnorm_mul_nnnorm`（R2）、`MeasureTheory.measure_limsup_eq_zero`（N4，现行的是 `measure_limsup_atTop_eq_zero`）、`BaireSpace.of_pseudoEMetricSpace_completeSpace`（B1）。
- A 组说错的那处：B2 把 `BoundedContinuousFunction.arzela_ascoli` 说成"闭的等度连续集是紧的"，它其实没有闭的假设，结论是闭包紧。B 组 B2 用的是 `arzela_ascoli₁`，这才是闭集的版本，所以"关键引理"一栏少算了一道，实际也对。
- B 组 R1 用了另一条同样已弃用的引理 `nnnorm_sum_le_of_le`。
- “看不出”的 8 处都是定义（如 `gronwallBound`、`WeakDual.polar`）：评审只拿到签名，里面没有定义的内容。“小出入”的两处是把显式参数说成隐式（A 组 N1）、漏写了群要交换、又认错了它的加法版（B 组 R5 的 `nndist_eq_nnnorm_div`）。

### 查文献（15 道）

| | A：不带 | B：带 mathcite |
|---|---|---|
| 给出引文 | 0 | 13 |
| 论文存在、标题对 | — | 13/13 |
| 编号和引文在原文里 | — | 13/13 |
| 评审判"就是要的定理" | — | 12（另 1 条是特例） |

- 特例那条是 L02：引文里的 Darboux 定理只讲在整个 ℝ 上可导的函数。
- B 组没找到的两道：L12 Carleman 不等式、L13 Opial 不等式。
- A 组的 15 个 `not_found` 是题目要求"没把握就别编"的结果。

## 局限

- 答题和评审都是同一个模型，可能有共同的盲点。
- A 组没有任何工具。真实的 agent 多半能上网搜，和它比差多少，这次没测。
- A 组被明确要求"没把握就答 not_found"，所以这次看不出不带工具的 agent 在不被提醒时会不会编引文。
- 证明没有编译（这个项目不编译 Lean），只核对了引用的名字和内容。
- 30 道题不多；改名题都来自同一次大改名。
- 跑的时候 LeanSearch 一直超时或返回 500，B 组的 Lean 检索主要靠 TheoremGraph；Loogle 和 Stack Exchange 在跑的环境里连不上。
- 答案里 arXiv 论文的原文引文没有放进仓库（版权各不相同），只留了核对结果；要看原文按 arXiv 号去查。

## 复现

```bash
cd evals/agent-ab-2026-12-19
python scripts/score.py                       # 用提交的答案和核对结果重新统计

# 重新核对（要能连 leanprover-community.github.io 和 arxiv.org）
curl -o decl.json https://leanprover-community.github.io/mathlib4_docs/declarations/declaration-data.bmp
python scripts/lean_names.py decl.json .cache/docs NAME... > checks/lean_check.jsonl
python scripts/arxiv_check.py ANSWERS_WITH_QUOTES.json .cache/arxiv > checks/arxiv_check.jsonl
```

重跑答题：把 `prompts/batch_*.md` 和 `instructions_*.md` 交给两组 agent，规则同上。Mathlib 文档会继续更新，名字的核对结果以跑的那天为准（这次是 2026-12-19，文档构建自 mathlib4 `5dce54b`）。
