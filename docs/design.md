# theorem-cards 设计草稿

2026-12-06 · 草稿 v0.1（在线版：Claude Doc《数学定理卡片开源项目 · 设计草稿》）

## 定位

不做新的检索引擎，做一层统一的“定理卡片”：把已有的几家数学检索的结果收进来，去重、合并，再整理成 agent 能直接引用的标准卡片。

现在的问题有三个：

- **散。** TheoremSearch 搜 arXiv，LeanSearch、LeanExplore、Loogle 搜 Lean，Matlas 搜期刊和教材，zbMATH 只到论文级。agent 要查一条定理得分别调好几家。
- **格式各不相同。** 每家返回的字段、出处写法、分数都不一样，agent 没法直接比较和合并。
- **结果不能直接用。** 返回的是“意思相近的句子”，不保证带全假设和记号约定，出处常常只到论文，不到定理编号；论文定理和 Lean 声明之间基本没打通。

这个项目要做的是：输入一句自然语言、一个公式或一个 Lean 目标，返回几张卡片，每张都有完整陈述、全部假设、可引用的出处，有对应 Lean 名时一起给出，并且说清楚每个字段是从哪里来的、核验到什么程度。

形式：GitHub 开源项目，先不商用。核心是一个 MCP server，另带一个 Python 库和命令行，方便人直接用和做评测。

**不做的事：** 不自己爬全量 arXiv、不训练检索模型、不自动证明定理。

## 定理卡片格式

一张卡片 = 一条数学结论在一个具体出处里的样子，外加它在别处的对应。同一条定理在论文、教材、Mathlib 里各有一张“来源记录”，合并后挂在同一张卡片下。

设计原则：每个字段都标明来源和核验程度；拿不到就留空，不让模型补。agent 最怕的是看起来完整、其实少了一个假设的陈述。

| 字段 | 类型 | 说明 | MVP |
| --- | --- | --- | --- |
| `card_id` | 字符串 | 本项目给的稳定 id，由主出处生成（如 `arxiv:2401.01234v2#thm-3.2`） | 必有 |
| `kind` | 枚举 | theorem / lemma / proposition / corollary / definition / conjecture / discussion（论坛问答） / open_problem（扩展） | 必有 |
| `title` | 字符串 | 定理的通用名（如“Banach 不动点定理”），没有就空 | 可选 |
| `statement_latex` | 字符串 | 原文陈述，LaTeX，宏已展开 | 必有 |
| `statement_text` | 字符串 | 一句话的自然语言版本（slogan），标明是上游生成还是本项目生成 | 可选 |
| `hypotheses` | 列表 | 拆开的每一条假设：`text`、`origin`（写在陈述里 / 来自上下文的全局约定 / 来自引用的定义） | 尽量有 |
| `conclusion` | 字符串 | 结论部分 | 尽量有 |
| `conventions` | 列表 | 记号和全局约定（如“本文环都是交换的”），注明在原文哪一段 | 第二阶段 |
| `dependencies` | 列表 | 陈述用到的定义，指向其他卡片或外部链接 | 第二阶段 |
| `source` | 对象 | 主出处：`type`（arxiv / journal / textbook / lean / wiki / forum / notes）、`id`、`version`、`label`（原文编号，如 Theorem 3.2）、`page`、`url`、`doi`、`authors`、`year` | 必有 |
| `license` | 对象 | 原文许可（如 CC BY 4.0、Apache-2.0）和必须附带的署名文字 | 必有 |
| `formal` | 列表 | 对应的 Lean 声明：`name`、`package`、`version`、`type_signature`、`match`（exact / generalization / special_case / related）、`match_evidence` | 有就给 |
| `also_in` | 列表 | 合并进来的其他来源记录（同一定理在别处的版本） | 有就给 |
| `provenance` | 列表 | 每个字段来自哪个上游、何时取的 | 必有 |
| `verification` | 对象 | 每项核验的状态：出处已打开原文核对 / 假设已从原文抽取 / Lean 对应已类型检查，各为 passed / unverified / failed | 必有 |
| `notes` | 列表 | 勘误、反例、被推广等提示，带链接 | 后期 |

