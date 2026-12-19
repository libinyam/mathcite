"""Benchmark: how often each upstream puts the right theorem among its first k results.

It answers #18: would 3 results per upstream instead of 5 lose right answers? Each
benchmark query (bench/*.jsonl) goes to TheoremSearch, LeanSearch and TheoremGraph once per limit
(3, 5 and 10 by default), live. Every limit is asked separately, so a rate at k is
what an agent with `limit=k` would see, whether or not an upstream's first 3 are its
first 3 of 5. search_theorems asks the first two; find_formal asks the last two and combines
their rankings, which has no row of its own here.

Whether a result is right is judged per result, in a sheet (judgments.csv):

- LeanSearch and TheoremGraph: by name, against the entry's `expected.lean`. 'y' or 'n' is filled in
  with by=auto. A name equal to an expected one up to a namespace (Mathlib renamed
  `Basis` to `Module.Basis`) gets '?', for a person to decide.
- TheoremSearch: left blank. A person compares the paper's statement with the
  entry's `expected.statement` and writes y or n.

A person who fills in or changes a verdict writes their name in `by`. On a new run,
verdicts by=auto are worked out again (the expected names may have changed); every
other verdict is kept.

Nobody has to judge every row: what ranks below a right answer changes no number. But
an upstream can order its results differently at each limit, so "below" has to hold at
every limit. The report works that out and lists the rows still to judge.

A run folder holds: entries.jsonl (the entries as run), results.jsonl (what each
upstream returned at each limit), cache.sqlite3 (the answers, so a rerun within a
week asks nothing again), judgments.csv, and report.md.
"""

from __future__ import annotations

import asyncio
import csv
import itertools
import json
import sys
from collections.abc import Callable, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .adapters import FORMAL_UPSTREAMS, LEANSEARCH, THEOREMGRAPH, THEOREMSEARCH, Adapter, Query, run_adapter
from .cache import Cache
from .http import HttpRequest, LiveTransport, Transport
from .schema import SourceRecord, SourceType, UpstreamState
from .verify.mathlib_docs import ENDPOINT as MATHLIB_DOCS
from .verify.mathlib_docs import find_declaration, page_url

UPSTREAMS = (THEOREMSEARCH, LEANSEARCH, THEOREMGRAPH)  # what search_theorems and find_formal ask
LEAN = frozenset(a.name for a in FORMAL_UPSTREAMS)  # judged by name
LIMITS = (3, 5, 10)
DOMAINS = ("analysis", "linear_algebra")
SHEET = "judgments.csv"
COLUMNS = [
    "entry", "upstream", "result", "best_rank", "hit", "by", "note",
    "query", "expected", "trap", "found", "in_words",
]
AUTO = "auto"


# --- entries -------------------------------------------------------------------


def load_entries(bench_dir: Path, drafts: bool) -> tuple[list[dict[str, Any]], int]:
    """The entries to run, and how many were left out because nobody has checked them.

    Drafts are for trying the pipeline: their results say nothing yet.
    """
    folder = bench_dir / "drafts" if drafts else bench_dir
    entries = []
    for domain in DOMAINS:
        path = folder / f"{domain}.jsonl"
        if path.exists():
            text = path.read_text(encoding="utf-8")
            entries += [json.loads(line) for line in text.splitlines() if line.strip()]
    if drafts:
        return entries, 0
    checked = [e for e in entries if e.get("checked_by")]
    return checked, len(entries) - len(checked)


def all_entries(bench_dir: Path) -> list[dict[str, Any]]:
    """Every entry, checked or not: the files in bench_dir and in its drafts folder."""
    checked, _ = load_entries(bench_dir, drafts=False)
    drafts, _ = load_entries(bench_dir, drafts=True)
    return checked + drafts


# --- sources -------------------------------------------------------------------
#
# An entry's `expected.source` is the Mathlib docs page of its first Lean name, so
# anyone can open it and a program can check it. Textbook chapters were left out:
# written from memory they are easy to get wrong, and nothing could check them.


def mathlib_source(name: str, module: str) -> dict[str, str]:
    """The source of an entry whose first Lean name is `name`, declared in `module`."""
    return {"type": "lean", "id": f"mathlib4/{name}", "title": module, "url": f"{page_url(module)}#{name}"}


