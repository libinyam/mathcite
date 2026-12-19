"""Command line: search by hand, check a card's source, record fixtures, list upstreams,
run the benchmark, export the schema, inspect the local cache, and maintain the catalog
of AI-produced results."""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import bench
from .adapters import ADAPTERS, THEOREM_UPSTREAMS, Query, run_adapter
from .adapters.base import DAY, DEFAULT_LIMIT
from .cache import CALL_MAX_AGE, CARD_MAX_AGE, RESPONSE_MAX_AGE, Cache
from .http import Fixture, HttpRequest, HttpResponse, LiveTransport, RecordingTransport
from .pipeline import search
from .render import render_checked, render_search, render_upstream_list, render_upstreams
from .schema import SCHEMA_VERSION, card_json_schema

DEFAULT_SCHEMA_PATH = Path("schema") / f"{SCHEMA_VERSION.replace('/', '-')}.json"
VERIFY_FIXTURES = Path(__file__).parent / "verify" / "fixtures"


def _cmd_mcp(args: argparse.Namespace) -> int:
    """The same server as `python -m mathcite.mcp_server`. Clients that install from the MCP
    Registry run `uvx mathcite` with arguments, so it has to be a subcommand (server.json)."""
    from .mcp_server import main as serve

    serve()
    return 0


def _cmd_search(args: argparse.Namespace) -> int:
    adapters = [ADAPTERS[name] for name in args.upstream] if args.upstream else list(THEOREM_UPSTREAMS)
    query = Query(text=args.query, limit=args.limit, formal_only=args.formal_only)
    cache = None if args.no_cache else Cache.default()

    async def _run():
        async with LiveTransport() as transport:
            return await search(adapters, query, transport, cache)

    result = asyncio.run(_run())
    if args.json:
        print(result.model_dump_json(indent=2))
    else:
        print(render_search(result))
    return 0


def _cmd_record(args: argparse.Namespace) -> int:
    adapter = ADAPTERS[args.upstream]
    query = Query(text=args.query, limit=args.limit)
    transport = RecordingTransport()
    result = asyncio.run(run_adapter(adapter, query, transport))
    print(render_upstreams([result.status]))
    if not transport.calls:
        print("nothing recorded: the upstream did not answer", file=sys.stderr)
        return 1
    request, response = transport.calls[-1]
    fixture = Fixture(
        name=args.scenario,
        description=args.description or f"live call to {adapter.name}, recorded with `mathcite record`",
        recorded_at=response.fetched_at,
        synthetic=False,
        query=query.model_dump(),
        calls=[{"req": request.to_dict(), "res": {"status": response.status, "body": response.body}}],
    )
    path = adapter.fixtures_dir / f"{args.scenario}.json"
    fixture.save(path)
    print(f"wrote {path}")
    return 0


def _checkouts(pairs: list[str]) -> dict[str, Path]:
    out = {}
    for pair in pairs:
        name, sep, path = pair.partition("=")
        if not sep:
            raise SystemExit(f"--checkout wants NAME=PATH, got {pair!r}")
        out[name] = Path(path).expanduser()
    return out


def _cmd_ingest_ai_results(args: argparse.Namespace) -> int:
    from .ai_results.ingest import build_catalog, load_manifest, write_catalog

    catalog = build_catalog(_checkouts(args.checkout), load_manifest())
    write_catalog(catalog)
    for source in catalog["sources"]:
        print(f"{source['name']:24} {source['commit'][:12]}  {source['entries']} entries")
    return 0


def _cmd_upstreams(args: argparse.Namespace) -> int:
    if args.verbose:
        cache = Cache.default()
        print(render_upstream_list(None if cache is None else {name: cache.get_calls(name) for name in ADAPTERS}))
        return 0
    for adapter in ADAPTERS.values():
        print(f"{adapter.name:15} {adapter.summary}")
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    from .verify import for_fixture, verify_source, zbmath

    cache = Cache.default()
    if cache is None:
        print("cache is off (MATHCITE_CACHE=off): search and verify need the cache to pass cards", file=sys.stderr)
        return 1
    card = cache.get_card(args.card_id)
    if card is None:
        print(f"unknown card {args.card_id!r}: search for it first (cards are kept in the cache)", file=sys.stderr)
        return 1
    recorder = RecordingTransport() if args.record else None
    transport = recorder or LiveTransport()
    checked, outcome = asyncio.run(verify_source(card, transport, cache=cache))
    if outcome.method is None:
        print(f"not checked: {outcome.evidence}")
        return 0
    cache.put_cards([checked])
    if outcome.lasting:
        cache.put_check(checked)
    print(render_checked(checked, outcome.note))
    if recorder is not None:
        asked_zbmath = zbmath.build_request(card.source)
        source = [call for call in recorder.calls if call[0] != asked_zbmath]
        publication = [call for call in recorder.calls if call[0] == asked_zbmath]
        for request, response in publication:
            _save_fixture(f"zbmath-{args.record}", zbmath.ENDPOINT.name, args.card_id, request, response,
                          zbmath.trim(response.body))
        if not source:
            print("the check was not recorded: the source did not answer", file=sys.stderr)
            return 1
        request, response = source[-1]
        endpoint, body = for_fixture(card, response.body)
        _save_fixture(args.record, endpoint, args.card_id, request, response, body)
    return 0


