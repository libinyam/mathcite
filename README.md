# mathcite

一个 MCP 同时搜 arXiv 论文、Mathlib 和数学论坛，给 AI agent 找可引用的数学出处，并对照原文核对。

*One MCP server that searches arXiv papers, Mathlib and math forums at once, and gives AI agents citable sources checked against the original. Docs are in Chinese.*

![agent 用 mathcite 找到 Green–Tao 定理的原论文，核对编号和原文，给出引用](docs/demo.gif)

<p align="center"><i>真实会话，缩短了等待时间，工具的返回有删减。</i></p>

- **搜得广：** arXiv 论文里的约 920 万条定理、Mathlib、MathOverflow 和 Math StackExchange，以及 AI 公开的新结果。在最早核对的 30 条分析和线性代数定理上，`search_theorems` 默认每家给 3 条，30 条都至少有一家找到了正确的定理，单靠 TheoremSearch 是 26 条（AI 判定，[细节](docs/design.md#卡片质量评测)）。
- **引得准：** 出处精确到定理编号或 Lean 声明名，查得到时附上期刊和 DOI。
- **对原文：** 打开 arXiv 原文或当前的 Mathlib 文档，核对陈述、编号和类型。
- **不猜：** 自己不用大模型改写或补全；查不到的留空，没核对过的写明没核对。

## 安装

不用注册，也不用 API key。先装好 [uv](https://docs.astral.sh/uv/getting-started/installation/) 和 git，在终端跑一次（第一次约 40 秒，跳过的话 agent 多半会连不上）：

```bash
uvx --from git+https://github.com/libinyam/mathcite python -m mathcite search "Banach fixed point theorem"
```

再加到你的 agent 里：

```bash
# Claude Code
claude mcp add --scope user mathcite -- uvx --from git+https://github.com/libinyam/mathcite python -m mathcite.mcp_server

# Codex
codex mcp add mathcite -- uvx --from git+https://github.com/libinyam/mathcite python -m mathcite.mcp_server
```

连不上，或者想装配套的 skill，见[使用说明](docs/usage.md#安装)。

## 试一试

重新打开 agent，直接问：

> 我要在论文里引用：素数集包含任意长的等差数列。帮我找到原论文并核对。

> Mathlib 里有没有“紧集上的连续函数一致连续”？给我名字和类型，确认现在还在。

> 把压缩映射的条件放宽成 d(Tx, Ty) < d(x, y)，不动点定理还成立吗？去论坛找反例。

## 使用前请知道

- **还是早期版本。** 它不判断假设写得全不全，也不判断论文里的定理和 Lean 里的是不是同一条。投稿前请自己看一眼原文。
- **查询会发给第三方检索服务。** mathcite 在你的电脑上运行，不收集数据，但没发表的想法请先想好要不要发出去。[发给谁](docs/usage.md#查询发到哪里)

搜不到、搜错了或者装不上，请[告诉我们](https://github.com/libinyam/mathcite/issues/new/choose)。

## 文档

- [使用说明](docs/usage.md)：每个工具做什么、核对结果怎么看、缓存、排错
- [设计](docs/design.md)：卡片格式、怎么核对、各项取舍和实测
- [参与开发](CONTRIBUTING.md)

## 致谢

mathcite 只做汇总和核对，数学内容来自 [TheoremSearch](https://theoremsearch.com)、[LeanSearch](https://leansearch.net)、[Loogle](https://loogle.lean-lang.org)、[Mathlib](https://leanprover-community.github.io/mathlib4_docs/)、[arXiv](https://arxiv.org)、[Stack Exchange](https://stackexchange.com)、[zbMATH Open](https://zbmath.org) 等[服务和项目](docs/usage.md#上游)。

## 许可

代码按 [Apache-2.0](LICENSE)。卡片内容沿用各自来源的许可，仓库里的第三方内容见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
