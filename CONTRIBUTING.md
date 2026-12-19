# 参与开发

三种帮忙的方式，从易到难：

- **反馈：** 搜不到、搜错了、核对结果不对，[开一个 issue](https://github.com/libinyam/mathcite/issues/new/choose)。
- **给基准集加条目：** 见 [bench/README.md](bench/README.md)。
- **接入新的上游：** 照 [AGENT.md](AGENT.md) 写一个适配器，也可以把它交给你的编程 agent。

## 本地开发

需要 Python 3.11+。

```bash
git clone https://github.com/libinyam/mathcite.git
cd mathcite
python -m venv .venv
.venv/Scripts/activate          # macOS / Linux: source .venv/bin/activate
python -m pip install -e ".[dev]"
git config core.hooksPath .githooks   # 以后 git push 前自动跑下面三项
```

```bash
python -m ruff check
python -m ty check
python -m pytest                          # 回放录好的 fixture，不联网
MATHCITE_LIVE=1 python -m pytest -m live  # 真的去问上游，看返回格式有没有变
```

让 Claude Code 用本地代码，Python 写虚拟环境里的绝对路径：

```bash
claude mcp add mathcite -- /path/to/mathcite/.venv/Scripts/python -m mathcite.mcp_server
```

在本仓库里打开 Claude Code 时，根目录的 `.mcp.json` 会提示启用 GitHub 上的那一版。

## 提交之前

- 改动的规则和目录说明在 [AGENT.md](AGENT.md)，人和编程 agent 都适用；为什么这样设计见 [docs/design.md](docs/design.md)。
- 最要紧的两条：mathcite 自己不调用大模型；拿不到的信息留空，不猜。
- 录了新的真实样本，要在 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 写明来源和许可。