def source_problems(entry: dict[str, Any]) -> list[str]:
    """What is wrong with an entry's source without opening it: shape, name, address."""
    where = entry["id"]
    source = entry["expected"].get("source")
    if not source:
        return [f"{where}: no source"]
    names = entry["expected"].get("lean") or []
    name = source.get("id", "").removeprefix("mathlib4/")
    problems = []
    if source.get("type") != "lean" or not source.get("id", "").startswith("mathlib4/"):
        problems.append(f"{where}: the source is not a Mathlib declaration")
    if name not in names:
        problems.append(f"{where}: the source names {name}, which is not in expected.lean")
    module = source.get("title") or ""
    if source.get("url") != f"{page_url(module)}#{name}":
        problems.append(f"{where}: the source's url is not the docs page of {module} at #{name}")
    return problems


async def _source_pages(
    entries: Sequence[dict[str, Any]], transport: Transport, progress: Callable[[str], None] | None
) -> list[str]:
    by_page: dict[str, list[tuple[str, str]]] = {}
    for entry in entries:
        source = entry["expected"].get("source") or {}
        url = source.get("url") or ""
        if "#" in url:
            page, name = url.split("#", 1)
            by_page.setdefault(page, []).append((entry["id"], name))
    problems = []
    for page, wanted in by_page.items():
        try:
            response = await transport.send(MATHLIB_DOCS, HttpRequest("GET", page))
        except Exception as e:  # any failure to open a page is reported, not raised
            problems += [f"{where}: could not open {page} ({type(e).__name__}: {e})" for where, _ in wanted]
            continue
        if response.status != 200 or not isinstance(response.body, str):
            problems += [f"{where}: {page} answered HTTP {response.status}" for where, _ in wanted]
            continue
        for where, name in wanted:
            if find_declaration(response.body, name) is None:
                problems.append(f"{where}: {page} has no declaration {name}")
        if progress:
            progress(f"{page}: {len(wanted)} checked")
    return problems


def check_sources(
    entries: Sequence[dict[str, Any]], transport: Transport, progress: Callable[[str], None] | None = None
) -> list[str]:
    """Open each entry's source and check that its page has the declaration. Live."""
    problems = [p for entry in entries for p in source_problems(entry)]
    return problems + asyncio.run(_source_pages(entries, transport, progress))


# --- asking the upstreams --------------------------------------------------------


def _where(record: SourceRecord) -> str:
    s = record.source
    if s.type == SourceType.lean:
        return record.upstream_id or s.id
    parts = [f"arXiv:{s.id}{s.version or ''}" if s.type == SourceType.arxiv else f"{s.type}:{s.id}"]
    parts += [p for p in (s.label, s.title) if p]
    return " · ".join(parts)


def _result(record: SourceRecord) -> dict[str, Any]:
    return {
        "id": record.upstream_id or record.source.id,
        "where": _where(record),
        "statement": record.statement_latex,
        "in_words": record.statement_text,  # the upstream's own paraphrase; agents see it on the card
    }


async def collect(
    entries: Sequence[dict[str, Any]],
    transport: Transport,
    cache: Cache | None,
    limits: Sequence[int] = LIMITS,
    upstreams: Sequence[Adapter] = UPSTREAMS,
    progress: Any = None,
) -> list[dict[str, Any]]:
    """One record per (entry, upstream, limit): the upstream's state and its results, in order."""
    runs = []
    for n, entry in enumerate(entries, 1):
        for limit in limits:
            query = Query(text=entry["query"], limit=limit)
            answers = await asyncio.gather(*(run_adapter(a, query, transport, cache) for a in upstreams))
            for adapter, answer in zip(upstreams, answers, strict=True):
                status = answer.status
                runs.append(
                    {
                        "entry": entry["id"],
                        "upstream": adapter.name,
                        "limit": limit,
                        "state": str(status.state),
                        "detail": status.detail,
                        "cached_at": status.cached_at.isoformat() if status.cached_at else None,
                        "results": [_result(r) for r in answer.records],
                    }
                )
        if progress is not None:
            print(f"[{n}/{len(entries)}] {entry['id']}", file=progress)
    return runs


# --- judging ---------------------------------------------------------------------


def lean_verdict(name: str, expected: Sequence[str]) -> tuple[str, str]:
    """('y' | 'n' | '?', note) for a Lean name against the names that count."""
    if name in expected:
        return "y", ""
    for want in expected:
        if want.endswith("." + name) or name.endswith("." + want):
            return "?", f"same as {want} up to a namespace: renamed since, or another declaration"
    return "n", ""


def _key(row: dict[str, str]) -> tuple[str, str, str]:
    return row["entry"], row["upstream"], row["result"]