示例（数据是示意，未查证）：

```json
{
  "card_id": "textbook:rudin-pma#thm-9.23",
  "kind": "theorem",
  "title": "Contraction mapping principle",
  "statement_latex": "If $X$ is a complete metric space, and if $\\varphi$ is a contraction of $X$ into $X$, then there exists one and only one $x \\in X$ such that $\\varphi(x) = x$.",
  "hypotheses": [
    {"text": "$X$ is a complete metric space", "origin": "statement"},
    {"text": "$\\varphi: X \\to X$ is a contraction, i.e. $d(\\varphi x, \\varphi y) \\le c\\, d(x,y)$ for some $c < 1$", "origin": "definition"}
  ],
  "conclusion": "$\\varphi$ has exactly one fixed point",
  "source": {"type": "textbook", "id": "rudin-pma-3e", "label": "Theorem 9.23", "page": null, "url": null},
  "license": {"spdx": null, "attribution": "W. Rudin, Principles of Mathematical Analysis, 3rd ed."},
  "formal": [
    {"name": "ContractingWith.fixedPoint_unique", "package": "mathlib4", "match": "related", "match_evidence": "embedding + LLM judge"}
  ],
  "provenance": [{"field": "formal", "upstream": "leansearch", "fetched_at": "2026-12-06"}],
  "verification": {"source": "unverified", "hypotheses": "unverified", "formal": "unverified"}
}
```

- **输出两种格式**：JSON（给程序）和一段压缩的 Markdown（给 agent 读，省 token）。MCP 默认返回 Markdown，带 `card_id`，要细节再调 `get_card`。
- **`formal.match` 必须如实。** Mathlib 版本常比论文更一般或换了写法，标成 exact 之前要有证据。
- **schema 用 JSON Schema 发布并带版本号**（`theorem-card/v0.1`），这样别的项目也能直接产出这种卡片（recommended）。

## 架构

面向 agent 是第一位的：主入口是 MCP server，命令行和 Python 库共用同一套核心，主要给人调试和跑评测。

```mermaid
flowchart TD
    MCP["MCP server（主入口）<br/>给各家 agent 调用"] --> P
    CLI["命令行<br/>人直接查、跑评测"] --> P
    LIB["Python 库<br/>嵌进别的项目"] --> P
    P["查询规划<br/>判断输入是自然语言、公式还是 Lean 目标，挑上游并发请求"] --> A
    subgraph A["上游适配器：并发、限速、缓存"]
        TS["TheoremSearch<br/>arXiv 等论文里的定理"]
        LS["LeanSearch<br/>Mathlib 自然语言检索"]
        LE["LeanExplore<br/>多个 Lean 包，可本地跑"]
        LG["Loogle<br/>按类型和子表达式精确搜"]
        SE["Stack Exchange<br/>MathOverflow + Math SE 论坛问答"]
        MT["Matlas（第二阶段）<br/>期刊与教材，先问清条款"]
        NT["私有笔记（第二阶段）<br/>用户自己的讲义，本地索引"]
    end
    A --> N["归一化<br/>转成统一来源记录"] --> M["去重合并<br/>同一定理合成一张"] --> L["论文↔Lean 关联<br/>标出对应程度"] --> V["核验<br/>回原文核对出处和假设"] --> C["定理卡片<br/>JSON 给程序，Markdown 给 agent；带出处、许可和核验状态"]
```

一次查询从上往下走：先判断查询类型，并发打到合适的上游，结果归一化后去重合并，再补上论文和 Lean 的对应，最后核验并输出卡片。

**MCP 工具（MVP）**

| 工具 | 输入 | 返回 |
| --- | --- | --- |
| `search_theorems` | 自然语言或 LaTeX，可选领域、来源类型、条数 | 3 到 10 张压缩卡片，按相关度排 |
| `get_card` | `card_id` | 完整卡片 JSON |
| `find_formal` | 一张卡片或一段陈述 | 候选 Lean 声明及对应程度 |
| `search_forums` | 关键词，可选标签、站点（MathOverflow / Math Stack Exchange）、只看有采纳答案 | 问答卡片：标题、问题和高票答案摘要、链接、作者署名，提到的定理链到定理卡片 |
| `search_lean` | Lean 类型或表达式模式 | 直接转给 Loogle 的结果，包成卡片 |
| `cite` | `card_id`、格式（BibTeX / 纯文本） | 可直接写进论文的引用和必需署名 |

