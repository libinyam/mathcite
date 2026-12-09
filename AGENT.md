# 给编程 agent 和贡献者的说明

先读这份，再读 [docs/design.md](docs/design.md)。新增一个上游时，把这份文件、上游的 API 文档和 `src/mathcite/adapters/theoremsearch/`（参考实现）一起交给 agent。

## 这个仓库是什么

把几家数学检索服务的结果统一成“定理卡片”（格式见 `src/mathcite/schema.py`）。主入口是 MCP server，另有命令行和 Python 库，三者共用同一套核心。

```
src/mathcite/
  schema.py              卡片格式（唯一定义处），导出到 schema/theorem-card-v0.1.json
  ids.py                 card_id 和硬标识去重键
  http.py                请求/响应、三种传输：live、recording、replay
  adapters/base.py       适配器约定 + 通用执行函数 run_adapter
  adapters/<name>/       每个上游一个目录：adapter.py、fixtures/、test_adapter.py
  pipeline/              并发查询、合并成卡片
  render.py              给 agent 的压缩 Markdown
  mcp_server.py, cli.py
tests/                   跨模块的测试：card_id 固定值、schema 一致、管线
bench/                   基准集
```

## 命令

```bash
python -m pytest                                    # 回放 fixture，不联网；CI 跑这个
MATHCITE_LIVE=1 python -m pytest -m live       # 实际调用上游；每周的 drift 工作流跑这个
python -m mathcite record <upstream> <scenario> --query "..."   # 录一个 fixture
python -m mathcite export-schema               # schema.py 改了以后重新导出
python -m mathcite search "..." [--upstream name]
python -m mathcite ingest-ai-results --checkout openai-math=PATH ...   # 改了 manifest.toml 的 commit 后重建 catalog.json
python -m mathcite check-ai-formal <source id> --checkout NAME=PATH    # 本机跑 lake build，结果写进 checks.json
```

## 适配器约定

一个适配器 = 一份声明 + 两个纯函数，见 `adapters/base.py` 里的 `Adapter`：

- `build_request(query) -> HttpRequest`：不做 IO。
- `to_records(body, fetched_at) -> list[SourceRecord]`：不做 IO，只读解析好的响应。
- 声明部分：`summary`（一行）、`description`、`docs_url`、`covers`、`terms`、`timeout_s`、`rate_limit`、`auth`、`notes`。

限速、凭证、超时，以及把失败转成 `UpstreamStatus`，都由 `run_adapter` 和 `http.py` 统一处理，适配器里不要写这些。

**本地来源**（如 `ai_results`）没有 `build_request`，改给 `local_search(query) -> HttpResponse`，读随仓库提交的目录文件。它不能 `record`，测试直接查提交的目录。目录只由 `ingest-ai-results` 从固定 commit 生成，不要手改。

## 不能破坏的规则

1. **拿不到就留空。** 上游没给的字段不要猜、不要让模型补。许可没写就 `spdx=None`。看起来完整、其实少了假设的卡片，比空字段更糟。
2. **上游失败是数据，不是异常。** 超时、限流、非 2xx、响应格式变了，都变成 `UpstreamStatus` 返回，其他上游照常出结果。只有 `ReplayMismatch`（我们自己的代码和 fixture 不一致）才应该让测试失败。
3. **`verification` 只能由真正跑过的检查改成 `passed`。** 没检查就是 `unverified`。
4. **`formal.match` 不能高估。** 检索召回的一律是 `candidate`；`exact` 要有类型检查的证据。
5. **`card_id` 一旦发布就不能变。** `tests/test_ids.py` 钉死了生成结果；要改就得升 schema 版本。
6. **凭证只在传输层加。** 适配器和 fixture 里永远不出现 key；本地用环境变量（如 `STACKEXCHANGE_KEY`）。
7. **AI 产出的结果：`ai_origin.claim_status` 是生产方的说法，`ai_origin.mathcite_build` 只能由 `check-ai-formal` 真跑过 `lake build` 才改成 `passed`。** 两者不要混，也不要因为 build 通过就动 `verification.formal`。
8. **`schema.py` 改了就重新导出并提交** `schema/theorem-card-v0.1.json`；破坏兼容的改动要升 `SCHEMA_VERSION`。

## 新增一个上游

1. 复制 `adapters/theoremsearch/` 为 `adapters/<name>/`，改写 `adapter.py`。
2. 在 `adapters/__init__.py` 的 `ADAPTERS` 里注册。
3. 用 `record` 录一个真实的 `happy` fixture，保持结果少（`--limit 2` 或 3）。
4. 再写一个出错场景。真实错误录不到时，手写一个，文件名加 `synthetic-` 前缀，`"synthetic": true`，请求部分从 happy 复制。
5. 写 `test_adapter.py`：回放 happy 检查关键字段；回放出错场景检查状态；再加一个 `@pytest.mark.live` 的实时测试。
6. `python -m pytest` 全部通过（不联网），再开 PR。

## `description` 怎么写

agent 选工具、选上游，看的就是这段文字。写清三件事：它做什么，它不做什么，不合适时该改用哪一个。有坑就写进 `notes`，一条一件事（例如“`label` 字段为空，定理编号在 `name` 里”）。

## 风格

- 代码、docstring、工具描述用英文；面向维护者的文档用中文。
- 只写必要的东西。没被用到的参数、没实测的字段，先不要加。
