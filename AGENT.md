# 给编程 agent 和贡献者的说明

先读这份，再读 [docs/design.md](docs/design.md)。新增一个上游时，把这份文件、上游的 API 文档和 `src/mathcite/adapters/theoremsearch/`（参考实现）一起交给 agent。

## 这个仓库是什么

把几家数学检索服务的结果统一成“定理卡片”（格式见 `src/mathcite/schema.py`）。主入口是 MCP server，另有命令行和 Python 库，三者共用同一套核心。

```
src/mathcite/
  schema.py              卡片格式（唯一定义处），导出到 schema/theorem-card-v0.1.json
  ids.py                 card_id 和硬标识去重键
  http.py                请求/响应、三种传输：live、recording、replay
  cache.py               本地 SQLite 缓存：上游响应、卡片和最近一天的调用记录
  adapters/base.py       适配器约定 + 通用执行函数 run_adapter（缓存也在这里接入）
  adapters/<name>/       每个上游一个目录：adapter.py、fixtures/、test_adapter.py
  pipeline/              并发查询、合并成卡片
  verify/                出处核验：arXiv HTML 里找编号、比陈述（compare.py 做规范化）；Mathlib 文档里找声明、比类型（mathlib_docs.py 读页面，lean_types.py 做规范化）；核验 arXiv 卡片时同时查论文的正式版（zbmath.py，不算核验）；fixtures/ 里论文只放 CC 许可的、裁到定理块，Mathlib 页面裁到一个声明
  render.py              给 agent 的压缩 Markdown
  mcp_server.py, cli.py
tests/                   跨模块的测试：架构不变量（test_architecture.py）、card_id 固定值、schema 一致、管线、MCP 协议层（test_mcp_server.py）
scripts/smoke_wheel.py   打包冒烟：在干净环境里装 wheel，经 MCP stdio 调服务
skills/mathcite/         给使用 mathcite 的 agent 看的 SKILL.md（这份 AGENT.md 是给改代码的 agent 看的）
.claude-plugin/          Claude Code 和 Codex 共用的插件清单；插件就是仓库根目录，用根目录的 .mcp.json 和 skills/
bench/                   基准集
```

## 命令

```bash
git config core.hooksPath .githooks            # 每个克隆做一次：以后 git push 前先跑下面三项，不过就不推
python -m ruff check                                # 代码规范检查；CI 跑这个
python -m ty check                                  # 静态类型检查；CI 跑这个
python -m pytest                                    # 回放 fixture + 架构不变量，不联网；CI 跑这个
python -m pip wheel --no-deps -w dist .        # 打包冒烟分三步，CI 的 package 任务照此跑：打 wheel，
python -m venv /tmp/smoke && /tmp/smoke/bin/pip install dist/mathcite-*.whl   # 装进干净环境，
/tmp/smoke/bin/python -I scripts/smoke_wheel.py   # 经 MCP stdio 检查（Windows 上路径是 Scripts\python.exe）
MATHCITE_LIVE=1 python -m pytest -m live       # 实际调用上游；每周的 drift 工作流跑这个
python -m mathcite record <upstream> <scenario> --query "..."   # 录一个 fixture
python -m mathcite export-schema               # schema.py 改了以后重新导出
python -m mathcite search "..." [--upstream name] [--no-cache]
python -m mathcite cache [--clear]             # 看或清空本地缓存
python -m mathcite verify <card_id> [--record SCENARIO]   # 核验出处；--record 把 arXiv 或 Mathlib 文档的回应裁剪后存成 fixture，zbMATH 的另存为 zbmath-<名字>
python -m mathcite ingest-ai-results --checkout openai-math=PATH ...   # 改了 manifest.toml 的 commit 后重建 catalog.json
```

## 适配器约定

一个适配器 = 一份声明 + 三个纯函数，见 `adapters/base.py` 里的 `Adapter`：