给 agent 的细节：返回默认很短（陈述、假设、出处、Lean 名各一行），避免把上下文塞满；每张卡片都带 `verification`，让 agent 自己决定敢不敢直接引用；上游超时或限流时照常返回其余结果，并在结果里说明哪家没回。

**几处关键做法**

- **去重：** 先按硬标识合并（同一 arXiv id + 同一定理编号、同一 Lean 全名），再对剩下的用陈述向量相似度找候选，交给小模型判断是不是同一结论。拿不准就不合并，只在 `also_in` 里标“可能相同”。
- **论文↔Lean：** 有 TheoremGraph 现成匹配就直接用并标明来源；没有就用 LeanSearch 召回候选，再让模型判断 exact / generalization / special_case / related。只有经过 Lean 类型检查对照的才标 exact（第二阶段）。
- **核验：** MVP 只做最便宜的一步：打开原文（arXiv 源码或 Mathlib 源文件），确认这条陈述和编号真的在那里。拆假设、补全局约定放到第二阶段。
- **缓存：** 本地 SQLite 缓存上游结果和生成的卡片，带过期时间。这既省上游的限额，也让评测可以复现。

**技术选型：** Python（上游大多给 Python 示例，数学社区也熟），官方 MCP Python SDK，httpx 做并发请求，SQLite 做缓存，卡片格式用 Pydantic 定义并导出 JSON Schema（recommended）。也可以用 TypeScript，MCP 生态同样成熟，但数学用户更少。

## 上游接入顺序

先接 TheoremSearch 和 LeanSearch：一个管论文、一个管 Mathlib，两家合起来就能做出“论文定理 + 对应 Lean 名”这张最有价值的卡片（recommended）。