def _save_fixture(
    name: str, endpoint: str, card_id: str, request: HttpRequest, response: HttpResponse, body: Any
) -> None:
    fixture = Fixture(
        name=name,
        description=(
            f"live call to {endpoint} for {card_id}, recorded with `mathcite verify --record`; "
            "the answer is trimmed to what mathcite reads"
        ),
        recorded_at=response.fetched_at,
        synthetic=False,
        query={"card_id": card_id},
        calls=[{"req": request.to_dict(), "res": {"status": response.status, "body": body}}],
    )
    path = VERIFY_FIXTURES / f"{name}.json"
    fixture.save(path)
    print(f"wrote {path}")


def _cmd_bench_run(args: argparse.Namespace) -> int:
    entries, unchecked = bench.load_entries(Path(args.dir), args.drafts)
    if args.only:
        wanted = set(args.only.split(","))
        entries = [e for e in entries if e["id"] in wanted]
    if unchecked:
        print(f"left out {unchecked} entries with no checked_by", file=sys.stderr)
    if not entries:
        where = Path(args.dir) / ("drafts" if args.drafts else "")
        print(f"no entries to run in {where}" + ("" if args.drafts else " (--drafts runs the drafts)"),
              file=sys.stderr)
        return 1
    limits = [int(n) for n in args.limits.split(",")]
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    out = Path(args.out) if args.out else Path(args.dir) / "runs" / (stamp + ("-drafts" if args.drafts else ""))
    print(bench.run(entries, out, LiveTransport(), args.drafts, limits))
    print(f"wrote {out}; judge the blank rows of {out / bench.SHEET} (down to the first y of each query), "
          f"then run `mathcite bench report {out}`: it lists any row that still has to be judged",
          file=sys.stderr)
    return 0


def _cmd_bench_sources(args: argparse.Namespace) -> int:
    entries = bench.all_entries(Path(args.dir))
    problems = bench.check_sources(entries, LiveTransport(), progress=lambda line: print(line, file=sys.stderr))
    for problem in problems:
        print(problem)
    print(f"{len(entries)} entries, {len(problems)} problems", file=sys.stderr)
    return 1 if problems else 0


def _cmd_bench_report(args: argparse.Namespace) -> int:
    print(bench.rereport(Path(args.folder)))
    return 0


def _cmd_cache(args: argparse.Namespace) -> int:
    cache = Cache.default()
    if cache is None:
        print("cache is off (MATHCITE_CACHE=off)")
        return 0
    if args.clear:
        cache.clear()
        print(f"cleared {cache.path}")
        return 0
    stats = cache.stats()
    print(f"path:      {stats['path']}")
    print(f"size:      {stats['bytes'] / 1024:.0f} KiB")
    print(f"cards:     {stats['cards']} (kept {CARD_MAX_AGE.days} days)")
    print(f"checks:    {stats['checks']} source checks (kept {CARD_MAX_AGE.days} days)")
    print(f"calls:     {stats['calls']} upstream calls, for how they went (kept {CALL_MAX_AGE.days} day)")
    print(f"responses: {sum(stats['responses'].values())} (kept {RESPONSE_MAX_AGE.days} days as a fallback)")
    for name, count in stats["responses"].items():
        ttl = ADAPTERS[name].cache_ttl_s / DAY if name in ADAPTERS else None
        fresh_for = f", reused for {ttl:g} days" if ttl is not None else ""
        print(f"  {name:15} {count}{fresh_for}")
    return 0


