"""Command line: search by hand, record fixtures, list upstreams, export the schema,
and maintain the catalog of AI-produced results."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from .adapters import ADAPTERS, THEOREM_UPSTREAMS, Query, run_adapter
from .http import Fixture, RecordingTransport, LiveTransport
from .pipeline import search
from .render import render_search, render_upstreams
from .schema import SCHEMA_VERSION, card_json_schema

DEFAULT_SCHEMA_PATH = Path("schema") / f"{SCHEMA_VERSION.replace('/', '-')}.json"


def _cmd_search(args: argparse.Namespace) -> int:
    adapters = [ADAPTERS[name] for name in args.upstream] if args.upstream else list(THEOREM_UPSTREAMS)
    query = Query(text=args.query, limit=args.limit, formal_only=args.formal_only)
    result = asyncio.run(search(adapters, query, LiveTransport()))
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
    for adapter in ADAPTERS.values():
        print(f"{adapter.name:15} {adapter.summary}")
        if args.verbose:
            print(f"{'':15} docs: {adapter.docs_url}")
            print(f"{'':15} terms: {adapter.terms}")
            for note in adapter.notes:
                print(f"{'':15} note: {note}")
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
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Lean types and LaTeX are full of non-ASCII
    parser = argparse.ArgumentParser(prog="mathcite", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("search", help="search upstreams and print cards")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=5, help="results per upstream")
    p.add_argument("--upstream", action="append", choices=sorted(ADAPTERS), help="ask only these (repeatable)")
    p.add_argument("--json", action="store_true", help="print the full result as JSON")
    p.add_argument("--formal-only", action="store_true", help="AI-result upstreams: only Lean-backed results")
    p.set_defaults(run=_cmd_search)

    p = sub.add_parser("record", help="call one upstream live and save the exchange as a test fixture")
    p.add_argument("upstream", choices=sorted(n for n, a in ADAPTERS.items() if not a.is_local))
    p.add_argument("scenario", help="fixture name, e.g. happy")
    p.add_argument("--query", required=True)
    p.add_argument("--limit", type=int, default=3)
    p.add_argument("--description")
    p.set_defaults(run=_cmd_record)

    p = sub.add_parser("upstreams", help="list upstream adapters")
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(run=_cmd_upstreams)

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
