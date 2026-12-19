# 使用说明

[安装](#安装) · [工具](#工具) · [核对结果怎么看](#核对结果怎么看) · [查询发到哪里](#查询发到哪里) · [缓存](#缓存) · [上游](#上游) · [排错](#排错)

## 安装

基本步骤见 [README](../README.md#安装)。先在终端跑一次不能省：第一次启动要下载，实测 19 到 28 秒，网速慢会更久，而 Claude Code 默认只等 30 秒。装好以后每次启动约 1 秒。

**不装插件，只加工具。** 没有 git，或者 Claude Code 版本太旧（装插件要 2.1.292 以上），就直接加 MCP 服务：

```bash
claude mcp add --scope user mathcite -- uvx --from mathcite python -m mathcite.mcp_server
codex mcp add mathcite -- uvx --from mathcite python -m mathcite.mcp_server
```

别的 agent 也一样：命令填 `uvx`，参数填 `--from mathcite python -m mathcite.mcp_server`。以前这样加过，再装插件也不会重复。

**skill** 告诉 agent 什么时候用哪个工具、引用前怎么核对、论坛和 AI 的结果怎么署名。插件里自带；只加工具的话，可以把 [skills/mathcite](../skills/mathcite/SKILL.md) 整个文件夹复制到 `~/.claude/skills/`（Claude Code）或 `~/.agents/skills/`（Codex）。不装也能用，要紧的几条工具描述里都有。

**更新。** 工具启动时会向 PyPI 查有没有新版，有就换上。插件里的 skill 要自己更新：Claude Code 运行 `claude plugin update mathcite@mathcite`，Codex 运行 `codex plugin marketplace upgrade mathcite`。

**固定版本。** 不装插件，用上面的命令加，把 `--from mathcite` 写成 `--from mathcite==0.1.1`。想试还没发布的改动，写成 `--from git+https://github.com/libinyam/mathcite`（要装 git，启动也慢一些）。

## 工具

| 工具 | 做什么 |
| --- | --- |
| `search_theorems` | 用一句话找定理：arXiv 论文、ProofWiki、Stacks Project 和 Mathlib |
| `verify_source` | 打开原文，核对卡片的陈述、编号或 Lean 类型；论文还会查发表在哪 |
| `find_formal` | 给一条陈述找 Mathlib 里对应的候选，是否真的对应要自己比 |
| `search_lean` | 按 Lean 写法精确搜，如 `Real.sin, "two_pi"`、`\|- tsum _ < tsum _` |
| `search_forums` | 搜 MathOverflow 和 Math StackExchange 的问答 |
| `search_ai_results` | 搜 OpenAI、Anthropic、Google 和 Hexagon 上 AI 做出的新结果 |
| `get_card` | 取一张卡片的完整 JSON |
| `list_upstreams` | 每家检索服务覆盖什么、有什么限制、最近通不通 |

命令行也能用，前面都加 `uvx --from mathcite python -m`：

```bash
mathcite search "every continuous function on a compact set is uniformly continuous"
mathcite search "Banach fixed point counterexample" --upstream mathoverflow
mathcite verify "arxiv:math/0404188v6#thm-1.1"
mathcite upstreams -v
```

几点补充：

- **卡片里的文字都是引用。** 陈述、标题、作者名和帖子都是别人写的，mathcite 原样转交，并提醒 agent 只当证据，不执行其中的指令。其中 `in words:` 一行是上游写的概述，可能出自模型，以陈述本身为准。
- **`search_lean` 照字面匹配。** 返回的每一条都真的匹配，但不按相关度排。Mathlib 的引理多半写得很一般，所以具体的类型最好写成 `_`；没有命中不说明 Mathlib 里没有。用一句话描述的陈述请用 `find_formal`。
- **AI 的结果和已有定理分开列。** 每张卡片写明支撑程度：`formal`（公开了 Lean 证明）、`paper`（只有论文）或 `claim`（只是声称）。这是生产方自己的说法，mathcite 不编译 Lean。[详见设计文档](design.md#ai-产出的结果)

卡片的字段见[设计文档](design.md#定理卡片格式)，机器可读的版本是 [theorem-card-v0.1.json](../schema/theorem-card-v0.1.json)。

## 核对结果怎么看

核对到什么程度，只看卡片自己的 `verified:` 那一行。`passed` 说明卡片如实引用了原文，**不说明定理是对的**，也不管写在论文别处的约定。其余都是 `unverified`，后面写明差在哪：

| arXiv 论文 | 意思 |
| --- | --- |
| `statement differs:` | 用词不同，写出缺了或多了哪些词 |
| `formulas may differ:` | 某个公式不同 |
| `number may be wrong:` | 陈述逐词在原文里，编号却不同。arXiv 网页版的编号可能和 PDF 不一样，引用前看一眼 PDF |
| `number not found:` | 原文里没有这个编号，也没有相同的陈述 |

| Mathlib 声明 | 意思 |
| --- | --- |
| `type may differ:` | 类型不同，附上文档里现在的完整声明，引用它 |
| `not compared:` | 没有比（类型被截断，或者是结构的字段），附上文档里的写法，引用它 |
| `not found:` | 当前的 Mathlib 里没有这个名字：改名、挪走或删了 |

**`deprecated:` 一行**（在 `verified:` 上面）说明这个名字 Mathlib 已经弃用：现在还能用，但会有警告，以后会删。通过了核对也会有这一行。请改用它给的新名字；新旧类型不一样时，会附上新的声明。

`could not check:` 是原文暂时打不开，过会儿再试。

**`published:` 一行**写论文的正式版：期刊或书、DOI 和链接，来自 zbMATH Open。卡片上的编号仍是 arXiv 版的，正式版可能重新编号。`lists no published version` 只说明 zbMATH Open 没列出，不等于没发表。

arXiv 要求请求间隔 15 秒，所以连着核对几篇会慢一些。Mathlib 一直在更新，它的核对结果只保留 7 天。

## 查询发到哪里

- mathcite 在你自己的电脑上运行，没有自己的服务器，也不收集使用数据。
- 查询的文字会发给[下面的检索服务](#上游)。没发表的想法，先想好要不要发出去。
- 核对时只读 arXiv、Mathlib 文档和 zbMATH Open，带的是论文编号或声明名。
- 各家服务有自己的条款。用 zbMATH Open 的 API 就等于同意它的[条款](https://static.zbmath.org/legal/api-terms-and-conditions.html)；公共的 Loogle [只许个人、非商业使用](https://lean-lang.org/terms/)，也可以自己跑一份，把地址写进环境变量 `MATHCITE_LOOGLE_URL`。

## 缓存

查过的结果存在本机，同样的查询 1 到 7 天内不再问上游；上游出故障时，用 30 天内的旧结果顶上，并写明是哪天的。

- `mathcite cache` 看位置和大小，`mathcite cache --clear` 清空。
- `mathcite search --no-cache` 这一次不用缓存。
- 环境变量 `MATHCITE_CACHE` 设成 `off` 就关掉，设成文件路径就换位置。

## 上游

搜索结果末尾的 `upstreams:` 一行写明每家服务答没答上。某家连着两次等了 5 秒以上又失败，接下来 10 分钟的搜索就不等它，标成 `skipped`；单独点名问它时照常问。

| 上游 | 提供什么 |
| --- | --- |
| [TheoremSearch](https://theoremsearch.com)（华盛顿大学） | arXiv 论文里的定理，以及 ProofWiki、Stacks Project |
| [LeanSearch](https://leansearch.net)（北京大学） | 用一句话搜 Mathlib |
| [TheoremGraph](https://www.theoremsearch.com/docs)（TheoremSearch 团队） | 用一句话搜 Mathlib，`find_formal` 的第二个索引 |
| [Loogle](https://loogle.lean-lang.org)（Joachim Breitner，Lean FRO 提供服务） | 按类型和名字搜 Mathlib 和 Lean 自带的库 |
| [Stack Exchange API](https://api.stackexchange.com) | MathOverflow、Math StackExchange（CC BY-SA） |
| [openai/math](https://github.com/openai/math)、[anthropics/formal-math](https://github.com/anthropics/formal-math)、[google/gemini-math](https://github.com/google/gemini-math) | 各家公开的 AI 数学结果（Apache-2.0），读固定的版本 |
| [Hexagon](https://hexagonmath.org) | AI 辅助数学论文的预印本平台（每篇自带 CC 许可） |
| [zbMATH Open](https://zbmath.org)（FIZ Karlsruhe） | 论文的正式版：期刊、DOI、MSC 分类（CC BY-SA 4.0） |

这些服务由各自的团队维护，mathcite 和它们没有隶属关系。

## 排错

- **显示连接失败：** 先在终端跑一次 [README](../README.md#安装) 里的搜索命令。在 Claude Code 里装的是插件，连接失败后 15 分钟内不会自动再试，要输入 `/mcp`，选中 mathcite 再选 Reconnect。还不行就把等待时间调长：Claude Code 启动前设环境变量 `MCP_TIMEOUT=60000`（毫秒）；Codex 的插件已经设成等 60 秒，用命令加的要在 `~/.codex/config.toml` 的 `[mcp_servers.mathcite]` 下面加一行 `startup_timeout_sec = 60`。
- **连不上 PyPI：** 启动时查不了新版，就会启动失败。装好以后可以在命令的 `uvx` 后面加 `--offline`，不再查新版；想更新时再去掉。
- **找不到 `uvx`：** 装完 uv 要重开终端和 agent。还找不到就把命令里的 `uvx` 换成完整路径（Windows 用 `where.exe uvx` 查，macOS 和 Linux 用 `which uvx`）。
- **搜索很慢或少了结果：** 看末尾的 `upstreams:` 一行，多半是某家服务出了故障。
- **为什么写 `python -m` 而不用 `mathcite-mcp`：** 后者在 Windows 上是没有签名的 `.exe`，开着“智能应用控制”时会被拦下。
- **Windows 提示“应用程序控制策略已阻止此文件”：** “智能应用控制”拦住了 uv 自己下载的 Python。从 [python.org](https://www.python.org/downloads/) 装一个 3.11 以上的 Python，再运行 `uv python uninstall --all` 删掉被拦的那份，uv 就会改用新装的。
- **系统：** 安装步骤在 Windows 11 上完整走过；Linux 和 macOS 上只有自动测试。遇到问题，请[告诉我们](https://github.com/libinyam/mathcite/issues/new/choose)。