def judgment_rows(
    entries: Sequence[dict[str, Any]], runs: Sequence[dict[str, Any]], kept: Sequence[dict[str, str]] = ()
) -> list[dict[str, str]]:
    """One row per distinct result of each entry and upstream, at the best rank it reached.

    Verdicts in `kept` (the sheet of an earlier run) stay, except those by=auto.
    """
    by_id = {e["id"]: e for e in entries}
    old = {_key(row): row for row in kept}
    rows: dict[tuple[str, str, str], dict[str, str]] = {}
    for run in runs:
        entry = by_id[run["entry"]]
        for rank, found in enumerate(run["results"], 1):
            key = (run["entry"], run["upstream"], found["id"])
            if key in rows:
                rows[key]["best_rank"] = str(min(int(rows[key]["best_rank"]), rank))
                continue
            lean = run["upstream"] in LEAN
            expected = entry["expected"]
            row = {
                "entry": key[0],
                "upstream": key[1],
                "result": key[2],
                "best_rank": str(rank),
                "hit": "",
                "by": "",
                "note": "",
                "query": entry["query"],
                "expected": " | ".join(expected["lean"]) if lean else expected["statement"],
                "trap": entry.get("trap") or "",
                "found": found["where"] if lean else f"{found['where']}\n{found['statement']}",
                "in_words": found.get("in_words") or "",
            }
            if lean:
                row["hit"], row["note"] = lean_verdict(found["id"], expected["lean"])
                row["by"] = AUTO
            previous = old.get(key)
            if previous is not None and previous.get("hit") and previous.get("by") != AUTO:
                row.update(hit=previous["hit"], by=previous["by"], note=previous.get("note", ""))
            rows[key] = row
    return sorted(rows.values(), key=lambda r: (r["entry"], r["upstream"], int(r["best_rank"])))