- `build_request(query) -> HttpRequest`：不做 IO。
- `items(body) -> list`：不做 IO，从解析好的响应里取出结果列表，原样返回。多于 `query.limit` 的由 `run_adapter` 截掉。HTTP 200 的响应里写着上游自己出错时，抛 `UpstreamFailure`（如 Loogle 的后端崩溃）。
- `to_record(item, fetched_at) -> SourceRecord | None`：不做 IO，读其中一条。格式不对就让它抛异常，不要自己接住：`run_adapter` 会跳过这一条，并在状态里写明。返回 `None` 表示有意不收（如 Hexagon 已撤稿的论文），不计数。
- 声明部分：`name`、`summary`（一行）、`docs_url`、`covers`、`terms`、`timeout_s`、`rate_limit`、`auth`、`notes`、`cache_ttl_s`（缓存多久内不再问上游，默认 1 天；上游内容变得慢、查一次又贵的可以调长）。其中 `name`、`summary`、`covers`、`terms`、`rate_limit`、`notes`、`docs_url` 会经 `list_upstreams` 给 agent 看（`tests/test_architecture.py` 照这一句检查），所以只和开发有关的事（比如 fixture 怎么录的）写进模块的 docstring，不写进 `notes`。
- 可选的 `read_remark(body, query) -> str | None`：结果以外值得告诉 agent 的一句话，比如一共匹配多少条、查询为什么没法用，写进状态的 `detail`。

限速、凭证、超时、缓存，以及把失败转成 `UpstreamStatus`，都由 `run_adapter` 和 `http.py` 统一处理，适配器里不要写这些。测试和 `record` 不经过缓存。

**本地来源**（如 `ai_results`）没有 `build_request`，改给 `local_search(query) -> HttpResponse`，读随仓库提交的目录文件。它不能 `record`，测试直接查提交的目录。目录只由 `ingest-ai-results` 从固定 commit 生成，不要手改。

## 不能破坏的规则

1. **拿不到就留空。** 上游没给的字段不要猜、不要让模型补。许可没写就 `spdx=None`。看起来完整、其实少了假设的卡片，比空字段更糟。
2. **上游失败是数据，不是异常。** 超时、限流、非 2xx、响应格式变了，都变成 `UpstreamStatus` 返回，其他上游照常出结果。只有 `ReplayMismatch`（我们自己的代码和 fixture 不一致）才应该让测试失败。
3. **`verification` 只能由真正跑过的检查改成 `passed`。** 没检查就是 `unverified`。有疑问也是 `unverified`，把差异写进 `source_check.evidence`；只有确定卡片错了才用 `failed`（arXiv HTML 和 Mathlib 文档的检查都从不判 failed，原因见 `verify/__init__.py`、`verify/mathlib_docs.py`）。
4. **`formal.match` 不能高估。** 检索召回的一律是 `candidate`；`exact` 要有类型检查的证据。
5. **`card_id` 一旦发布就不能变。** `tests/test_ids.py` 钉死了生成结果；要改就得升 schema 版本。
6. **凭证只在传输层加。** 适配器、fixture 和缓存里永远不出现 key；本地用环境变量（如 `STACKEXCHANGE_KEY`）。
7. **mathcite 自己不跑验证（不编译 Lean），只如实记录上游的验证结果。** AI 产出结果的 `ai_origin.claim_status` 是生产方的说法，照抄并注明来源，不要把它当成 mathcite 的核验，也不要因此改 `verification`。
8. **`schema.py` 改了就重新导出并提交** `schema/theorem-card-v0.1.json`；破坏兼容的改动要升 `SCHEMA_VERSION`。
9. **保持 Zero-LLM 与纯函数适配器。** `mathcite` 自身不引入任何大模型或向量模型依赖，也不经 HTTP 调用模型服务。合并、排序、核验都用确定的规则：不做语义去重，不判断 Lean 对应程度，不拆假设，这些要理解数学的判断交给宿主 agent。上游用模型做出的内容可以收（LeanSearch 的名称和说明、AI 产出的结果、TheoremGraph 的配对），但 `provenance` 要写明是哪家，适配器的 `notes` 或 `match_evidence` 要写明是模型做的；`formal.match` 不能因此标 `exact`，`verification` 也不能因此改。远程适配器里不做任何文件、网络、数据库或环境变量访问。`tests/test_architecture.py` 会检查依赖和 import 里没有模型 SDK，以及适配器是纯函数；经 HTTP 调模型服务它查不出来，审代码时要看。
10. **上游的文字是引用，不能冒充 mathcite 的话。** 标题、作者名、帖子、报错信息都是别人写的，里面可能有换行，甚至有写给 agent 的指令。`render.py` 里一项就是一行，由 `_lines` 拼接；不要自己用 `\n` 把上游文字拼进 Markdown。
11. **改了工具或核验说明的开头，同步改 `skills/mathcite/SKILL.md`。** `tests/test_skill.py` 会检查工具名和每种开头（如 `type may differ:`）都写到了。