def _cmd_export_schema(args: argparse.Namespace) -> int:
    text = json.dumps(card_json_schema(), ensure_ascii=False, indent=2) + "\n"
    path = Path(args.out)
    if args.check:
        current = path.read_text(encoding="utf-8") if path.exists() else ""
        if current != text:
            print(
                f"{path} is out of date: run `mathcite export-schema` and commit it "
                f"(and bump SCHEMA_VERSION if the change breaks existing cards)",
                file=sys.stderr,
            )
            return 1
        print(f"{path} is up to date")
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")  # Lean types and LaTeX are full of non-ASCII
    parser = argparse.ArgumentParser(prog="mathcite", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("mcp", help="run the MCP server over stdio, for an agent to connect to")
    p.set_defaults(run=_cmd_mcp)

    p = sub.add_parser("search", help="search upstreams and print cards")
    p.add_argument("query")
    p.add_argument(
        "--limit", type=int, default=DEFAULT_LIMIT, help="results per upstream (default: %(default)s)"
    )
    p.add_argument("--upstream", action="append", choices=sorted(ADAPTERS), help="ask only these (repeatable)")
    p.add_argument("--json", action="store_true", help="print the full result as JSON")
    p.add_argument("--formal-only", action="store_true", help="AI-result upstreams: only Lean-backed results")
    p.add_argument("--no-cache", action="store_true", help="ask every upstream now and store nothing")
    p.set_defaults(run=_cmd_search)

    p = sub.add_parser("record", help="call one upstream live and save the exchange as a test fixture")
    p.add_argument("upstream", choices=sorted(n for n, a in ADAPTERS.items() if not a.is_local))
    p.add_argument("scenario", help="fixture name, e.g. happy")
    p.add_argument("--query", required=True)
    p.add_argument("--limit", type=int, default=3)
    p.add_argument("--description")
    p.set_defaults(run=_cmd_record)

    p = sub.add_parser("upstreams", help="list upstream adapters")
    p.add_argument(
        "-v", "--verbose", action="store_true",
        help="with coverage, limits, terms, notes and how calls went lately, as list_upstreams gives them to agents",
    )
    p.set_defaults(run=_cmd_upstreams)

    p = sub.add_parser("verify", help="check a card against its source (arXiv HTML, Mathlib docs)")
    p.add_argument("card_id", help="a card id from an earlier search")
    p.add_argument("--record", metavar="SCENARIO", help="also save the source's answer as a test fixture")
    p.set_defaults(run=_cmd_verify)

    p = sub.add_parser("bench", help="benchmark: how often the right theorem is in each upstream's first k results")
    bench_sub = p.add_subparsers(dest="bench_command", required=True)
    b = bench_sub.add_parser("run", help="ask the upstreams live for every benchmark query; write a run folder")
    b.add_argument("--dir", default="bench", help="the benchmark folder (default: bench)")
    b.add_argument("--drafts", action="store_true", help="run the unchecked drafts, to try the pipeline")
    b.add_argument("--out", help="run folder (default: <dir>/runs/<date>, with -drafts for drafts)")
    b.add_argument("--limits", default=",".join(map(str, bench.LIMITS)), help="comma-separated, default 3,5,10")
    b.add_argument("--only", help="comma-separated entry ids")
    b.set_defaults(run=_cmd_bench_run)
    b = bench_sub.add_parser("report", help="report again from a run folder after judging its sheet")
    b.add_argument("folder", help="the run folder")
    b.set_defaults(run=_cmd_bench_report)
    b = bench_sub.add_parser(
        "sources", help="open every entry's source in the Mathlib docs and check the declaration is there"
    )
    b.add_argument("--dir", default="bench", help="the benchmark folder (default: bench)")
    b.set_defaults(run=_cmd_bench_sources)

    p = sub.add_parser("cache", help="show the local cache (or empty it with --clear)")
    p.add_argument("--clear", action="store_true", help="delete every cached answer and card")
    p.set_defaults(run=_cmd_cache)

    p = sub.add_parser(
        "ingest-ai-results",
        help="rebuild ai_results/catalog.json from local checkouts at the pinned commits",
    )
    p.add_argument("--checkout", action="append", required=True, metavar="NAME=PATH",
                   help="a checkout of a manifest repository, at its pinned commit (one per repository)")
    p.set_defaults(run=_cmd_ingest_ai_results)

    p = sub.add_parser("export-schema", help="write the card JSON Schema")
    p.add_argument("--out", default=str(DEFAULT_SCHEMA_PATH))
    p.add_argument("--check", action="store_true", help="fail if the file differs instead of writing it")
    p.set_defaults(run=_cmd_export_schema)

    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
