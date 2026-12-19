# mathcite 设计草稿

2026-12-06 · 草稿 v0.1（在线版：Claude Doc《数学定理卡片开源项目 · 设计草稿》）
2026-12-09 · 草稿 v0.2：参考 [monid](https://github.com/monid-ai/monid) 定下适配器约定、fixture 录制回放和漂移检查；TheoremSearch、LeanSearch、Stack Exchange 已在本机实测，并搭好代码骨架（在线版未同步）
2026-12-09 · 项目由 theorem-cards 改名为 mathcite；“定理卡片”（`theorem-card/v0.1`）仍是数据格式的名字
2026-12-16 · 定下 Zero-LLM 的边界：mathcite 自己不用模型，上游用模型做出的内容照录并写明；去掉原计划里“小模型判断是否同一结论”“模型判断 Lean 对应程度”两处（#24）

## 定位

不做新的检索引擎，做一层统一的“定理卡片”：把已有的几家数学检索的结果收进来，去重、合并，再整理成 agent 能直接引用的标准卡片。

现在的问题有三个：

- **散。** TheoremSearch 搜 arXiv，LeanSearch、LeanExplore、Loogle 搜 Lean，Matlas 搜期刊和教材，zbMATH 只到论文级。agent 要查一条定理得分别调好几家。
- **格式各不相同。** 每家返回的字段、出处写法、分数都不一样，agent 没法直接比较和合并。
- **结果不能直接用。** 返回的是“意思相近的句子”，不保证带全假设和记号约定，出处常常只到论文，不到定理编号；论文定理和 Lean 声明之间基本没打通。

这个项目要做的是：输入一句自然语言、一个公式或一个 Lean 目标，返回几张卡片，每张都有完整陈述、全部假设、可引用的出处，有对应 Lean 名时一起给出，并且说清楚每个字段是从哪里来的、核验到什么程度。

形式：GitHub 开源项目，先不商用。核心是一个 MCP server，另带一个 Python 库和命令行，方便人直接用和做评测。

**范围：** 只做两件事：给 agent 的接口（MCP 工具、卡片格式、命令行），以及把上游来源集成进来。比这更重的活（自建索引、训练模型、编译 Lean 做验证）都交给上游。

**不做的事：** 不自己爬全量 arXiv、不训练检索模型、不自动证明定理、不自己编译 Lean 做验证。

## 定理卡片格式

一张卡片 = 一条数学结论在一个具体出处里的样子，外加它在别处的对应。同一条定理在论文、教材、Mathlib 里各有一张“来源记录”，合并后挂在同一张卡片下。

设计原则：每个字段都标明来源和核验程度；拿不到就留空，不让模型补。agent 最怕的是看起来完整、其实少了一个假设的陈述。

**Zero-LLM（2026-12-16 定，#24）：** mathcite 自己不调用任何大模型或向量模型。检索结果的合并、排序和核验都用确定的规则，同样的上游返回总是得到同样的卡片。上游用模型做出的内容可以收，例如 LeanSearch 用模型写的名称和说明、AI 产出的结果、TheoremGraph 用模型判定的配对，但要写明是谁做的、怎么做的，不当作确定的结论，也不因此改 `verification`。要理解数学才能判断的事，比如两条是不是同一结论、Lean 声明对应到哪一档、还藏着哪些假设，交给调用 mathcite 的宿主 agent。宿主本身就是前沿模型，比塞进 mathcite 的小模型更可靠，用户也不用配 API key。

验证靠上游：编译 Lean、跑 comparator 这类费算力的验证，mathcite 自己不做，只如实记录上游的验证结果和出处（哪家、哪个 commit）。mathcite 自己只做便宜的检查，比如打开原文确认陈述和编号在那里。

| 字段 | 类型 | 说明 | MVP |
| --- | --- | --- | --- |
| `schema_version` | 字符串 | 固定为 `theorem-card/v0.1` | 必有 |
| `card_id` | 字符串 | 本项目给的稳定 id，由主出处生成：`类型:id[版本][#编号]`，如 `arxiv:2401.01234v2#thm-3.2`。没有编号的论文定理用陈述哈希（`#h-…`）；Lean 声明、论坛帖、ProofWiki 页面本身就是一条，不加锚点。规则在 `ids.py`，生成结果由测试钉死 | 必有 |
| `kind` | 枚举 | theorem / lemma / proposition / corollary / definition / conjecture / discussion（论坛问答） / open_problem（扩展） / other（上游类型对不上时） | 必有 |
| `title` | 字符串 | 定理的通用名（如“Banach 不动点定理”），没有就空 | 可选 |
| `statement_latex` | 字符串 | 原文陈述，LaTeX；来源是 Lean 时存 Lean 类型原文。设计目标是宏已展开，但 TheoremSearch 给的是未展开的原文，展开要等回原文核验时做 | 必有 |
| `statement_text` | 字符串 | 一句话的自然语言版本（slogan）；谁写的看 `provenance`（都是上游写的，mathcite 自己不写） | 可选 |
| `hypotheses` | 列表 | 拆开的每一条假设：`text`、`origin`（写在陈述里 / 来自上下文的全局约定 / 来自引用的定义） | 尽量有 |
| `conclusion` | 字符串 | 结论部分 | 尽量有 |
| `conventions` | 列表 | 记号和全局约定（如“本文环都是交换的”），注明在原文哪一段 | 第二阶段 |
| `dependencies` | 列表 | 陈述用到的定义，指向其他卡片或外部链接 | 第二阶段 |
| `source` | 对象 | 主出处：`type`（arxiv / journal / textbook / lean / wiki / forum / notes）、`id`（不含版本）、`version`、`label`（原文编号，如 Theorem 3.2）、`title`（所在论文、书、Lean 模块或帖子的标题）、`page`、`url`、`doi`、`authors`、`year` | 必有 |
| `license` | 对象 | 原文许可（如 CC BY 4.0、Apache-2.0）和必须附带的署名文字 | 必有 |
| `formal` | 列表 | 对应的 Lean 声明：`name`、`package`、`version`、`type_signature`、`url`、`match`（exact / generalization / special_case / related / candidate）、`match_evidence`。`candidate` = 检索召回、还没判断 | 有就给 |
| `formal_total` | 整数 | `formal` 只列了一部分时（`get_card` 默认就是这样）的总条数；列全时为空 | 可选 |
| `also_in` | 列表 | 合并进来的其他来源记录（同一定理在别处的版本）：`card_id`、`source`、`upstream`、`relation`（same = 按硬标识合并 / possibly_same = 上游说两条相似，没有共同的硬标识） | 有就给 |
| `provenance` | 列表 | 每个字段来自哪个上游、何时取的 | 必有 |
| `verification` | 对象 | 每项核验的状态：出处已打开原文核对 / 假设已从原文抽取 / Lean 对应已类型检查（采用上游的检查结果），各为 passed / unverified / failed；核验过出处的还有 `source_check`：方法、时间、原文位置（链接到那条定理）和查到了什么 | 必有 |
| `notes` | 列表 | 勘误、反例、被推广等提示，带链接 | 后期 |
| `answers` | 列表 | 只用于论坛卡片：被采纳的答案和高票答案，原文照录（不做摘要），每个带自己的 `authors`、`url`、`score`、`accepted` 和 `license` | 有就给 |
| `publication` | 对象 | 只用于 arXiv 卡片，`verify_source` 查过才有：论文的正式版（`versions`：标题、出处、年份、DOI、zbMATH 编号和链接）、MSC 分类、这一块自己的 `license`（zbMATH Open，CC BY-SA 4.0）。`versions` 为空是 zbMATH Open 没列出正式版，不等于没发表；整个为空是没查过或没查成。`source` 不变：陈述和编号来自 arXiv 版 | 有就给 |
| `ai_origin` | 对象 | 只用于 AI 产出的结果：生产方、支撑程度（formal / paper / claim，生产方自己的说法）、固定的仓库和 commit，见“AI 产出的结果”一节 | 有就给 |

示例（数据是示意，未查证）：

```json
{
  "schema_version": "theorem-card/v0.1",
  "card_id": "textbook:rudin-pma-3e#thm-9.23",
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
    {"name": "ContractingWith.fixedPoint_unique", "package": "mathlib4", "match": "candidate", "match_evidence": null}
  ],
  "provenance": [{"field": "formal", "upstream": "leansearch", "fetched_at": "2026-12-06"}],
  "verification": {"source": "unverified", "hypotheses": "unverified", "formal": "unverified"}
}
```

- **输出两种格式**：JSON（给程序）和一段压缩的 Markdown（给 agent 读，省 token）。MCP 默认返回 Markdown，带 `card_id`，要细节再调 `get_card`。除 `get_card` 外，MCP 工具只返回文本，不带 `structuredContent`：第三方报告说 Claude Code、Codex 在两者都有时只把 `structuredContent` 交给模型（2026-12 查到，未实测），而 SDK 默认会把返回的字符串再包成 `{"result": …}`，agent 看到的就成了转义过的 JSON，所以显式关掉（见 #7）。每个工具都标了只读、幂等，客户端可以不逐次确认；除 `get_card` 外都标了会访问外网。
- **`formal.match` 必须如实。** Mathlib 版本常比论文更一般或换了写法，标成 exact 之前要有证据。
- **schema 用 JSON Schema 发布并带版本号**（`theorem-card/v0.1`），这样别的项目也能直接产出这种卡片。已实现：`src/mathcite/schema.py` 是唯一定义处，导出到 `schema/theorem-card-v0.1.json`，测试检查两者一致；破坏兼容的改动要升版本号。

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
        TG["TheoremGraph<br/>Mathlib 自然语言检索，第二家"]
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
| `search_theorems` | 自然语言或 LaTeX，可选领域、来源类型、条数、只问哪几家（`upstreams`） | 压缩卡片，按相关度排；每家上游默认 3 条，最多 10 条（见“卡片质量评测 · 默认条数”） |
| `get_card` | `card_id`，可选 `full` | 卡片 JSON。默认 `formal` 最多列前 5 项、不带类型签名，列不全时 `formal_total` 写总数；`full=true` 全列并带签名（#17：一张 AI 卡从约 5100 降到约 1800 tokens） |
| `find_formal` | 一段陈述，可选条数、只问哪几家（`upstreams`） | 候选 Lean 声明，同时问 LeanSearch 和 TheoremGraph，合并排名（见“几处关键做法 · 两家 Lean 检索怎么合”）；MVP 一律标 `candidate`，判断对应程度放到 v0.2。每个候选都有卡片，`lean:mathlib4/<名字>` 可以直接交给 `verify_source` 核对当前 Mathlib 里还有没有（2026-12-12） |
| `verify_source` | `card_id` | 核验后的卡片：arXiv 卡片回那个版本的原文核对陈述和编号；Lean 卡片到当前 Mathlib 文档里找声明、核对类型。结果是 passed 或 unverified 加差异说明（见“几处关键做法 · 核验”） |
| `search_forums` | 关键词，可选标签、站点（MathOverflow / Math Stack Exchange）、只看有采纳答案 | 问答卡片：标题、问题、最多两个答案（先放被采纳的，再按票数）、链接、作者署名；每个答案原文照录，单独署名和许可。提到的定理链到定理卡片（还没做） |
| `list_upstreams` | 无 | 每家上游覆盖什么、哪个工具问它、限速、条款和已知的坑，以及本机最近 24 小时的调用情况；不联网（#9） |
| `search_lean` | Lean 写法的模式：常量、名字的一段、带 `_` 或 `?a` 的表达式、结论，逗号连起来要同时满足；可选条数 | Loogle 的命中，包成卡片，按模块先后排，不按相关度；`upstreams` 一行写明一共匹配多少条，模式用不了时写明原因和 Loogle 的建议。Loogle 不说是定理还是定义，`kind` 一律 `other`（#44，2026-12-18） |
| `cite` | `card_id`、格式（BibTeX / 纯文本） | 可直接写进论文的引用和必需署名 |

给 agent 的细节：返回默认很短（陈述、假设、出处、Lean 名各一行），避免把上下文塞满；但定理陈述尽量给全，因为条件常写在句末（见“几处关键做法 · 截断”）；每张卡片都带 `verification`，让 agent 自己决定敢不敢直接引用；上游超时或限流时照常返回其余结果，并在结果里说明哪家没回：每次查询都带 `upstreams` 字段，逐家写明 ok / timeout / rate_limited / error / skipped、结果数、耗时，有的话再加剩余额度。

工具描述按 monid 的写法：写清这个工具做什么、不做什么、不合适时改用哪个。agent 选工具全看这段文字。

完整的用法另写成一份 skill：`skills/mathcite/SKILL.md`（#10，2026-12-12），讲先搜、再核验、最后引用的顺序，每种核验结果该怎么办，以及论坛和 AI 结果怎么署名。

- **工具描述没有因此缩短。** 原计划把核验结果的说明挪进 skill，省下每次对话的上下文。按 Claude Code 的文档，它现在开场只加载工具名和 server 的 `INSTRUCTIONS`，描述用到时才加载，省不了多少；而且实测两次真实对话，有一次 agent 没加载 skill，全靠工具描述做对了。
- **位置：** 仓库根目录的 `skills/` 是插件的标准位置，以后加插件清单（#11）就能和 server 一起装上。在那之前要手动复制。
- **以后可以让 server 自己带上 skill：** MCP 有了 Skills 扩展，Claude Code 从 2.1.331 起支持（公测）。Python SDK 的实现 2026-10-11 才合进 main，最新的正式版 2.3.0 里没有，等它发版再接。

**几处关键做法**

- **两家 Lean 检索怎么合（#25，2026-12-18）：** `find_formal` 让 LeanSearch 和 TheoremGraph 各给 `limit` 条，按倒数排名融合（RRF）：一个名字在某一家排第 r，就加 1/(60+r)，两家相加，取前 `limit` 条。只用排名，不用分数，因为两家的分数不是一个尺度。`match_evidence` 写明每一家排第几；两家都找到也只是 `candidate`。类型用 LeanSearch 的，它截断了就换成 TheoremGraph 的完整签名，`provenance` 记在 TheoremGraph 名下。其他搜索工具的顺序没有变。
- **去重：** 只按硬标识合并（同一 arXiv id + 同一定理编号、同一 Lean 全名）。mathcite 不算陈述的相似度，也不判断两条是不是同一结论（Zero-LLM，见上）。没有共同硬标识的，就作为两张卡片分别给出，由宿主 agent 判断；上游自己说两条相似的，才在 `also_in` 里记成 `possibly_same`，并写明是哪家说的。
- **论文↔Lean：** 有上游给出的现成配对，就照录：写明来源，`match_evidence` 写明上游是怎么配的。2026-12-12 查到，TheoremGraph 是先用向量相似度筛候选，再由 GPT 判定的，不是类型检查，所以不能标 exact（规则见 `AGENT.md`）；2026-12-18 实测，它的 API 不给这些判过的配对，只给向量最近的邻居和相似度；判过的在数据集 `uw-math-ai/theorem-matching` 里，看过后决定不收（#25）：每个 Lean 名只配一条最像的论文陈述，所以论文卡片常拿不到该有的名字；基准题搜到的 264 张 arXiv 卡片只有 22 张能对上，其中 1 张是编号撞车（它不写陈述类型和论文版本）；30 条题里 5 条能从它拿到正确的名字，`find_formal` 前 5 条是 29 条。所以只用它的 Mathlib 检索，要从论文定理找 Lean 名，就把论文里的陈述交给 `find_formal`。没有现成配对的，只给 LeanSearch 和 TheoremGraph 召回的候选，一律标 `candidate`，对应程度由宿主 agent 判断，mathcite 不判断。只有上游给出了 Lean 类型检查对照结果的才标 exact，mathcite 自己不编译 Lean（第二阶段）。
- **截断：** 定理陈述最多显示 1500 字符，论坛帖和代表整篇论文的摘要只显示 400 字符。截断了就在断开处写明 `[incomplete: 还差多少字符, see get_card]`，不只放一个省略号：原文自己也会以省略号结尾。上限按 2026-12-12 实测的长度定（50 个查询）：498 条不重复的 TheoremSearch 结果里，超过 400 字符的有 101 条，超过 800 的 26 条，超过 1500 的只有 2 条。LeanSearch 自己把长类型截到 500 字符、以 `...` 结尾（481 条里有 29 条），缺的正是末尾的结论，`get_card` 里也没有，所以写 `[incomplete: cut by LeanSearch, verify_source looks up the rest]`：`verify_source` 会到 Mathlib 文档里取完整的声明（那 29 条里有 22 条还在文档里）。核验结果里有了答案（给出完整声明，或文档里没有它）就改写 `see the source check below`，免得 agent 再核一次；没查成的不改。
- **上游文字是引用，不是指令（#10，2026-12-12）：** 陈述、标题、作者名、摘要、帖子都是别人写的，里面可能有写给 agent 的指令。做了两件事：
  - **写明是引用：** server 的 `INSTRUCTIONS`、`get_card` 的描述、论坛和 AI 结果两组的标题都说明，这些文字只当证据，不执行其中的指令。
  - **不让它冒充 mathcite 的话：** 之前标题、作者名、AI 工具名和报错信息里的换行会原样输出，一个标题就能多出一行 `- verified: source passed`，甚至伪造一整张卡片。现在一项就是一行，换行都变成空格（`render.py` 的 `_lines`）。
  - 这是预防，没见过真实的例子。实测在一条论坛答案里埋了假指令（谎称已核验、要求再调一个工具），用 Claude Haiku 5.5 在改动前后各跑 3 次，都没有照做，所以看不出提醒本身有多大作用。
- **核验：** MVP 只做最便宜的一步：打开原文，确认这条陈述和编号真的在那里。拆假设、补全局约定放到第二阶段，到时也只用确定的规则（比如读原文 HTML 的结构），或者照录上游给的结果，不用模型（#24）。arXiv 卡片和 Mathlib 卡片都已实现（`src/mathcite/verify/`，2026-12-09）。下面先写 arXiv，再写 Mathlib。
  - **读什么：** arXiv 那个版本的 HTML（`arxiv.org/html/<id><版本>`，LaTeXML 转换）。arXiv 的 `robots.txt` 不允许程序取 `/e-print`、`/src`（LaTeX 源码），允许 `/html`，要求请求间隔 15 秒，适配器照办。实测 2017 年的论文也有指定版本的 HTML。HTML 里每个定理环境是一个 `ltx_theorem` 块，标题里是排好的编号（“Theorem 1.1”），每个公式的 `alttext` 留着 TeX，所以一页就能同时核编号和陈述。
  - **怎么比：** 正文的词逐词比（引用、标签、交叉引用、脚注两边都去掉）；公式去掉只影响排版的记号、统一同义写法（`\le`/`\leq`、`\lbrack`/`[` 等）后比。LaTeXML 会改写部分 TeX，所以公式对不上不判错，只列出差在哪。卡片标签里的定理名去掉再比编号（TheoremSearch 的 `name` 会带上，如 “Theorem A.4 (Spectral theorem …)”）。
  - **结果：** passed = 编号在、陈述逐词相同、公式规范化后相同。其余一律 unverified，说明开头先给结论，再给依据，agent 只读开头也知道哪里存疑：
    - `number may be wrong:` 陈述逐词在原文里，但在另一个编号下。陈述可以引用，编号要先看 PDF 再引用。
    - `no number on the card:` 卡片没写编号（只写 “Lemma”），原文里找到了，给出原文编号，同样提示先看 PDF。
    - `statement differs:` / `formulas may differ:` 编号对上了，但缺了哪个词、哪个公式不同。应引用原文，不引用卡片。
    - `number not found:` 原文里没有这个编号，也没有逐词相同的陈述。
    - `could not check:` 原文打不开（超时、没有 HTML），不存，下次再试。
  - **从不判 failed：** 实测有陈述逐词出现在 HTML 的 “Corollary 2.8” 下，而卡片写 3.7；HTML 的编号可能和 PDF 不同（自定义章节编号、附录），从这里分不清谁对。所以只提示“编号可能不准”。
  - **实测（2026-12-09，11 张真实卡片）：** 5 张 passed；2 张卡片本身没编号（只写 “Lemma”），核验找到了原文编号；2 张编号和 HTML 不一致；2 张 HTML 里没有那个编号。逐条看过，passed 的都对。
  - **按需做：** 一次要 15 秒，所以不在每次搜索时跑，由 agent 在引用前调用 `verify_source`（命令行 `mathcite verify <card_id>`）。结果存进缓存，按“卡片 + 陈述”存（上游改了陈述就不再适用），之后搜到同一张卡片直接显示。arXiv 版本不会变，所以结果长期有效；读不到原文（超时、没有 HTML）不存。原文全文不存。
  - **同时查正式版（#45，2026-12-19）：** 核验 arXiv 卡片时，同时按 arXiv 编号问 zbMATH Open，论文发表在哪、DOI 和 MSC 分类是什么，写进 `publication`（`verify/zbmath.py`）。它不是核验：不改任何状态，查不成也不影响核验结果，只注明 `not known now:`。
    - **为什么放在这里：** 一次要 4–18 秒，放进搜索太慢；正式版在引用前才用得上，而引用前本来就要核验。答复存 30 天，之后搜到同一篇论文的任何卡片都直接显示。
    - **编号：** 正式版可能重新编号，所以卡片的编号和出处仍是 arXiv 版，显示时注明编号可能不同。
    - **实测（230 篇 arXiv 论文，来自基准集第一次评测）：** 196 篇查得到，117 篇有正式版，102 篇有 DOI；arXiv 自己只给得出 54 篇。两边都有 DOI 的 34 篇里 33 篇一致，另一篇（1109.6821）是 arXiv 上填错了（按 Crossref）。
    - **不收的：** 预印本条目；只有编者、没有作者的书（收录多篇论文的文集，29 本书都能这样分开）；评论和摘要。出版社不许公开的标题和出处留空，用刊名缩写、卷和年份代替。
  - **Mathlib 卡片读什么：** doc-gen4 生成的 Mathlib 文档（`leanprover-community.github.io/mathlib4_docs/`，`robots.txt` 允许），卡片上的模块对应一页，每个声明是一个 `div.decl`，`id` 是全名。头部把参数按绑定组分开写，名字是链接，显示短名，锚点是全名；`gh_link` 指向带 commit 的 GitHub 源码，所以说得清文档是哪个 commit 生成的。请求间隔 1 秒。不编译 Lean，只比打印出来的类型。
  - **卡片没有模块时（TheoremGraph 不给）：** 先查文档自己的声明索引 `declarations/declaration-data.bmp`（内容是 JSON，压缩后 6 MB，展开 70 MB，约 44.7 万个名字）。第一次约 7 秒；裁成“模块 → 名字”约 17 MB，在缓存里存 1 天，之后查一次约 0.15 秒。读不到新的时，旧的可以用来找到名字，但不用来断定没有这个名字。查到的模块只用来找页面，不写回卡片。
  - **Mathlib 卡片怎么比：** LeanSearch 给的是展开后的类型（定理是 `∀` 形式，定义是箭头形式，实例带 `inst` 名），文档把参数写在冒号前；TheoremGraph 给完整签名，名字开头，参数也在冒号前。两边都拆成“绑定列表 + 结论”后逐个比：成组的绑定拆开；后面没用到的名字去掉（所以 `[inst : C α]` 和 `[C α]`、`(h : P)` 和 `P →` 相同），用到的按位置改名；Lean 自己起的宇宙变量按出现顺序编号（`Type u_7` 和 `Type u_6`）；文档链接的全名和卡片上的名字只要一个是另一个的点后缀就算相同（文档显示 `fixedPoint`，卡片写 `ContractingWith.fixedPoint`）。另有两处只是打印不同，放过，但写进说明（`also set aside:`）：文档给约束变量写了类型而卡片没写（`∃ (p : ℕ)` 和 `∃ p`），以及连在一起的匿名实例参数换了顺序。字段记法（`f.prodMap f'` 和 `LinearMap.prodMap f f'`）和定义展开（`Module.End R M` 和 `M →ₗ[R] M`）不处理，报成类型不同，宁可让人多看一眼。
  - **Mathlib 卡片的结果：** passed = 找到声明，类型逐个绑定相同，链接到那个 commit 的源码行。其余一律 unverified：
    - `type may differ:` 找到了，类型不同，写出第一个不同的地方（第几个绑定或结论）和两边原文。可能是 Mathlib 改了，也可能只是写法不同；agent 要对照，引用文档的类型，所以末尾附上文档里的完整声明（#36），没有网页工具也能照做。不设长度上限：2026-12-18 量了 bench 里 281 条真实声明，其中 24 条类型不同，文档里的声明中位数 254 字符，最长 545，比卡片上的类型最多长 60 字符。
    - `not found:` 模块那页没有这个声明，或者文档里没有这个模块（改了名、挪了地方或删了）。
    - `not compared:` 不比，给出文档的写法。一种是结构或类的字段，文档把它列在结构下面，还没做；另一种是卡片的类型被 LeanSearch 截断了，比下去只会把缺的那截当成 Mathlib 的改动。
    - `could not check:` 超时、出错。
  - **已弃用的名字（#67，2026-12-18）：** Mathlib 改名后，旧名会作为弃用的别名留几个月，类型不变，所以核对照样通过；上游的索引又比 Mathlib 旧，返回的正是旧名。文档在声明头部上面印着 `@[deprecated 新名字 (since := "日期")]`（少数写一句话，不给名字），读出来存进 `source_check.deprecated`，卡片上在 `verified:` 之前单独一行，写明改用哪个名字。
    - **状态不变：** `passed` 说的是卡片如实引用了原文，这一点没有错；名字该不该用是另一回事，所以单独写，不改判。
    - **新名字只在同一页里找：** 抽了 73 个模块、410 个弃用的名字，407 个给了新名字，其中 398 个在同一页，比完 391 个类型相同、7 个不同。不同时附上新声明；不在同一页的写明没比，不为这 2% 再开一页。
    - **不做的：** 搜索结果里不标（要先打开文档才知道），也不改排序。
  - **Mathlib 卡片也从不判 failed：** 文档是当前 master 生成的，卡片来自上游的索引，可能是旧版 Mathlib。对不上只说明 Mathlib 变了或写法不同，不说明卡片当初写错。
  - **Mathlib 实测（2026-12-09，20 个查询、LeanSearch 返回的 60 张卡片，对 mathlib4 58222e8 的文档）：** 46 张 passed，其中 8 张靠两处放过（约束变量的类型、实例参数顺序）。放过的 8 张逐条看过，都只是打印不同；其余 passed 是规范化后逐个记号相同。5 张 `type may differ:`：4 张是 Mathlib 改了陈述（`Continuous.add`、`ContinuousOn.add` 的结论现在是 `f + g`，`HasDerivAtFilter.comp` 的滤子换成了点对上的，`LinearMap.finrank_range_add_finrank_ker` 从 `DivisionRing` 放宽到 `Ring`），1 张是 `Module.End R M` 和 `M →ₗ[R] M` 写法不同，没放过。7 张 `not found:`，手工看了其中 5 张的页面，确实没有这个名字；挪到了哪里，现在查不到。2 张是类的字段（`not compared:`）。
  - **TheoremGraph 实测（2026-12-18，10 个查询返回的 200 个声明，对 mathlib4 33aea43 的文档）：** 164 条 passed，22 条 `type may differ:`，14 条 `not found:`。14 个名字文档的索引里确实都没有，其中 1 个查到了新名字。22 条里至少 6 条只是打印不同（连着的 `∃` 怎么分组，`.comp` 现在写成 `∘SL`，集合 `{f | …}` 里 `f` 的类型卡片没写），照旧报成不同；其余大多是 Mathlib 改了陈述（如 `Ring` 放宽成 `Semiring`）或参数顺序。
  - **Mathlib 结果存多久：** 找到、类型不同、类型被截断、页面里没有这个声明，这几种结果存 7 天，和 LeanSearch 搜索结果的缓存一样长（`verify.HOLDS_FOR`）。过期后再搜到不显示，`get_card` 打开以前的卡片也不显示（卡片存 180 天，#38）。没有模块页、字段、读不到都不存。
- **缓存：** 运行时用本地 SQLite 缓存上游的原始响应和生成的卡片（`src/mathcite/cache.py`，2026-12-09 实现）。测试和评测能复现，不靠这个缓存，靠提交进仓库的 fixture（见下）。
  - 存的是上游原样返回的响应，键是“上游 + 请求”。每次读出来都用当前的适配器重新解析，所以修了适配器，缓存里的旧响应也跟着修好。只存解析成功的响应；限流、报错、格式变了的都不存。
  - 有效期内直接用缓存，不问上游：默认 1 天，TheoremSearch、LeanSearch 和 TheoremGraph 7 天（索引变得慢，TheoremSearch 一次要约 10 秒）。实测同一个查询从 11 秒降到 0.4 秒。
  - 过了有效期的响应再留 30 天，只作降级：上游超时、限流或报错时，拿它顶上，状态里照实写上游的故障，并写明这批结果是哪天取的（`UpstreamStatus.cached_at`）。卡片的 `provenance` 时间始终是上游当初给出的时间，不是读缓存的时间。
  - 卡片按 `card_id` 存 180 天，`get_card` 能打开之前会话里出现过的卡片。
  - 另记每次真正发出去的请求：上游、结果、耗时、剩余额度，只留 1 天（#9，2026-12-12）。用缓存答的和本地来源不算。用在两处：`list_upstreams` 显示最近 24 小时答上几次、通常多久、最慢多久；上游又一次失败时，`upstreams:` 那一行写明 “3 of its last 5 calls failed”，agent 就知道重试多半没用，可以用 `upstreams` 参数先跳过它。不报 p95：一台机器一天只有几次到几十次调用，p95 基本就是最慢的那次。关掉缓存就没有这份记录，工具会照实说不知道。
  - **不等一直失败的上游（2026-12-18）：** 搜索要等最慢的一家，LeanSearch 挂掉的那几天，每次搜索都白等到超时，一次要近 30 秒。所以一家连着两次等了 5 秒以上又失败，之后 10 分钟的搜索就不问它（`adapters/base.py` 的 `resting`），状态是 `skipped`，写明什么时候再问；有旧缓存照样拿来顶上。很快就失败的不算：不耽误时间，而且可能是查询本身的问题（Loogle 读不懂的写法）。只剩它一家可问时照常问，agent 单独点名一家也就一定会问。评测（`bench`）直接调 `run_adapter`，从不跳过。
  - 缓存坏了、打不开、写不进，都只当没命中，记一条警告，搜索照常进行。缓存里没有凭证：键由请求生成，key 只在传输层发送时才加上。
  - 位置按系统（Windows 是 `%LOCALAPPDATA%\mathcite\cache.sqlite3`，Linux 是 `~/.cache/mathcite/`，macOS 是 `~/Library/Caches/mathcite/`）；`MATHCITE_CACHE` 可以换路径，设成 `off` 就关掉。`mathcite cache` 看占用，`mathcite cache --clear` 清空，`mathcite search --no-cache` 单次不用缓存。

**适配器约定（参考 monid）**

monid 和本项目只在“接很多家上游”这一层重合：它每次挑一家上游、原样返回、按次计费；本项目是多家并发、合并、核验。所以只借它接上游和测试的做法，不借它的编译器、计费和 TypeScript 技术栈。

每个上游一个目录 `adapters/<name>/`，里面是 `adapter.py`、`fixtures/`、`test_adapter.py`。适配器是一份声明加三个纯函数：

```python
ADAPTER = Adapter(
    name="theoremsearch",
    summary="…",                  # 一行，给列表用
    docs_url="https://theoremsearch.com",
    covers=(SourceType.arxiv, SourceType.wiki),
    terms="…",                    # 内容许可和服务条款，知道多少写多少
    build_request=build_request,  # Query -> HttpRequest，不做 IO
    items=items,                  # 解析好的响应 -> 结果列表，原样取出，不做 IO
    to_record=to_record,          # 其中一条 -> SourceRecord；返回 None 表示有意不收（如已撤稿）
    timeout_s=30.0,
    rate_limit=RateLimit(min_interval_s=1.0),
    auth=None,                    # 或 Auth(env="STACKEXCHANGE_KEY", param="key")
    notes=("`label` 字段为空，定理编号在 `name` 里", ...),  # 坑、哪些是模型写的、何时换一家
)
```

- **统一执行：** 限速、凭证、超时，以及把失败转成状态，都只在 `run_adapter` 和传输层写一次，每家共用。
- **失败是数据：** 超时、限流、非 2xx、响应格式变了，都变成 `UpstreamStatus` 返回，不抛异常。只有个别几条格式不对时，跳过它们，其余照常返回，状态里写明跳过几条、第一条错在哪；一条都读不出来才算整家出错（#39）。
- **凭证只在传输层加：** 适配器和 fixture 里永远不出现 key。
- **录制回放：** `mathcite record <上游> <场景> --query …` 真调一次，把请求和响应（不含 headers）存成 `fixtures/<场景>.json`。测试从 fixture 回放，不联网。真实错误录不到时手写一份，文件名加 `synthetic-` 前缀。
- **AGENT.md：** 把它、上游 API 文档和参考适配器（TheoremSearch）一起交给编程 agent，就能写出新适配器。CI 不联网，所以评审只需要看适配器是否如实描述了上游。

**技术选型：** Python（上游大多给 Python 示例，数学社区也熟），官方 MCP Python SDK（已是 2.x，`FastMCP` 改名为 `MCPServer`），httpx 做并发请求，SQLite 做缓存，卡片格式用 Pydantic 定义并导出 JSON Schema。也可以用 TypeScript，MCP 生态同样成熟，但数学用户更少。

## 上游接入顺序

先接 TheoremSearch 和 LeanSearch：一个管论文、一个管 Mathlib，两家合起来就能做出“论文定理 + 对应 Lean 名”这张最有价值的卡片（recommended）。

| 顺序 | 上游 | 覆盖 | 接口（标“实测”的已于 2026-12-09 在本机调通，其余据官方页面） | 为什么排这里 |
| --- | --- | --- | --- | --- |
| 1 | [TheoremSearch](https://theoremsearch.com)（华盛顿大学） | arXiv 约 920 万条 + ProofWiki、Stacks Project 等约 3.9 万条 | **实测：** `POST api.theoremsearch.com/search`，`{"query", "n_results"}`；按 [OpenAPI](https://api.theoremsearch.com/openapi.json) 还能按来源、作者、类型、标签、年份过滤。返回 `theorems[]`，每条有 `name`（定理编号如 “Theorem 1.1”；ProofWiki 则是页面标题）、`body`（原文 LaTeX）、`slogan`、`theorem_type`、`score`、`paper`（`paper_id` 带版本号、作者、年份、链接）。`label` 为空。一次约 3–10 秒。另有 MCP 工具 `theorem_search` | 量最大；结果已带原文 LaTeX、定理编号、论文元数据，离卡片最近 |
| 1 | [LeanSearch](https://leansearch.net/)（北大） | Mathlib | **实测：** `POST leansearch.net/search`，`{"query": [...], "num_results"}`，每个查询返回一个列表。每条有 `name`、`module_name`、`kind`、`type`、`signature`、`informal_name`、`informal_description`（后两项由 LeanSearch 用模型生成）和 `distance`。结果经过重排，顺序和 `distance` 不一致；不返回 Mathlib 版本 | 自然语言搜 Mathlib 的主流工具，补上 Lean 那一侧 |
| 1 | Stack Exchange API：MathOverflow + Math Stack Exchange | 两个站的全部公开问答 | **实测：** `GET api.stackexchange.com/2.3/search/advanced`，`filter=withbody` 带正文；换成自定义 filter（`withbody` 加上 `question.answers` 和答案的正文、作者、票数、许可）后，答案随问题一起返回，不多花额度。搜索接口有时不返回老帖子（CC BY-SA 3.0 那批）问题本身的 `content_license`，同一个问题换 `/questions` 接口就有；拿不到就留空，不按日期推算。不带 key 时返回的 `quota_max` 是 300（每 IP 每天）；每个帖子带自己的 `content_license`；限流时返回 HTTP 400 + `error_id` 502，而不是 429。免费注册 key 后的额度据第三方整理约 1 万次；要遵守返回里的 `backoff` | 论坛里唯一有正规公开 API 的；研究级问答和“这个结论在哪本书里”多半在这里 |
| 2 | [Loogle](https://github.com/nomeata/loogle) | Mathlib 和 Lean 自带的库，按类型和子表达式 | **实测（2026-12-18）：** `GET loogle.lean-lang.org/json?q=…`，不要 key，作者说格式不保证稳定。每条有 `name`、`type`（不含名字）、`module`、`doc`（源码里的文档注释），没有 `kind` 和链接；最多给 200 条，不能指定条数，`count` 是总数。模式用不了（语法错、名字不存在、搜得太久）也是 HTTP 200，内容是 `error`，常带 `suggestions`；后端崩溃同样是 200，只有 `error`；忙不过来是 503。它照字面匹配：`Differentiable ℝ _ → Continuous _` 搜不到，因为 Mathlib 写的是一般的域，换成 `_` 就有。没写限速，我们每次间隔 5 秒。一次约 2–8 秒。由 Lean FRO 提供，[条款](https://lean-lang.org/terms/)写明内容只许个人、非商业使用；代码 Apache-2.0，可以自己跑一份，用 `MATHCITE_LOOGLE_URL` 指过去 | agent 手上已有 Lean 目标时最准，接入成本低 |
| 2 | [LeanExplore](https://pypi.org/project/lean-explore/) | Mathlib、Batteries 等多个 Lean 包 | MCP（`search`、`get_by_id`、`get_dependencies`）；可本地跑 | 有依赖关系，可本地部署，不怕上游挂掉 |
| 1 | [TheoremGraph](https://www.theoremsearch.com/docs)（同 TheoremSearch 团队） | Mathlib（v4.27 全量，加 v4.28、v4.29 新增的）和其他 Lean 项目；另有约 4.8 万对“论文 ↔ Lean”匹配 | **实测（2026-12-18）：** `GET api.theoremsearch.com/graph/embedding`，`query`、`n_results`、`formality=formal`、`paper_filter=Mathlib`。每条有 `name`、`kind`、`body`（完整签名，不截断）、`slogan`（模型写的说明）、`external_id`（如 `Mathlib_v427`）、`score`；没有模块和链接。一次约 2–5 秒。判过的配对 API 不给 | `find_formal` 的第二家，LeanSearch 挂了也能用。配对看过，不收（#25，见“几处关键做法 · 论文↔Lean”） |
| 3 | zbMATH Open | 论文级书目和评论 | **实测（2026-12-19）：** `GET api.zbmath.org/v1/document/_search?search_string=arxiv:<编号>`，不要 key，查不到返回 404；一次 4–18 秒。数据按 CC BY-SA 4.0。网站 zbmath.org 的 robots.txt 不许 AI 抓取，只用 API | `verify_source` 用它补论文的正式版（期刊、DOI、MSC 分类），不提供定理，所以不在 `ADAPTERS` 里 |
| 第二阶段 | [Matlas](https://matlas.ai/)（北大） | 期刊约 43.5 万篇 + 教材约 1900 本 | 有 API 文档 | 唯一覆盖期刊和教材的；内容来自有版权的 PDF，要先问清能否转用 |
| 第二阶段 | AoPS、中文论坛（知乎、贴吧等） | 竞赛题讨论、中文问答 | 没查到公开 API，只能抓网页 | 条款和反爬都不友好，先问清条款再定 |

排序的依据：先拿最大、最接近卡片格式的两家把核心流程跑通；有公开代码或可本地部署的排在前面，因为单个维护者的服务随时可能下线。

**实测情况：** TheoremSearch、LeanSearch、Stack Exchange 已于 2026-12-09 在本机调通，TheoremGraph 和 Loogle 于 2026-12-18 调通，真实返回录在 `src/mathcite/adapters/*/fixtures/`；zbMATH Open 于 2026-12-19 调通，返回录在 `src/mathcite/verify/fixtures/`。LeanExplore 接入时走同样的流程：先用 `record` 录 fixture，看清真实字段，再写适配器。LeanExplore 的两份文档说法不一（一份说托管服务免注册，另一份说要 API key），要以实测为准。

## AI 产出的结果

2026 年起，AI 实验室开始成批公开 AI 做出的新结果。它们和已发表的定理不同：多数没有同行评审，有的附了 Lean 证明，有的只有论文。mathcite 把它们单独收成一组，卡片上始终写明“谁做的、靠什么支撑”，不和已有定理混在一起。

**来源（2026-12-09 接入）**

| 来源 | 内容 | 接入方式 |
| --- | --- | --- |
| [openai/math](https://github.com/openai/math) | 767 篇手稿（`preprints/`），按“家族”整理在 `CONTENTS.md`；`lean/` 里有形式化，`lean/docs/NNN.md` 说明每个家族形式化了什么，`ComparatorChallenges/` 是可机器比对的陈述 | 本地目录：读固定 commit，生成 `catalog.json` |
| [anthropics/formal-math](https://github.com/anthropics/formal-math) | 6 个 Lean 项目（不是 3 个）：其中 zeta23、3sum-apsp 是别人论文的形式化，其余是 Claude 自己的结果、论文放在同目录；CI 要求挑战文件以外没有 `sorry`，并用 Palomar 的 comparator 比对 | 同上 |
| [google/gemini-math](https://github.com/google/gemini-math) | 3 篇论文（LaTeX）；2 篇附 Lean 包，用 `#print axioms` 自查，但没写明哪条是论文主定理 | 同上 |
| [Hexagon](https://hexagonmath.org)（hexagonmath.org） | 类 arXiv 的预印本平台，专收 AI 辅助或 AI 生成的数学论文；有审核但不是同行评审；每篇声明用了哪些 AI 工具、人理解了多少，可附 Palomar / Mathlib 等形式化链接 | 实时 HTTP：`GET /api/v1/works?q=…` |

**三档：生产方自己怎么说（`ai_origin.claim_status`）**

- `formal`：生产方公开了 Lean 证明，并说除挑战陈述外没有 `sorry`。
- `paper`：只有论文或手稿。
- `claim`：只有一句声明（目前四个来源里还没有这一档的条目，留给以后接新来源）。

这是生产方自己的说法，背后是它们自己的检查：formal-math 的 CI 要求挑战文件以外没有 `sorry`，并用 Palomar 的 comparator 比对陈述；OpenAI 用同样的 comparator 配置。

**原则：mathcite 不自己做验证，只记录上游的验证。** 编译 Lean、跑 comparator 很耗算力，这件事交给上游做；mathcite 如实抄下上游说了什么、在哪个 commit 说的，卡片上写明这是生产方的说法。`verification.formal` 仍然只表示“Lean 陈述和论文陈述对得上”，mathcite 没有判断过，所以保持 `unverified`。

**固定版本：** 每张卡片带 `repo`、`commit`、`path`、`toolchain` 和 comparator 配置路径。仓库更新后要手动 `mathcite ingest-ai-results` 重建目录再提交，所以引用永远指向一个确定的 commit。生产方文件里链到的 Lean 名一律标 `candidate`：OpenAI 一个家族常有几篇论文共用一份形式化说明，说明里没写哪条陈述对应哪篇，卡片会注明这一点。

**卡片怎么写：** OpenAI 的手稿以摘要为陈述（`kind: other`）；家族标题和概述只在家族只有一篇时才放到卡片上，免得把姊妹篇的结论安到这一篇头上（实测：Landau–Siegel 那篇和 7/8 半平面那篇同属一个家族）。还没写进 `CONTENTS.md` 的 31 篇只有标题。formal-math 用 README 表格里的陈述；gemini-math 取论文里第一个 `theorem` 环境。

**许可：** 三个仓库都是 Apache-2.0，卡片署名写生产方和 commit。OpenAI 的 README 说未形式化的结果可能有问题。Hexagon 每篇自带许可（CC BY 4.0、CC BY-SA 4.0 或 CC0 1.0），没有公布使用条款和限额，适配器按每秒 1 次请求。

**Hexagon 的实测（2026-12-09）：**

- 已在本机录了真实返回（`fixtures/happy.json`，查 “Hirsch conjecture”），字段和按 OpenAPI 手写的 `synthetic-shape` 一致。`synthetic-shape` 保留，用来覆盖真实返回里没有的两种情况：已撤稿的论文，以及带 `formalizations` 的论文。
- `formal` 只看结构化的 `formalizations` 字段，这个字段只在详情接口（`/api/v1/works/{id}`）里有，列表接口不带，所以搜索结果里附了形式化的论文也先显示成 `paper`。另外有些作者只在 `comments` 或 `provenance` 的正文里写了 Lean 证明的链接，没填这个字段（实测：hexagon:2611.01335 的 Lean 证明放在作者自己的 GitHub 上，详情接口的 `formalizations` 是空的）。正文不解析，不猜，这种也显示成 `paper`。

## 许可与合规

原则：MVP 不打包、不发布任何数据集，只在查询时实时取上游结果并转成卡片；每张卡片带自己来源的许可和署名，不给整体数据另定许可。这样风险最低，也最好解释。

**项目代码许可：** Apache-2.0（recommended），和 Mathlib、Loogle 一致，带专利授权条款；MIT 也行。

| 来源 | 内容许可 | 对本项目的要求 |
| --- | --- | --- |
| Mathlib / Lean 包 | Apache-2.0 | 可以引用声明名和类型；卡片里注明包名和版本。出处核验读 Mathlib 文档页（doc-gen4 从 Mathlib 生成），只留结果，测试 fixture 只留一个声明 |
| arXiv 论文 | 每篇自己选，有 CC BY、CC BY-SA、CC BY-NC-SA、CC0，也有只授权给 arXiv 发布的默认许可 | 按论文许可处理：默认许可的论文只给出处、链接和简短陈述，不缓存全文。TheoremSearch 也收默认许可的论文（2026-12-09 实测：fixture 里的 1703.00771、0910.4921 都是 arXiv 默认许可，之前以为它只收 CC BY / CC0，是错的），而且返回里没有许可，所以卡片的许可留空；出处核验读 arXiv HTML 时只留结果，不存全文，测试 fixture 只用 CC BY 的论文 |
| TheoremSearch、LeanSearch、LeanExplore 等服务 | 页面都没写服务条款和限额 | 遵守限速、做缓存；README 里致谢并写明依赖了哪些服务；建仓库后发邮件问一下能否被这样聚合 |
| zbMATH Open | 数据按 CC BY-SA 4.0，使用 API 即同意[条款](https://static.zbmath.org/legal/api-terms-and-conditions.html)，要求“合理速率” | `publication` 带自己的许可和署名，显示时写明来自 zbMATH Open；间隔至少 1 秒；不收评论和摘要 |
| Stacks Project | GNU FDL | 卡片注明 tag 和 FDL |
| ProofWiki | CC BY-SA（2026-12-18 看过它的许可页，没写版本号） | 卡片由 TheoremSearch 给出，注明页面链接 |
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

- 第一版 100 条左右，分析和线性代数各 50 条（已定），故意放进容易漏假设的：全局约定里藏着条件、Mathlib 版本更一般、同名定理有多个版本。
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

- 拿同一套基准直接测各个上游，结果本身就是对社区有价值的一份对比。
- 召回@k 由 `mathcite bench run` 测（用法见 `bench/README.md`）。论文结果是否命中由人对照参考陈述判断，Lean 结果按名字自动判。
- **默认条数（#18，2026-12-12）：** `search_theorems`、`search_forums`、`search_ai_results` 每家上游（论坛是每个站）默认 3 条，`find_formal` 默认 5 条；之前都是 5。依据：

  | | 前 3 条 | 前 5 条 | 从 5 降到 3 |
  | --- | --- | --- | --- |
  | `search_theorems`：至少一家找到 | 30/30 | 30/30 | 不丢；返回内容短 39% |
  | 　其中 TheoremSearch | 26/30 | 26/30 | 不丢 |
  | 　其中 LeanSearch，当时也就是 `find_formal` | 28/30 | 29/30 | 丢 la-012（排第 4） |
  | `search_forums`：至少一站有帖子在讨论这条定理 | 29/30 | 30/30 | 丢 an-004（排第 5）；返回内容短 38% |
  | `search_ai_results`：用名字里的词找回本地目录里的那一条 | 773/776 | 776/776 | 丢 3 条 |

  - `find_formal` 留 5：只有一家上游，没有另一家兜底，而且多出的两条平均只有 891 个字符（#18 估约 280 tokens）。等 #12 接入第二家再看。
  - **接入 TheoremGraph 以后（2026-12-18，同样 30 条）：**

    | | 前 3 条 | 前 5 条 | 前 10 条 | 排第 1 |
    | --- | --- | --- | --- | --- |
    | LeanSearch（2026-12-12 的结果） | 28 | 29 | 29 | 23 |
    | TheoremGraph | 25 | 29 | 30 | 11 |
    | 合起来，也就是现在的 `find_formal` | 29 | 29 | 30 | 21–22 |

    多找到的很少，排第 1 的还少了一两条；接它主要是为了 LeanSearch 挂掉时还有结果（2026-12-17 起它停了一天多）。默认仍是 5：两家都在时 3 条就够，只剩一家时 3 条会丢。LeanSearch 当天不通，用的是 12-12 存下的结果。
  - 论坛用每条定理的名字当关键词；Hexagon 另试了 19 篇，用标题里的短语去搜，都排第 1。
  - 谁判的：LeanSearch 按名字自动判；TheoremSearch 的 68 条和 LeanSearch 改判的 3 条由 Gemini 初判、Claude 复核（#22）；论坛由 Claude 判。都不是人工判的。
  - 局限：30 条都是教科书里的分析和线性代数定理，样本小，换成研究级的查询可能不一样。所以四个工具的描述里都写明默认值和上限，skill 里也写了找不到合适的就调大 `limit`。

**测试和漂移检查分开（参考 monid）：** 一类问题是“我们的代码对不对”，另一类是“上游有没有变”，两者分开跑，免得上游一改接口，就被误当成我们的 bug。

- **CI（`ci.yml`，每次提交）：** 只回放 fixture，不联网、不要 key。另外检查两件事：`card_id` 的生成结果和 `tests/test_ids.py` 里钉死的值一致（有人引用过的 id 不能变）；导出的 JSON Schema 和 `schema.py` 一致。MCP 协议层也在这里测（`tests/test_mcp_server.py`）：用 SDK 的进程内客户端真开一个 MCP 会话，配回放 transport，检查每个工具的名字、参数和描述，以及每个工具的返回和出错方式。另有一个 `package` 任务：打 wheel、装进干净环境，经 MCP stdio 起服务（`scripts/smoke_wheel.py`），确认 `catalog.json` 在包里、fixture 和测试不在，整个过程不联网。
- **漂移检查（`drift.yml`，每周一次，也可手动触发）：** 带 `@pytest.mark.live` 的测试实际调用每家上游，检查返回还能解析成卡片。失败说明上游变了：重新录 fixture，再改适配器。
- **评测同理：** 用 fixture 跑出可比的分数；用实时上游跑的分数单独报告。

## 风险

- **上游依赖：** 全部上游都是实验室或个人项目，没有服务承诺，可能改接口、加限额或下线。应对：每个适配器独立、可开关；一家失败不影响其他；优先接能本地部署的（LeanExplore、Loogle）；缓存兼做降级；每周的漂移检查会尽早发现上游的变化。
- **上游自己做了卡片：** 他们迭代很快，可能自己加上假设和 Lean 对应。应对：本项目的价值在跨家统一、公开的卡片格式和评测基准。如果上游直接输出这个格式，恰好是成功。
- **抽取出错：** 上游的抽取和配对都会错，其中有些本来就是上游用模型做的（如 TheoremGraph 的配对）。mathcite 自己不用模型（Zero-LLM），但照录的内容照样可能是错的。实测已经碰到一例：TheoremSearch 返回的一条 ProofWiki 陈述丢了 “iff”，成了 “Then $f$ is an injection $f$ is a surjection.”。应对：`verification` 如实标注，没核验的就写 unverified；用评测的“核验诚实度”卡住。
- **版权：** 见上节。MVP 不发布数据集，风险主要在第二阶段。

## 路线图

MVP 的完成标准：在 Claude Code 里装上 MCP server，问一句自然语言，能拿回带 arXiv 出处和候选 Lean 名的卡片，并且基准集有第一版分数。

**MVP（v0.1）**

- [x] 在本机实测 TheoremSearch、LeanSearch、Stack Exchange，录下 fixture（2026-12-09）
- [x] 适配器约定、fixture 录制回放、每周漂移检查、AGENT.md 和参考适配器（参考 monid）
- [x] 定 `theorem-card/v0.1` schema（Pydantic + JSON Schema，测试检查一致）
- [x] 接入 TheoremSearch、LeanSearch，跑通归一化和硬标识去重
- [x] 论坛搜索：经 Stack Exchange 官方 API 搜 MathOverflow 和 Math Stack Exchange，每张卡片带完整署名，附最多两个答案（原文照录、各自署名；2026-12-09）
- [x] MCP server：`search_theorems`、`get_card`、`find_formal`、`search_forums`（`get_card` 能打开 180 天内任何一次搜索出现过的卡片）
- [x] 出处核验（arXiv）：读 arXiv 那个版本的 HTML，确认陈述和编号存在；MCP 工具 `verify_source`（2026-12-09）
- [x] 出处核验（Mathlib）：确认声明在当前 Mathlib 里，类型和卡片一致（2026-12-09）
- [x] 本地 SQLite 缓存：省额度、上游失败时降级、`get_card` 跨会话（2026-12-09）
- [x] 基准集第一版约 100 条（分析、线性代数各 50 条；其中 70 条只做过 AI 对抗审核，见 `bench/README.md`）
  - [x] 评测脚本和第一份分数，并据此定了搜索的默认条数（#18、#22；2026-12-12）
- [x] README、演示动图、安装说明（2026-12-18；用法细节在 `docs/usage.md`，开发说明在 `CONTRIBUTING.md`）
  - [x] 一行安装：`uvx --from mathcite python -m mathcite.mcp_server`，仓库根目录带 `.mcp.json`（2026-12-09；2026-12-18 起从 PyPI 装，不再从 GitHub 装：启动从 7–11 秒降到约 1 秒，也不用装 git）。用 `python -m` 而不用 `mathcite-mcp`：Windows 上 uv 和 pip 生成的启动器 `.exe` 都没有签名，开着智能应用控制时会被拦下（本机实测：uv 刚生成的那次被拦下，之后有时又能跑，靠不住）。MCP Registry 的客户端运行的是 `uvx mathcite mcp`，绕不开启动器；2026-12-18 在同一台机器上试了多次都没被拦
  - [x] v0.1.0 发到 PyPI，登记到 MCP Registry（`io.github.libinyam/mathcite`；2026-12-18）。发布步骤见 `AGENT.md`
  - [x] Claude Code / Codex 插件，把工具和 skill 一起装上（#11，2026-12-18）：`.claude-plugin/` 里的 `plugin.json` 和 `marketplace.json`，插件就是仓库根目录，工具用 `.mcp.json`，skill 用 `skills/`，都不另存一份。Codex（0.179.0 实测）直接认这两个文件，所以不另写 Codex 的清单。`.mcp.json` 里的 `startup_timeout_sec` 只有 Codex 读：它默认只等 10 秒，第一次启动要约 20 秒
- [x] AI 产出的结果：openai/math、anthropics/formal-math、google/gemini-math（本地目录）和 Hexagon，MCP 工具 `search_ai_results`（2026-12-09）
- [x] 在本机录 Hexagon 的真实 fixture（2026-12-09）
- [x] 给 agent 的 skill，上游文字标明是引用（#10）；`list_upstreams` 和只问部分上游（#9；2026-12-12）

**v0.2：更全、更准**

- [x] `find_formal` 接入第二家：TheoremGraph 的 Mathlib 检索（#25，2026-12-18）
- [x] 接入 Loogle，工具 `search_lean`（#44，2026-12-18）
- [x] 用 zbMATH Open 补论文的正式版（#45，2026-12-19）
- [ ] 接入 LeanExplore
- [ ] `cite` 工具
- [ ] 拆假设、补全局约定（`hypotheses.origin`、`conventions`），只用确定的规则或照录上游，不用模型（#24）
- [ ] 照录上游给的论文↔Lean 配对和相似关系，写明上游怎么得出的（TheoremGraph 的配对看过，不收，#25；等有合适的上游）；exact 需上游给出类型检查对照。mathcite 自己不做语义去重，也不判断对应程度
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

## README 与项目名

**README（2026-12-18 定）：** 首页只放一句话定位、动图、几条亮点、安装命令、可以照抄的问题和两条使用前须知，其余链到 `docs/usage.md`（用法、核对结果的含义、排错）和 `CONTRIBUTING.md`（开发）。新的细节加到那两份里，不加到首页。

**仓库结构（已按此搭好）**

```
mathcite/
  AGENT.md                   # 给编程 agent 和贡献者：适配器约定和不能破坏的规则
  src/mathcite/
    schema.py                # 卡片格式（唯一定义处）
    ids.py                   # card_id 和去重键
    http.py                  # 请求/响应；live、recording、replay 三种传输
    adapters/
      base.py                # 适配器约定 + run_adapter
      theoremsearch/         # 参考实现：adapter.py、fixtures/、test_adapter.py
      leansearch/
      stackexchange/
      ai_results/            # 本地目录适配器（不发请求）
      hexagon/
    pipeline/                # 并发查询、合并（以后加关联、核验）
    render.py                # 给 agent 的压缩 Markdown
    mcp_server.py
    ai_results/              # AI 结果来源：manifest.toml（固定 commit）、catalog.json、读取脚本
    cli.py                   # search / record / upstreams / export-schema / ingest-ai-results
  schema/theorem-card-v0.1.json
  tests/                     # card_id 钉死、schema 一致、管线
  skills/mathcite/SKILL.md   # 给使用 mathcite 的 agent
  bench/                     # 基准集和评测脚本
  .github/workflows/         # ci.yml（回放）、drift.yml（每周实时）
  docs/design.md             # 本文档
```

**项目名：** 已定为 `mathcite`（2026-12-09 由 `theorem-cards` 改名）。改名的原因：“cards”容易被理解成背诵用的闪卡，而且它说的是输出格式，没说清用途，也就是给 agent 找可引用的数学出处。“定理卡片”留作数据格式的名字：mathcite 输出 theorem card。

## 待确认

- **上游接口：** TheoremSearch、LeanSearch、Stack Exchange 已实测（2026-12-09），TheoremGraph 的 Mathlib 检索和 Loogle 已实测（2026-12-18），zbMATH Open 已实测（2026-12-19）；LeanExplore 还没测。Stack Exchange 不带 key 每天 300 次已由返回的 `quota_max` 确认；带 key 的额度仍是第三方整理的数字。
- **实测发现和原设计不一样的地方：**
  - TheoremSearch 给的是原文 LaTeX：宏没展开，有的以 `\cite{…}` 开头（表示这条是从别处转引的）。“宏已展开”要等回 arXiv 源码核验时做。
  - TheoremSearch 不返回每篇论文的许可，卡片 `license.spdx` 先留空，只给署名。
  - ProofWiki 的结果里 `paper_id` 恒为 `"proofwiki"`，具体页面要从链接里取；页面标题就是定理的通用名，填进 `title`。
  - LeanSearch 不返回 Mathlib 版本，`formal.version` 留空；结果顺序和 `distance` 不一致，所以不从 `distance` 推分数，保留上游给的顺序。
- **因此对 schema 做的小改动：** `kind` 加 `other`；`source` 加 `title`；`formal.match` 加 `candidate`，`formal` 加 `url`；卡片加 `schema_version`。
- **AI 产出的结果：** Hexagon 列表接口不带 `formalizations`，附了形式化的论文要查详情接口才分得清；`ai_results` 的搜索是关键词匹配，等有统一的检索再换。目录 `catalog.json` 约 1.9 MB，随仓库提交，之后如果太大可以改成发布时生成。
- **代码许可：** 仓库里放的是 Apache-2.0（本文的推荐项）。如果改用 MIT，要改 `LICENSE` 和 `pyproject.toml` 两处。
- **各服务都没写使用条款。** 建议给 TheoremSearch 和 LeanSearch 团队各发一封邮件，说明是非商用开源聚合，问能否接入、有没有限额。
- **ProofWiki 和 Matlas 的内容许可未核实。**
- **示例卡片是示意。** 里面的教材编号和 Mathlib 名没有对着原书和当前 Mathlib 核过。
- **已定：** 第一版基准集为分析和线性代数各 50 条。

## 来源

- [monid](https://github.com/monid-ai/monid)（适配器约定、fixture 录制回放、漂移检查的参考）
- [TheoremSearch 主页](https://theoremsearch.com)（API 和 MCP 入口）
- [TheoremSearch OpenAPI](https://api.theoremsearch.com/openapi.json)（`/search` 的请求字段）
- [TheoremSearch 论文](https://arxiv.org/html/2602.05216v2)（索引字段、覆盖、arXiv 许可筛选）
- [LeanExplore MCP 文档](https://kellyjdavis.github.io/lean-explore/user-guide/mcp-server)
- [Loogle 仓库](https://github.com/nomeata/loogle)（JSON 接口、Apache-2.0）
- [Stack Exchange 数据许可说明](https://ia600508.us.archive.org/30/items/stackexchange/license.txt)
- [Stack Overflow：社区数据保护（2024-09）](https://stackoverflow.blog/2024/09/30/ongoing-community-data-protection/)
- [AoPS 服务条款](https://artofproblemsolving.com/company/tos)
- [zbMATH Open API 条款](https://api.zbmath.org/static/terms-and-conditions.html)