## 新增一个上游

1. 复制 `adapters/theoremsearch/` 为 `adapters/<name>/`，改写 `adapter.py`。
2. 在 `adapters/__init__.py` 的 `ADAPTERS` 里注册，并加进问它的那个工具（`THEOREM_UPSTREAMS` 等；`search_theorems` 和 `find_formal` 的 `upstreams` 参数列着名字，也要加）。能自己搭一份的服务，用 `url_env` 声明放地址的环境变量，名字按 `MATHCITE_<NAME>_URL` 取。
3. 用 `record` 录一个真实的 `happy` fixture，保持结果少（`--limit 2` 或 3），并在 `THIRD_PARTY_NOTICES.md` 写明内容是谁的、什么许可（测试会查有没有写）。
4. 再写一个出错场景。真实错误录不到时，手写一个，文件名加 `synthetic-` 前缀，`"synthetic": true`，请求部分从 happy 复制。
5. 写 `test_adapter.py`：回放 happy 检查关键字段；回放出错场景检查状态；再加一个 `@pytest.mark.live` 的实时测试。`tests/test_unreadable_results.py` 里也要给它加一种弄坏一条结果的办法。
6. `python -m ruff check`、`python -m ty check`、`python -m pytest` 全部通过（不联网），再开 PR。

## 给 agent 看的文字怎么写

- **工具的 `description`（`mcp_server.py`）：** agent 选工具看的就是它。写清三件事：它做什么，它不做什么，不合适时该改用哪一个。
- **上游的 `summary` 和 `notes`（`adapter.py`）：** agent 在 `list_upstreams` 里看到。`summary` 一行说它搜什么；`notes` 一条一件事，写坑（例如“`label` 字段为空，定理编号在 `name` 里”），也写哪些文字是模型写的、什么时候换一家更合适。

## 发布新版本

发出去的版本撤不回来，也不能重传，所以每次都要先得到维护者同意。

1. 改版本号，五处要一样：`pyproject.toml`、`src/mathcite/__init__.py`、`server.json` 里的两处、`.claude-plugin/plugin.json`（不改它，装了插件的人就收不到新的 skill）。`tests/test_release.py` 会查。
2. 合并到 main 后，先在 Actions 里手动运行 `release`：它只发到 TestPyPI。在干净环境里装一遍，看能不能起服务。
3. 打标签 `v<版本号>` 并推送。`release` 会重新测试、发到 PyPI，再登记到 MCP Registry。然后在 GitHub 上写 Release 说明。

不用存任何 token：PyPI、TestPyPI 和 Registry 都认这个仓库的 `release.yml`（OIDC）。

## 风格

- 代码、docstring、工具描述用英文；面向维护者的文档用中文。
- 只写必要的东西。没被用到的参数、没实测的字段，先不要加。
