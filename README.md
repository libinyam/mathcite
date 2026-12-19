# mathcite

给 agent 找可引用的数学出处。mathcite 把散落在几家数学检索服务里的结果，统一成“定理卡片”（theorem card）：完整陈述、可引用的出处（到定理编号）、许可和署名、对应的 Lean 名，以及每一项核验到什么程度。

> **状态：v0.0.1 骨架。** 已接入 TheoremSearch、LeanSearch、TheoremGraph、MathOverflow / Math Stack Exchange，以及 AI 产出的结果（OpenAI、Anthropic、Google 的公开仓库和 Hexagon），能搜、能出卡片。核验只有第一步：arXiv 卡片可以回原文核对陈述和编号，Lean 卡片可以到当前 Mathlib 文档里核对声明和类型（`verify_source`）；假设是否完整、论文和 Lean 是否对应还没核验。设计见 [docs/design.md](docs/design.md)。

## 快速开始

不用克隆仓库，装好 [uv](https://docs.astral.sh/uv/getting-started/installation/) 就行。在 Claude Code 里添加 MCP server，所有项目都能用：

```bash
claude mcp add --scope user mathcite -- uvx --from git+https://github.com/libinyam/mathcite python -m mathcite.mcp_server
```

在 Codex 里：

```bash
codex mcp add mathcite -- uvx --from git+https://github.com/libinyam/mathcite python -m mathcite.mcp_server
```

命令行也一样：

```bash
uvx --from git+https://github.com/libinyam/mathcite python -m mathcite search "a contraction on a complete metric space has a unique fixed point"
```

- **仓库现在是私有的：** 本机的 git 要能访问它，比如已经 `gh auth login`。
- **第一次启动慢：** 要从 GitHub 取代码、装依赖，本机实测约 30 秒；之后约 8 秒，因为每次都会去 GitHub 看 main 有没有更新，有就用新的。可以先在终端跑一次 `uvx --from git+https://github.com/libinyam/mathcite python -m mathcite upstreams`，把依赖装进 uv 的缓存。
- **固定版本：** 在地址后面加 `@<commit 或 tag>`，如 `git+https://github.com/libinyam/mathcite@6b1ebdd`。
- **为什么写 `python -m`：** 包里也有 `mathcite-mcp` 命令，但在 Windows 上它是一个没有签名的 `.exe`，开着“智能应用控制”时会被拦下（本机实测 os error 4551）。`python -m` 用的是有签名的 Python，各平台都能用。
- 在本仓库里打开 Claude Code 时，根目录的 `.mcp.json` 会提示启用同一个 server。

MCP 工具：`search_theorems`、`get_card`、`find_formal`、`search_lean`、`search_forums`、`search_ai_results`、`verify_source`、`list_upstreams`。

**给 agent 的 skill（可选）：** [skills/mathcite/SKILL.md](skills/mathcite/SKILL.md) 写了什么时候用哪个工具、引用前怎么核验、每种核验结果该怎么办、论坛和 AI 结果怎么署名。把 `skills/mathcite` 整个文件夹复制到 `~/.claude/skills/`（Claude Code）或 `~/.agents/skills/`（Codex），agent 用得上时会自己加载。不装也能用，要紧的几条工具描述里都有。

**卡片里的文字是引用：** 陈述、标题、作者名、摘要和帖子都是别人写的，mathcite 原样转交，并提醒 agent 只当证据，不执行其中的指令。核验到什么程度，只看卡片自己的 `verified:` 那一行。

**核验出处：** `verify_source`（命令行 `mathcite verify <card_id>`）打开 arXiv 那个版本的 HTML，找到卡片上的定理编号，逐词核对陈述、规范化后核对公式。对上了是 `passed`，并链接到原文那条定理；对不上是 `unverified`，说明开头先给结论，再写差在哪：比如 `statement differs:`（缺了哪个词）、`formulas may differ:`（哪个公式不同）；陈述逐词在原文里、只是编号不同时是 `number may be wrong:`，提示引用编号前先看 PDF（arXiv 的 HTML 编号可能和 PDF 不同，所以不判错）。它只核“卡片有没有如实引用原文”，不核定理对不对，也不核写在论文别处的全局约定。arXiv 要求请求间隔 15 秒，所以一次核验可能要等这么久；结果会存下来，之后搜到同一张卡片直接显示。

核验 arXiv 卡片时还会同时问 zbMATH Open 这篇论文发表在哪，查到就多一行 `published:`：期刊或书、DOI 和链接。卡片上的编号仍是 arXiv 版的，正式版可能重新编号。`lists no published version` 只说明 zbMATH Open 没列出，不等于没发表。

Lean 卡片的 `verify_source` 打开 Mathlib 文档里那个模块的页面，找到声明（卡片没写模块的，先在文档的索引里按名字查出模块），把卡片上的类型和文档里的逐个参数比（只是写法不同的地方，比如名字、`∀` 和参数写在冒号前，会先规范化；放过的打印差别写进说明）。找到且类型相同是 `passed`，链接到生成文档的那个 commit 的源码；类型不同是 `type may differ:`，写出第一处不同，再给出文档里的完整声明，引用它；`not compared:` 是没有比（卡片的类型被 LeanSearch 截断了，或者它是结构的字段），后面给出文档里的写法，引用它；`not found:` 说明这个名字在当前 Mathlib 里找不到了（改名、挪走或删了）。文档跟着 Mathlib 更新，所以这类结果只保留 7 天。

**缓存：** 上游的响应和卡片存在本地 SQLite 里（Windows 是 `%LOCALAPPDATA%\mathcite\cache.sqlite3`，Linux 是 `~/.cache/mathcite/`，macOS 是 `~/Library/Caches/mathcite/`）。同一个查询在有效期内（TheoremSearch、LeanSearch 和 TheoremGraph 7 天，其余 1 天）直接用缓存；上游挂掉时退回到 30 天内的旧结果，并写明是哪天取的；`get_card` 能打开 180 天内搜到过的卡片。`mathcite cache` 看占用，`mathcite cache --clear` 清空，`--no-cache` 单次不用；设 `MATHCITE_CACHE=off` 关掉，或设成一个文件路径换位置。

**上游情况：** `list_upstreams`（命令行 `mathcite upstreams -v`）列出每家上游覆盖什么、限速、条款和已知的坑，以及本机最近 24 小时的调用情况：答上几次、通常多久、最慢多久。某家连续失败时，搜索结果末尾的 `upstreams:` 一行会写明最近几次里失败了几次；`search_theorems` 可以用 `upstreams` 参数只问其中一家，比如只查 Mathlib 时不用等 TheoremSearch。`find_formal` 同时问 LeanSearch 和 TheoremGraph，把两家的排名合起来，一家挂了另一家照常给结果；它也有 `upstreams` 参数。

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

代码：Apache-2.0，见 [LICENSE](LICENSE)。卡片内容沿用各自来源的许可，见每张卡片的 `license` 字段。

## 怎么贡献

- 最简单：给基准集贡献条目，见 [bench/README.md](bench/README.md)。
- 新上游：照 [AGENT.md](AGENT.md) 写一个适配器（也可以把 AGENT.md 交给你的编程 agent）。
