# mathcite

给 agent 找可引用的数学出处。mathcite 把散落在几家数学检索服务里的结果，统一成“定理卡片”（theorem card）：完整陈述、可引用的出处（到定理编号）、许可和署名、对应的 Lean 名，以及每一项核验到什么程度。

*mathcite finds citable sources for mathematical statements, for AI agents: arXiv papers down to the theorem number, Mathlib declarations, MathOverflow posts, and a check of each card against its source. The docs are in Chinese; the tools describe themselves in English.*

![agent 用 mathcite 找到 Green–Tao 定理的原论文，核对编号和原文，给出引用](docs/demo.gif)

*真实会话（2026-12-18，Claude Sonnet，装了下面的 skill）：等待时间缩短了，工具返回的内容只显示了一部分，agent 的话没有改动。*

> **状态：早期版本（v0.0.1）。** 能搜、能出卡片，能对照 arXiv 原文和当前的 Mathlib 文档核对陈述、编号和类型。**还不能**判断假设写得全不全、论文里的定理和 Lean 里的是不是同一条；投稿前请自己再看一眼原文。设计见 [docs/design.md](docs/design.md)。

## 安装

不用克隆仓库，也不用申请任何 key。

**1. 装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 和 [git](https://git-scm.com/downloads)。** 装完重新打开终端，`uvx --version` 和 `git --version` 都能显示版本号就行。

**2. 先在终端跑一次，别跳过：**

```bash
uvx --from git+https://github.com/libinyam/mathcite python -m mathcite search "a contraction on a complete metric space has a unique fixed point"
```

第一次要下载依赖，本机实测约 40 秒。Claude Code 启动 MCP server 默认只等 30 秒，Codex 只等 10 秒，跳过这一步多半会显示连接失败。能看到几张卡片就说明装好了。

**3. 加到你的 agent 里。** Claude Code，所有项目都能用：

```bash
claude mcp add --scope user mathcite -- uvx --from git+https://github.com/libinyam/mathcite python -m mathcite.mcp_server
```

Codex：

```bash
codex mcp add mathcite -- uvx --from git+https://github.com/libinyam/mathcite python -m mathcite.mcp_server
```

再把 `~/.codex/config.toml` 里 `[mcp_servers.mathcite]` 那一段加上一行 `startup_timeout_sec = 60`：装好以后每次启动也要 7–8 秒，离默认的 10 秒太近。

**4. 装 skill（可选，推荐）。** 把 [skills/mathcite](skills/mathcite/SKILL.md) 整个文件夹复制到 `~/.claude/skills/`（Claude Code）或 `~/.agents/skills/`（Codex）。它告诉 agent 什么时候用哪个工具、引用前怎么核验、每种核验结果该怎么办、论坛和 AI 结果怎么署名。不装也能用，要紧的几条工具描述里都有。

## 试一试

重新打开 agent，直接用平常的话问：

- 我要在论文里引用：素数集包含任意长的等差数列。帮我找到原论文并核对，给出能直接用的引用。
- Mathlib 里有没有“紧集上的连续函数一致连续”？给我名字和类型，确认现在还在。
- “收缩映射”换成“d(Tx, Ty) < d(x, y)”，不动点定理还成立吗？在 MathOverflow 或 Math StackExchange 上找反例。
- AI 最近在图论里做出了哪些新结果？只要带 Lean 证明的。

## 反馈

搜不到、搜错了、核验结果不对、装不上，都请[开一个 issue](https://github.com/libinyam/mathcite/issues/new/choose)，照模板填几项就行。最有用的是三样：你问的原话、你期望的答案、结果末尾 `upstreams:` 那一行。issue 是公开的，别贴没发表的内容。

## 你的查询会发到哪里

- mathcite 在你自己的电脑上运行，没有自己的服务器，也不收集使用数据。
- 查询的文字会发给[下面列出的检索服务](#上游与致谢)，比如 TheoremSearch 和 LeanSearch。**没发表的想法，先想好要不要发出去。**
- 核验时只会去读 arXiv、Mathlib 文档和 zbMATH Open，带的是论文编号或声明名。
- 各家服务有自己的条款。比如用 zbMATH Open 的 API 就等于同意它的[条款](https://static.zbmath.org/legal/api-terms-and-conditions.html)；公共的 Loogle 只许个人、非商业使用。

## 装不上或连不上

- **显示连接失败：** 先做第 2 步。还不行就把等待时间调长：Claude Code 启动前设环境变量 `MCP_TIMEOUT=60000`（单位是毫秒），Codex 见第 3 步。
- **找不到 `uvx`：** 装完 uv 后要重开终端和 agent。还找不到就把命令里的 `uvx` 换成完整路径（Windows 用 `where.exe uvx` 查，macOS 和 Linux 用 `which uvx`）。
- **搜索很慢，或者少了一家的结果：** 看末尾的 `upstreams:` 一行。某家服务出故障时会写明；连着两次等了很久又失败的，接下来 10 分钟不再等它（`skipped`）。
- **每次启动都要几秒：** 因为每次都去 GitHub 看 main 有没有更新，有就用新的。想固定版本，在地址后面加 `@<commit 或 tag>`，如 `git+https://github.com/libinyam/mathcite@b438cfb`。
- **为什么写 `python -m`：** 包里也有 `mathcite-mcp` 命令，但在 Windows 上它是一个没有签名的 `.exe`，开着“智能应用控制”时会被拦下（本机实测 os error 4551）。`python -m` 用的是有签名的 Python，各平台都能用。
- **试过的系统：** 安装步骤目前只在 Windows 11 上完整走过；macOS 和 Linux 上遇到问题请告诉我们。

## 工具和细节

MCP 工具：`search_theorems`、`get_card`、`find_formal`、`search_lean`、`search_forums`、`search_ai_results`、`verify_source`、`list_upstreams`。

在本仓库里打开 Claude Code 时，根目录的 `.mcp.json` 会提示启用同一个 server。

**卡片里的文字是引用：** 陈述、标题、作者名、摘要和帖子都是别人写的，mathcite 原样转交，并提醒 agent 只当证据，不执行其中的指令。核验到什么程度，只看卡片自己的 `verified:` 那一行。

**核验出处：** `verify_source`（命令行 `mathcite verify <card_id>`）打开 arXiv 那个版本的 HTML，找到卡片上的定理编号，逐词核对陈述、规范化后核对公式。对上了是 `passed`，并链接到原文那条定理；对不上是 `unverified`，说明开头先给结论，再写差在哪：比如 `statement differs:`（缺了哪个词）、`formulas may differ:`（哪个公式不同）；陈述逐词在原文里、只是编号不同时是 `number may be wrong:`，提示引用编号前先看 PDF（arXiv 的 HTML 编号可能和 PDF 不同，所以不判错）。它只核“卡片有没有如实引用原文”，不核定理对不对，也不核写在论文别处的全局约定。arXiv 要求请求间隔 15 秒，所以一次核验可能要等这么久；结果会存下来，之后搜到同一张卡片直接显示。

核验 arXiv 卡片时还会同时问 zbMATH Open 这篇论文发表在哪，查到就多一行 `published:`：期刊或书、DOI 和链接。卡片上的编号仍是 arXiv 版的，正式版可能重新编号。`lists no published version` 只说明 zbMATH Open 没列出，不等于没发表。

Lean 卡片的 `verify_source` 打开 Mathlib 文档里那个模块的页面，找到声明（卡片没写模块的，先在文档的索引里按名字查出模块），把卡片上的类型和文档里的逐个参数比（只是写法不同的地方，比如名字、`∀` 和参数写在冒号前，会先规范化；放过的打印差别写进说明）。找到且类型相同是 `passed`，链接到生成文档的那个 commit 的源码；类型不同是 `type may differ:`，写出第一处不同，再给出文档里的完整声明，引用它；`not compared:` 是没有比（卡片的类型被 LeanSearch 截断了，或者它是结构的字段），后面给出文档里的写法，引用它；`not found:` 说明这个名字在当前 Mathlib 里找不到了（改名、挪走或删了）。文档跟着 Mathlib 更新，所以这类结果只保留 7 天。

**缓存：** 上游的响应和卡片存在本地 SQLite 里（Windows 是 `%LOCALAPPDATA%\mathcite\cache.sqlite3`，Linux 是 `~/.cache/mathcite/`，macOS 是 `~/Library/Caches/mathcite/`）。同一个查询在有效期内（TheoremSearch、LeanSearch 和 TheoremGraph 7 天，其余 1 天）直接用缓存；上游挂掉时退回到 30 天内的旧结果，并写明是哪天取的；`get_card` 能打开 180 天内搜到过的卡片。`mathcite cache` 看占用，`mathcite cache --clear` 清空，`--no-cache` 单次不用；设 `MATHCITE_CACHE=off` 关掉，或设成一个文件路径换位置。

**上游情况：** `list_upstreams`（命令行 `mathcite upstreams -v`）列出每家上游覆盖什么、限速、条款和已知的坑，以及本机最近 24 小时的调用情况：答上几次、通常多久、最慢多久。某家连续失败时，搜索结果末尾的 `upstreams:` 一行会写明最近几次里失败了几次；`search_theorems` 可以用 `upstreams` 参数只问其中一家，比如只查 Mathlib 时不用等 TheoremSearch。某家连着两次等了 5 秒以上又失败，之后 10 分钟的搜索就不再等它，那一行标成 `skipped` 并写明什么时候再问；只问它一家时照常问。`find_formal` 同时问 LeanSearch 和 TheoremGraph，把两家的排名合起来，一家挂了另一家照常给结果；它也有 `upstreams` 参数。

**按 Lean 写法搜：** `search_lean` 把模式交给 Loogle，比如 `Real.sin, "two_pi"`、`Real.sqrt ?a * Real.sqrt ?a`、`|- tsum _ < tsum _`，返回的每一条都真的匹配，但不按相关度排。它照字面匹配，而 Mathlib 的引理多半写得很一般，所以具体的类型最好写成 `_`，没有命中也不说明 Mathlib 里没有。它只认 Lean 写法，用一句话描述的陈述请用 `find_formal`。公共的 Loogle 由 Lean FRO 提供，[条款](https://lean-lang.org/terms/)写明内容只许个人、非商业使用；Loogle 自己的代码是 Apache-2.0，也可以自己跑一份，把地址写进环境变量 `MATHCITE_LOOGLE_URL`（如 `http://localhost:8088`），mathcite 就只问这一份，也不再限速。

`search_ai_results` 搜 AI 做出的新结果，和已有定理分开列。每张卡片写明生产方、固定的 commit，以及支撑程度：`formal`（生产方公开了 Lean 证明）、`paper`（只有论文）或 `claim`。这是生产方自己的说法：mathcite 不自己编译 Lean，只记录上游的验证。详见 [docs/design.md](docs/design.md#ai-产出的结果)。

## 卡片格式

字段说明见 [docs/design.md](docs/design.md#定理卡片格式)，机器可读的版本是 [schema/theorem-card-v0.1.json](schema/theorem-card-v0.1.json)，由 [src/mathcite/schema.py](src/mathcite/schema.py) 导出。

## 上游与致谢

| 上游 | 覆盖 | 链接 |
| --- | --- | --- |
| TheoremSearch（华盛顿大学） | arXiv 论文里的定理，以及 ProofWiki、Stacks Project | https://theoremsearch.com |
| LeanSearch（北京大学） | Mathlib | https://leansearch.net |
| TheoremGraph（TheoremSearch 团队） | Mathlib 的声明，`find_formal` 的第二个索引 | https://www.theoremsearch.com/docs |
| Loogle（Joachim Breitner，Lean FRO 提供服务） | Mathlib 和 Lean 自带的库，按类型和名字精确搜，`search_lean` 用 | https://loogle.lean-lang.org |
| Stack Exchange API | MathOverflow、Mathematics Stack Exchange（内容按 CC BY-SA） | https://api.stackexchange.com |
| openai/math | OpenAI 公开的数学手稿和 Lean 形式化（Apache-2.0），读固定 commit | https://github.com/openai/math |
| anthropics/formal-math | Anthropic 公开的 Lean 项目（Apache-2.0），读固定 commit | https://github.com/anthropics/formal-math |
| google/gemini-math | Google 公开的 Gemini 数学论文和 Lean 包（Apache-2.0），读固定 commit | https://github.com/google/gemini-math |
| Hexagon | AI 辅助数学论文的预印本平台（每篇自带 CC 许可） | https://hexagonmath.org |
| zbMATH Open（FIZ Karlsruhe） | arXiv 论文的正式版：期刊、DOI、MSC 分类（CC BY-SA 4.0），`verify_source` 用 | https://zbmath.org |

这些服务都由各自团队维护。在线服务只在查询时实时调用；三个 GitHub 仓库是按固定 commit 读成本地目录（`src/mathcite/ai_results/catalog.json`），并按各家的许可在卡片里给出署名。

## 开发

需要 Python 3.11+。

```bash
git clone https://github.com/libinyam/mathcite.git
cd mathcite
python -m venv .venv
.venv/Scripts/activate          # macOS / Linux: source .venv/bin/activate
python -m pip install -e ".[dev]"

python -m mathcite search "a contraction on a complete metric space has a unique fixed point"
python -m mathcite search "Banach fixed point counterexample" --upstream mathoverflow
python -m mathcite search "zeta zeros" --upstream ai_results --formal-only
python -m mathcite upstreams -v
```

让 Claude Code 用本地代码（Python 用虚拟环境里的绝对路径）：

```bash
claude mcp add mathcite -- /path/to/mathcite/.venv/Scripts/python -m mathcite.mcp_server
```

## 测试

```bash
.venv/Scripts/python -m pytest                       # 回放录好的 fixture，不联网
MATHCITE_LIVE=1 .venv/Scripts/python -m pytest -m live   # 实际调用上游，检查返回格式有没有变
```

## 许可

代码：Apache-2.0，见 [LICENSE](LICENSE)。卡片内容沿用各自来源的许可，见每张卡片的 `license` 字段。仓库里带的第三方内容（AI 结果的目录、测试用的真实回应）的来源和许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 怎么贡献

- 最简单：给基准集贡献条目，见 [bench/README.md](bench/README.md)。
- 新上游：照 [AGENT.md](AGENT.md) 写一个适配器（也可以把 AGENT.md 交给你的编程 agent）。
