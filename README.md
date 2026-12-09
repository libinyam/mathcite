# theorem-cards

把散落在几家数学检索服务里的结果，统一成 agent 能直接引用的“定理卡片”：完整陈述、可引用的出处（到定理编号）、许可和署名、对应的 Lean 名，以及每一项核验到什么程度。

> **状态：v0.0.1 骨架。** 已接入 TheoremSearch、LeanSearch、MathOverflow / Math Stack Exchange，能搜、能出卡片，但**还没有任何核验**：每张卡片都标 `verified: nothing yet`。设计见 [docs/design.md](docs/design.md)。

## 快速开始

需要 Python 3.11+。

```bash
git clone https://github.com/libinyam/theorem-cards.git
cd theorem-cards
python -m venv .venv
.venv/Scripts/activate          # macOS / Linux: source .venv/bin/activate
python -m pip install -e ".[dev]"

python -m theorem_cards search "a contraction on a complete metric space has a unique fixed point"
python -m theorem_cards search "Banach fixed point counterexample" --upstream mathoverflow
python -m theorem_cards upstreams -v
```

装好后也有 `theorem-cards` 和 `theorem-cards-mcp` 两个命令，效果一样。

在 Claude Code 里添加 MCP server（Python 用虚拟环境里的绝对路径）：

```bash
claude mcp add theorem-cards -- /path/to/theorem-cards/.venv/Scripts/python -m theorem_cards.mcp_server
```

MCP 工具：`search_theorems`、`get_card`、`find_formal`、`search_forums`。

## 卡片格式

字段说明见 [docs/design.md](docs/design.md#定理卡片格式)，机器可读的版本是 [schema/theorem-card-v0.1.json](schema/theorem-card-v0.1.json)，由 [src/theorem_cards/schema.py](src/theorem_cards/schema.py) 导出。

## 上游与致谢

| 上游 | 覆盖 | 链接 |
| --- | --- | --- |
| TheoremSearch（华盛顿大学） | arXiv 论文里的定理，以及 ProofWiki、Stacks Project | https://theoremsearch.com |
| LeanSearch（北京大学） | Mathlib | https://leansearch.net |
| Stack Exchange API | MathOverflow、Mathematics Stack Exchange（内容按 CC BY-SA） | https://api.stackexchange.com |

这些服务都由各自团队维护，本项目只在查询时实时调用，并按各家的许可在卡片里给出署名。

## 测试

```bash
.venv/Scripts/python -m pytest                       # 回放录好的 fixture，不联网
THEOREM_CARDS_LIVE=1 .venv/Scripts/python -m pytest -m live   # 实际调用上游，检查返回格式有没有变
```

## 许可

代码：Apache-2.0，见 [LICENSE](LICENSE)。卡片内容沿用各自来源的许可，见每张卡片的 `license` 字段。

## 怎么贡献

- 最简单：给基准集贡献条目，见 [bench/README.md](bench/README.md)。
- 新上游：照 [AGENT.md](AGENT.md) 写一个适配器（也可以把 AGENT.md 交给你的编程 agent）。