| 顺序 | 上游 | 覆盖 | 接口（据官方页面，未实测） | 为什么排这里 |
| --- | --- | --- | --- | --- |
| 1 | [TheoremSearch](https://theoremsearch.com)（华盛顿大学） | arXiv 约 920 万条 + ProofWiki、Stacks Project 等约 3.9 万条 | REST `POST api.theoremsearch.com/search`（`query`、`n_results`），MCP 工具 `theorem_search` | 量最大；结果已带原文 LaTeX、定理编号、论文元数据，离卡片最近 |
| 1 | [LeanSearch](https://leansearch.net/)（北大） | Mathlib | 网页 + API，lean-lsp-mcp 已封装 | 自然语言搜 Mathlib 的主流工具，补上 Lean 那一侧 |
| 1 | Stack Exchange API：MathOverflow + Math Stack Exchange | 两个站的全部公开问答 | 官方 REST API（`api.stackexchange.com`），按关键词、标签搜；不带 key 每天约 300 次，免费注册 key 后约 1 万次（据第三方整理）；要遵守返回里的 `backoff` | 论坛里唯一有正规公开 API 的；研究级问答和“这个结论在哪本书里”多半在这里 |
| 2 | [Loogle](https://github.com/nomeata/loogle) | Mathlib，按类型和子表达式 | `/json?q=…`，作者说格式不保证稳定；代码 Apache-2.0 | agent 手上已有 Lean 目标时最准，接入成本低 |
| 2 | [LeanExplore](https://pypi.org/project/lean-explore/) | Mathlib、Batteries 等多个 Lean 包 | MCP（`search`、`get_by_id`、`get_dependencies`）；可本地跑 | 有依赖关系，可本地部署，不怕上游挂掉 |
| 3 | TheoremGraph（同 TheoremSearch 团队） | 约 4.8 万对“论文 ↔ Lean”匹配 | HTTP API + MCP | 现成的对应关系，直接填 `formal` 字段 |
| 3 | zbMATH Open | 论文级书目和评论 | REST API，数据按 CC BY-SA | 补全出处元数据（期刊版、DOI、MSC 分类），不提供定理 |
| 第二阶段 | [Matlas](https://matlas.ai/)（北大） | 期刊约 43.5 万篇 + 教材约 1900 本 | 有 API 文档 | 唯一覆盖期刊和教材的；内容来自有版权的 PDF，要先问清能否转用 |
| 第二阶段 | AoPS、中文论坛（知乎、贴吧等） | 竞赛题讨论、中文问答 | 没查到公开 API，只能抓网页 | 条款和反爬都不友好，先问清条款再定 |

排序的依据：先拿最大、最接近卡片格式的两家把核心流程跑通；有公开代码或可本地部署的排在前面，因为单个维护者的服务随时可能下线。

**接入前要做的：** 云端调不通这些 API（代理拦了），以上接口都是照各家页面写的。建仓库后第一件事，是在本机把每家调一遍，记下真实返回字段和限额。LeanExplore 的两份文档说法不一（一份说托管服务免注册，另一份说要 API key），要以实测为准。

## 许可与合规

原则：MVP 不打包、不发布任何数据集，只在查询时实时取上游结果并转成卡片；每张卡片带自己来源的许可和署名，不给整体数据另定许可。这样风险最低，也最好解释。

**项目代码许可：** Apache-2.0（recommended），和 Mathlib、Loogle 一致，带专利授权条款；MIT 也行。

| 来源 | 内容许可 | 对本项目的要求 |
| --- | --- | --- |
| Mathlib / Lean 包 | Apache-2.0 | 可以引用声明名和类型；卡片里注明包名和版本 |
| arXiv 论文 | 每篇自己选，有 CC BY、CC BY-SA、CC BY-NC-SA、CC0，也有只授权给 arXiv 发布的默认许可 | 按论文许可处理：默认许可的论文只给出处、链接和简短陈述，不缓存全文；TheoremSearch 公开版本身只收 CC BY / CC0 |
| TheoremSearch、LeanSearch、LeanExplore 等服务 | 页面都没写服务条款和限额 | 遵守限速、做缓存；README 里致谢并写明依赖了哪些服务；建仓库后发邮件问一下能否被这样聚合 |
| zbMATH Open | 数据按 CC BY-SA，要求“合理速率” | 卡片署名 zbMATH Open；用到其文字时按相同方式共享 |
| Stacks Project | GNU FDL | 卡片注明 tag 和 FDL |
| ProofWiki | 未核实（据我所知是 CC BY-SA 一类） | 接入前查清 |
| Matlas | 未核实；内容来自期刊和教材 PDF | 先问团队能否转用 |

### 论坛与中文资料

论坛搜索难度差别很大：Stack Exchange 两个站有官方 API，第一版就接；AoPS 和中文论坛没有公开 API，放第二阶段。中文教材和讲义另走私有笔记模式。

- **MathOverflow 和 Math Stack Exchange（第一版）：** 内容按 CC BY-SA（按发帖时间是 2.5、3.0 或 4.0）。走官方 API 实时查，不批量下载、不发布数据集。每张问答卡片都要写明来自哪个站、链到原帖、写出作者名并链到作者主页，派生内容按相同方式共享；这些署名信息放进卡片的 `license` 字段，agent 转述时也能带上。Stack Exchange 2024 年起限制数据导出用于商业 AI，并对不署名的商用应用设限；本项目不商用、带完整署名，属于他们说的不应限制的用途。正式接入前读一遍 API 使用条款，并在 stackapps.com 注册免费 key。
- **AoPS（第二阶段）：** 帖子版权归发帖人，AoPS 有使用许可；服务条款禁止以商业目的复制网站任何部分，没写爬虫条款，但保留限制访问的权利。竞赛题本身的版权还可能属于出题机构。建议只存题目出处和链接，不复制题面和解答，并先在 AoPS 上问清楚（recommended）。
- **中文论坛（第二阶段）：** 知乎、贴吧这类反爬严，条款基本不允许抓取，暂不接；如果以后做，只做“给出链接”的轻量方式。
- **中文教材和讲义：** 绝大多数有版权，不能直接收录。可行的路是两条：一是只收作者明确开放许可的讲义（比如 CC 许可的课程笔记）；二是“私有笔记”模式。
- **私有笔记模式（recommended）：** 用户把自己合法持有的讲义或笔记（PDF、LaTeX、Markdown）交给本地工具，本地抽取成卡片，只存在用户自己机器上，不上传、不分享。这能覆盖中文资料，又不碰版权；卡片 `source.type` 标为 `notes`，`license` 标为 private。

## 卡片质量评测

评测是项目的核心，不是附加项：少一个假设的卡片会让 agent 引用一条错的定理，这比搜不到更糟。没有分数，也没法说服别人用它。

**基准集：** 人工核对的定理列表，每条有一个查询、标准答案的出处（到定理编号）、完整假设列表，有对应的话加上 Lean 名。

- 第一版 100 条左右，先做分析和线性代数（已定），故意放进容易漏假设的：全局约定里藏着条件、Mathlib 版本更一般、同名定理有多个版本。
- 查询分三种：自然语言描述、公式、Lean 目标。
- 基准集本身开源，欢迎别人贡献条目，这也是吸引数学系同学参与的最低门槛方式。

**指标：**

| 指标 | 含义 |
| --- | --- |
| 召回@5 | 正确定理是否在前 5 张卡片里 |
| 出处准确率 | 卡片给的论文、版本、定理编号是否全对 |
| 假设完整率 | 标准假设里有多少条出现在卡片里；另计漏掉关键假设的卡片数 |
| Lean 对应准确率 | `formal.match` 标的程度是否和人工判断一致，尤其是不能把 related 标成 exact |
| 核验诚实度 | 标 passed 的字段里有多少其实是错的，目标是 0 |

- CI 里用缓存的上游结果跑评测，保证改代码时分数可比；另定期用实时上游跑一次，看上游有没有变。
- 拿同一套基准直接测各个上游，结果本身就是对社区有价值的一份对比。

## 风险

- **上游依赖：** 全部上游都是实验室或个人项目，没有服务承诺，可能改接口、加限额或下线。应对：每个适配器独立、可开关；一家失败不影响其他；优先接能本地部署的（LeanExplore、Loogle）；缓存兼做降级；评测定期抓上游变化。
- **上游自己做了卡片：** 他们迭代很快，可能自己加上假设和 Lean 对应。应对：本项目的价值在跨家统一、公开的卡片格式和评测基准。如果上游直接输出这个格式，恰好是成功。
- **抽取出错：** 用模型拆假设、判断 Lean 对应都会错。应对：`verification` 如实标注，没核验的就写 unverified；用评测的“核验诚实度”卡住。
- **版权：** 见上节。MVP 不发布数据集，风险主要在第二阶段。

## 路线图

MVP 的完成标准：在 Claude Code 里装上 MCP server，问一句自然语言，能拿回带 arXiv 出处和候选 Lean 名的卡片，并且基准集有第一版分数。

**MVP（v0.1）**

- [ ] 在本机实测各上游，记下真实返回字段和限额
- [ ] 定 `theorem-card/v0.1` schema（Pydantic + JSON Schema）
- [ ] 接入 TheoremSearch、LeanSearch，跑通归一化和硬标识去重
- [ ] 论坛搜索：经 Stack Exchange 官方 API 搜 MathOverflow 和 Math Stack Exchange，每张卡片带完整署名
- [ ] MCP server：`search_theorems`、`get_card`、`find_formal`、`search_forums`
- [ ] 出处核验：回 arXiv 源码或 Mathlib 源文件确认陈述和编号存在
- [ ] 本地 SQLite 缓存
- [ ] 基准集第一版约 100 条，评测脚本和第一份分数
- [ ] README、示例、在 Claude Code 里的安装说明

**v0.2：更全、更准**

- [ ] 接入 Loogle、LeanExplore、TheoremGraph、zbMATH
- [ ] `search_lean`、`cite` 两个工具
- [ ] 拆假设、补全局约定（`hypotheses.origin`、`conventions`）
- [ ] 语义去重，Lean 对应四档判断，exact 需类型检查对照
- [ ] 基准集扩到 300 条，覆盖更多领域

**第二阶段：新语料**

- [ ] 私有笔记模式：本地导入 PDF / LaTeX / Markdown 讲义，生成只存在本机的卡片（中文资料从这里起步）
- [ ] 问过条款后再定是否接 Matlas、AoPS、中文论坛
- [ ] 开放许可的中文讲义收录

**可选扩展：未解决问题卡片**

给研究选题用：agent 读 arXiv 论文时，把文中写明的未解决问题、猜想、“留作以后”的推广情形抽成一类卡片（`kind: open_problem`），带原文出处和编号。

- `status`：open / partially_solved / solved / unknown，附证据链接
- `progress`：顺着引用这篇论文的新文章往后找，记下谁做了什么推广或反例
- `related_cards`：问题依赖的已知定理，直接指向定理卡片
- 新增工具 `find_open_problems`：输入一个领域或一篇论文，返回候选问题和后续进展

注意：“没查到后续进展”不等于问题仍然开放，卡片要写明查到哪一天、查了哪些来源。难度和是否适合自己做，仍要你和导师判断。

## README 大纲与项目名

**README 大纲**

1. 一句话：把散落的数学检索统一成 agent 能直接引用的定理卡片
2. 一个动图或终端截图：问一句话，拿回一张带出处和 Lean 名的卡片
3. 快速开始：安装、在 Claude Code / Codex 里添加 MCP server、命令行示例
4. 卡片格式：字段说明，链到 JSON Schema
5. 上游与致谢：每个上游的链接、论文引用、覆盖范围
6. 评测：基准集说明和最新分数表
7. 许可与数据来源：代码许可、卡片如何继承来源许可、私有笔记不上传
8. 路线图
9. 怎么贡献：最低门槛是贡献基准条目；其次是新上游适配器

**仓库结构建议**

```
theorem-cards/
  src/theorem_cards/
    schema.py        # 卡片格式
    adapters/        # 每个上游一个文件
    pipeline/        # 归一化、去重、关联、核验
    mcp_server.py
    cli.py
  schema/theorem-card-v0.1.json
  bench/             # 基准集和评测脚本
  docs/design.md     # 本文档
```

**项目名：** 已定为 `theorem-cards`。

## 待确认

- **上游接口都没实测。** 云端调不通，接口和字段照各家页面写的；TheoremSearch 页面没列返回字段，LeanExplore 是否要 API key 文档说法不一，Stack Exchange 的每日配额是第三方整理的数字。
- **各服务都没写使用条款。** 建议给 TheoremSearch 和 LeanSearch 团队各发一封邮件，说明是非商用开源聚合，问能否接入、有没有限额。
- **ProofWiki 和 Matlas 的内容许可未核实。**
- **示例卡片是示意。** 里面的教材编号和 Mathlib 名没有对着原书和当前 Mathlib 核过。
- **需要你定：** 第一版基准集已定为分析和线性代数，待定的是两边各分多少条。

## 来源

- [TheoremSearch 主页](https://theoremsearch.com)（API 和 MCP 入口）
- [TheoremSearch 论文](https://arxiv.org/html/2602.05216v2)（索引字段、覆盖、arXiv 许可筛选）
- [LeanExplore MCP 文档](https://kellyjdavis.github.io/lean-explore/user-guide/mcp-server)
- [Loogle 仓库](https://github.com/nomeata/loogle)（JSON 接口、Apache-2.0）
- [Stack Exchange 数据许可说明](https://ia600508.us.archive.org/30/items/stackexchange/license.txt)
- [Stack Overflow：社区数据保护（2024-09）](https://stackoverflow.blog/2024/09/30/ongoing-community-data-protection/)
- [AoPS 服务条款](https://artofproblemsolving.com/company/tos)
- [zbMATH Open API 条款](https://api.zbmath.org/static/terms-and-conditions.html)