def read_sheet(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_sheet(path: Path, rows: Sequence[dict[str, str]]) -> None:
    # utf-8-sig so that Excel opens it as UTF-8
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


# --- the report ------------------------------------------------------------------


@dataclass
class Outcome:
    """One entry, one upstream, one limit."""

    state: str  # 'hit', 'miss', 'pending' (some result not judged yet) or 'failed'
    first_hit: int | None = None  # rank
    unsure: bool = False  # a result ranked before the first hit is not judged yet: it may be one

    @property
    def rank(self) -> str:
        return f"≤ {self.first_hit}" if self.unsure else str(self.first_hit)


def outcome(run: dict[str, Any], verdicts: dict[tuple[str, str, str], str]) -> Outcome:
    if run["state"] != str(UpstreamState.ok) and not run["results"]:
        return Outcome("failed")
    marks = [verdicts.get((run["entry"], run["upstream"], r["id"]), "") for r in run["results"]]
    if "y" in marks:
        first = marks.index("y")
        return Outcome("hit", first + 1, unsure=any(m != "n" for m in marks[:first]))
    if any(m not in ("y", "n") for m in marks):
        return Outcome("pending")
    return Outcome("miss")


def _before_first_hit(
    runs: Sequence[dict[str, Any]], verdicts: dict[tuple[str, str, str], str]
) -> dict[tuple[str, str, str], dict[int, list[int]]]:
    """The results that rank before their entry's first hit (or anywhere, when there is none)
    at some limit, with where: {rank: [limits]}. Only these can change a number in the report."""
    out: dict[tuple[str, str, str], dict[int, list[int]]] = {}
    for run in sorted(runs, key=lambda r: r["limit"]):
        for rank, found in enumerate(run["results"], 1):
            key = (run["entry"], run["upstream"], found["id"])
            if verdicts.get(key) == "y":
                break
            out.setdefault(key, {}).setdefault(rank, []).append(run["limit"])
    return out


def _places(ranks: dict[int, list[int]]) -> str:
    return "，".join(f"limit {'、'.join(map(str, limits))} 第 {rank} 条" for rank, limits in ranks.items())


def _still_to_judge(
    before: dict[tuple[str, str, str], dict[int, list[int]]], verdicts: dict[tuple[str, str, str], str]
) -> list[str]:
    """The unjudged results that can still change a number, or a count where none is judged yet."""
    started = {key[:2] for key, mark in verdicts.items() if mark in ("y", "n")}
    untouched: dict[tuple[str, str], int] = {}
    out = []
    for key, ranks in sorted(before.items(), key=lambda item: item[0][:2]):
        if verdicts.get(key) in ("y", "n"):
            continue
        entry, upstream, result = key
        if key[:2] in started:
            out.append(f"- {entry} · {upstream} `{result}`：{_places(ranks)}")
        else:
            untouched[key[:2]] = untouched.get(key[:2], 0) + 1
    out += [f"- {entry} · {upstream}：{n} 条都还没判" for (entry, upstream), n in untouched.items()]
    return out


def _auto_misses_before_hit(
    before: dict[tuple[str, str, str], dict[int, list[int]]], rows: Sequence[dict[str, str]]
) -> list[str]:
    """Those judged 'n' by name: another name for the same theorem would move the hit up."""
    by_key = {_key(r): r for r in rows}
    return [
        f"- {key[0]} · {key[1]} `{key[2]}`：{_places(ranks)}"
        for key, ranks in sorted(before.items(), key=lambda item: item[0][:2])
        if key in by_key and by_key[key]["by"] == AUTO and by_key[key]["hit"] == "n"
    ]


def _prefix_mismatches(runs: Sequence[dict[str, Any]]) -> list[str]:
    """Entries where a smaller limit did not return the first results of a larger one."""
    lists: dict[tuple[str, str], dict[int, list[str]]] = {}
    for run in runs:
        if run["state"] == str(UpstreamState.ok):
            lists.setdefault((run["entry"], run["upstream"]), {})[run["limit"]] = [r["id"] for r in run["results"]]
    out = []
    for (entry, upstream), by_limit in sorted(lists.items()):
        limits = sorted(by_limit)
        for small, large in itertools.pairwise(limits):
            if by_limit[large][: len(by_limit[small])] != by_limit[small]:
                out.append(f"{entry} · {upstream}：limit {small} 的结果不是 limit {large} 的前 {small} 条")
    return out


def report(
    entries: Sequence[dict[str, Any]],
    runs: Sequence[dict[str, Any]],
    rows: Sequence[dict[str, str]],
    drafts: bool,
    ran_at: str,
) -> str:
    verdicts = {_key(r): r["hit"].strip().lower() for r in rows}
    limits = sorted({run["limit"] for run in runs})
    upstreams = [a.name for a in UPSTREAMS if any(run["upstream"] == a.name for run in runs)]
    at = {(run["entry"], run["upstream"], run["limit"]): outcome(run, verdicts) for run in runs}
    ids = [e["id"] for e in entries]

    out = ["# 基准评测：正确的定理排在每家上游的前几条", ""]
    if drafts:
        out += ["**用的是 `bench/drafts/` 里没有核对过的草稿：结果只用来调通流程，不能当结论。**", ""]
    before = _before_first_hit(runs, verdicts)
    pending = sum(1 for key in before if verdicts.get(key) not in ("y", "n"))
    out += [
        f"- 跑于 {ran_at}，{len(entries)} 条查询，每家上游按 limit = {', '.join(map(str, limits))} 各问一次。",
        "- search_theorems 问 TheoremSearch 和 LeanSearch；find_formal 问 LeanSearch 和 TheoremGraph，"
        "再把两家的排名合起来，合起来的结果这里没有单独一行。",
        f"- 判定表 `{SHEET}` 里还有 {pending} 个结果要判，见“还要判的”。没判完的条目不算进命中率。"
        if pending
        else f"- 判定表 `{SHEET}` 里会影响数字的结果都判完了。",
        "",
        "| 上游 | limit | 命中 | 没命中 | 没判完 | 上游失败 | 命中率（已判完的） |",
        "|---|---|---|---|---|---|---|",
    ]
    for upstream in upstreams:
        for limit in limits:
            states = [at[(i, upstream, limit)].state for i in ids if (i, upstream, limit) in at]
            hit, miss = states.count("hit"), states.count("miss")
            rate = f"{hit / (hit + miss):.0%}" if hit + miss else "—"
            out.append(
                f"| {upstream} | {limit} | {hit} | {miss} | {states.count('pending')} | "
                f"{states.count('failed')} | {rate} |"
            )
    out.append("")

    if pending:
        out += [
            "## 还要判的",
            "",
            "判定表里 `hit` 是空的或 `?`，并且在某一档 limit 里排在第一个 y 之前（没有 y 的则是全部）。"
            "同一条查询从上往下判，判出一个 y 就可以先停，重新生成报告；"
            "上游在不同 limit 下的顺序可能不同，如果还有别的要判，会继续列在这里。",
            "",
        ]
        out += [*_still_to_judge(before, verdicts), ""]

    if 3 in limits and 5 in limits:
        out += ["## limit 从 5 降到 3 会丢掉的", ""]
        lost = [
            f"- {i} · {upstream}：limit 5 时排第 {at[(i, upstream, 5)].rank}"
            for upstream in upstreams
            for i in ids
            if (i, upstream, 5) in at and at[(i, upstream, 5)].state == "hit"
            and (i, upstream, 3) in at and at[(i, upstream, 3)].state == "miss"
        ]
        undecided = sum(
            1
            for upstream in upstreams
            for i in ids
            if (i, upstream, 5) in at and at[(i, upstream, 5)].state in ("hit", "pending")
            and (i, upstream, 3) in at and at[(i, upstream, 3)].state in ("miss", "pending")
            and "pending" in (at[(i, upstream, 3)].state, at[(i, upstream, 5)].state)
        )
        if undecided:
            lost.append(f"- 还有 {undecided} 处没判完，也可能会丢，见“还要判的”")
        out += (lost or ["- 没有"]) + [""]

    top = limits[-1]
    out += [f"## limit {top} 时第一个正确结果的排名", ""]
    out += ["| 条目 | " + " | ".join(upstreams) + " |", "|---" * (len(upstreams) + 1) + "|"]
    names = {"miss": "没有", "pending": "没判完", "failed": "上游失败"}
    for i in ids:
        cells: list[str] = []
        for upstream in upstreams:
            o = at.get((i, upstream, top))
            cells.append("—" if o is None else o.rank if o.state == "hit" else names[o.state])
        out.append(f"| {i} | " + " | ".join(cells) + " |")
    out += ["", "“≤ r”：排在它前面的结果还有没判的，第一个正确结果可能更靠前。", ""]

    second_looks = _auto_misses_before_hit(before, rows)
    out += [
        "## 按名字判为 n、但排在第一个命中之前的",
        "",
        "Lean 结果是按 `expected.lean` 里的名字自动判的。下面这些不在名单里，却排在第一个命中前面"
        "（没命中的条目则是全部）：如果其中有同一条定理的另一种写法，第一个命中就该提前，"
        "命中率也会变。请人看一眼，改判时在 `by` 写上名字。",
        "",
    ]
    out += second_looks or ["- 没有"]
    out.append("")

    mismatches = _prefix_mismatches(runs)
    out += [
        "## 小 limit 的结果是不是大 limit 的前几条",
        "",
        "每个 limit 都单独问过，命中率不依赖这一点；这里只记录上游的排序稳不稳。",
        "",
    ]
    out += [f"- {m}" for m in mismatches] or ["- 全部一致"]
    failed = [run for run in runs if run["state"] != str(UpstreamState.ok)]
    if failed:
        out += ["", "## 上游失败或降级", ""]
        out += [
            f"- {r['entry']} · {r['upstream']} · limit {r['limit']}：{r['state']}"
            + (f"（{r['detail']}）" if r["detail"] else "")
            + ("，用了缓存里的旧结果" if r["results"] else "")
            for r in failed
        ]
    return "\n".join(out) + "\n"


# --- the two commands ------------------------------------------------------------


def _write_jsonl(path: Path, items: Sequence[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items), encoding="utf-8")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run(
    entries: Sequence[dict[str, Any]],
    out: Path,
    transport: Transport,
    drafts: bool,
    limits: Sequence[int] = LIMITS,
    progress: Any = sys.stderr,
    now: Callable[[], datetime] | None = None,
) -> str:
    """Ask the upstreams, write the run folder, and return the report.

    `now` is the clock, as for Cache: whether a kept answer is still fresh depends on it.
    """
    out.mkdir(parents=True, exist_ok=True)
    clock = now or (lambda: datetime.now(UTC))
    cache = Cache(out / "cache.sqlite3", now=clock)

    async def _collect() -> list[dict[str, Any]]:
        async with AsyncExitStack() as stack:
            if isinstance(transport, LiveTransport):
                await stack.enter_async_context(transport)
            return await collect(entries, transport, cache, limits, progress=progress)

    runs = asyncio.run(_collect())
    ran_at = clock().strftime("%Y-%m-%d %H:%M UTC")
    meta = {"ran_at": ran_at, "drafts": drafts, "limits": list(limits)}
    (out / "run.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_jsonl(out / "entries.jsonl", entries)
    _write_jsonl(out / "results.jsonl", runs)
    rows = judgment_rows(entries, runs, read_sheet(out / SHEET))
    write_sheet(out / SHEET, rows)
    text = report(entries, runs, rows, drafts, ran_at)
    (out / "report.md").write_text(text, encoding="utf-8")
    return text


def rereport(out: Path) -> str:
    """Report again from a run folder, after people have filled in judgments.csv."""
    meta = json.loads((out / "run.json").read_text(encoding="utf-8"))
    entries = _read_jsonl(out / "entries.jsonl")
    runs = _read_jsonl(out / "results.jsonl")
    rows = read_sheet(out / SHEET)
    text = report(entries, runs, rows, meta["drafts"], meta["ran_at"])
    (out / "report.md").write_text(text, encoding="utf-8")
    return text
