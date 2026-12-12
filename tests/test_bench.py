"""The benchmark runner: judging, keeping people's verdicts, and the report. No network."""

import json
from pathlib import Path

from mathcite import bench, cli
from mathcite.adapters import LEANSEARCH, THEOREMSEARCH
from mathcite.http import ReplayTransport
from mathcite.testing import load_fixture

QUERY = load_fixture(THEOREMSEARCH, "happy").query["text"]  # LeanSearch's happy fixture asks the same, limit 3

ENTRY = {
    "id": "an-001",
    "domain": "analysis",
    "query": QUERY,
    "query_type": "natural",
    "expected": {
        "statement": "A contraction on a nonempty complete metric space has exactly one fixed point.",
        "source": None,
        "hypotheses": [],
        "lean": ["ContractingWith.fixedPoint_unique", "ContractingWith.fixedPoint_isFixedPt"],
    },
    "trap": None,
    "checked_by": "someone",
    "checked_on": "2026-12-12",
}


def recorded() -> ReplayTransport:
    return ReplayTransport(
        {
            THEOREMSEARCH.name: load_fixture(THEOREMSEARCH, "happy"),
            LEANSEARCH.name: load_fixture(LEANSEARCH, "happy"),
        }
    )


def test_a_lean_name_is_judged_by_the_expected_names():
    expected = ["Module.Basis.ofVectorSpace", "Matrix.det_mul"]

    assert bench.lean_verdict("Matrix.det_mul", expected) == ("y", "")
    assert bench.lean_verdict("Matrix.det_transpose", expected) == ("n", "")
    # Mathlib renamed Basis to Module.Basis; an index of an older Mathlib has the old name.
    mark, note = bench.lean_verdict("Basis.ofVectorSpace", expected)
    assert mark == "?" and "Module.Basis.ofVectorSpace" in note


def test_only_checked_entries_run_unless_drafts(tmp_path):
    unchecked = {**ENTRY, "id": "an-002", "checked_by": None}
    lines = "".join(json.dumps(e) + "\n" for e in (ENTRY, unchecked))
    (tmp_path / "analysis.jsonl").write_text(lines, encoding="utf-8")
    (tmp_path / "drafts").mkdir()
    (tmp_path / "drafts" / "analysis.jsonl").write_text(lines, encoding="utf-8")

    entries, left_out = bench.load_entries(tmp_path, drafts=False)
    assert [e["id"] for e in entries] == ["an-001"] and left_out == 1
    entries, left_out = bench.load_entries(tmp_path, drafts=True)
    assert [e["id"] for e in entries] == ["an-001", "an-002"] and left_out == 0


def test_a_run_judges_lean_results_and_leaves_papers_to_a_person(tmp_path):
    text = bench.run([ENTRY], tmp_path, recorded(), drafts=False, limits=[3], progress=None)

    rows = bench.read_sheet(tmp_path / bench.SHEET)
    lean = [r for r in rows if r["upstream"] == LEANSEARCH.name]
    papers = [r for r in rows if r["upstream"] == THEOREMSEARCH.name]
    assert [(r["result"], r["hit"], r["by"]) for r in lean] == [
        ("ContractingWith.fixedPoint_unique", "y", "auto"),
        ("ContractingWith.efixedPoint'", "n", "auto"),
        ("ContractingWith.fixedPoint", "n", "auto"),
    ]
    assert len(papers) == 3 and all(r["hit"] == "" for r in papers)
    assert all(r["expected"] == ENTRY["expected"]["statement"] for r in papers)
    assert "| leansearch | 3 | 1 | 0 | 0 | 0 | 100% |" in text
    assert "| theoremsearch | 3 | 0 | 0 | 1 | 0 | — |" in text  # waiting for a person
    for name in ("run.json", "entries.jsonl", "results.jsonl", "report.md", "cache.sqlite3"):
        assert (tmp_path / name).exists(), name


def test_a_rerun_keeps_what_people_judged_and_asks_nothing_again(tmp_path):
    bench.run([ENTRY], tmp_path, recorded(), drafts=False, limits=[3], progress=None)
    rows = bench.read_sheet(tmp_path / bench.SHEET)
    for row in rows:
        if row["upstream"] == THEOREMSEARCH.name:
            row.update(hit="n", by="tester")
        elif row["result"] == "ContractingWith.fixedPoint":
            row.update(hit="y", by="tester", note="also states uniqueness")
    bench.write_sheet(tmp_path / bench.SHEET, rows)

    # Nothing to replay: every answer has to come from the run's own cache.
    text = bench.run([ENTRY], tmp_path, ReplayTransport({}), drafts=False, limits=[3], progress=None)

    rows = {r["result"]: r for r in bench.read_sheet(tmp_path / bench.SHEET)}
    assert rows["ContractingWith.fixedPoint"]["hit"] == "y"
    assert rows["ContractingWith.fixedPoint"]["note"] == "also states uniqueness"
    assert rows["ContractingWith.efixedPoint'"]["by"] == "auto"
    assert "| theoremsearch | 3 | 0 | 1 | 0 | 0 | 0% |" in text
    assert bench.rereport(tmp_path) == text


def test_the_report_command_reads_a_run_folder(tmp_path, capsys):
    bench.run([ENTRY], tmp_path, recorded(), drafts=False, limits=[3], progress=None)

    assert cli.main(["bench", "report", str(tmp_path)]) == 0
    assert "| leansearch | 3 | 1 | 0 | 0 | 0 | 100% |" in capsys.readouterr().out


def test_the_run_command_says_when_there_is_nothing_checked_to_run(tmp_path, capsys):
    (tmp_path / "analysis.jsonl").write_text(json.dumps({**ENTRY, "checked_by": None}) + "\n", encoding="utf-8")

    assert cli.main(["bench", "run", "--dir", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "left out 1 entries with no checked_by" in err
    assert "--drafts runs the drafts" in err


def run(entry, upstream, limit, ids, state="ok"):
    results = [{"id": i, "where": i, "statement": ""} for i in ids]
    return {"entry": entry, "upstream": upstream, "limit": limit, "state": state, "detail": None,
            "cached_at": None, "results": results}


def test_the_report_names_what_limit_3_would_lose():
    entries = [{**ENTRY, "id": "e1"}, {**ENTRY, "id": "e2"}]
    runs = [
        run("e1", "leansearch", 3, ["a", "b", "c"]),
        run("e1", "leansearch", 5, ["a", "b", "c", "right", "d"]),
        run("e2", "leansearch", 3, ["right", "x", "y"]),
        run("e2", "leansearch", 5, ["x", "right", "y", "z", "w"]),  # a different order at 5
        run("e1", "theoremsearch", 3, [], state="timeout"),
        run("e1", "theoremsearch", 5, ["p"]),
        run("e2", "theoremsearch", 3, ["q", "r", "s"]),
        run("e2", "theoremsearch", 5, ["q", "r", "s", "t", "u"]),
    ]
    verdicts = {"right": "y", "p": "", "q": "", "r": "y"}  # a person said r; p and q are not judged yet
    rows = [
        {
            "entry": r["entry"],
            "upstream": r["upstream"],
            "result": x["id"],
            "hit": verdicts.get(x["id"], "n"),
            "by": "auto" if r["upstream"] == "leansearch" else "tester",
        }
        for r in runs
        for x in r["results"]
    ]

    text = bench.report(entries, runs, rows, drafts=True, ran_at="2026-12-12 00:00 UTC")

    assert "没有核对过的草稿" in text
    assert "| leansearch | 3 | 1 | 1 | 0 | 0 | 50% |" in text
    assert "| leansearch | 5 | 2 | 0 | 0 | 0 | 100% |" in text
    assert "| theoremsearch | 3 | 1 | 0 | 0 | 1 | 100% |" in text  # e1 failed, e2 hit
    assert "- e1 · leansearch：limit 5 时排第 4" in text
    assert "- e2 · leansearch：limit 3 的结果不是 limit 5 的前 3 条" in text
    assert "e1 · theoremsearch · limit 3：timeout" in text
    # q, above the first hit r, is not judged yet: the first hit may be q.
    assert "| e2 | ≤ 2 | 2 |" in text
    # Results judged 'n' by name above the first hit, for a person to look at again.
    second_looks = text.split("排在第一个命中之前的")[1].split("##")[0]
    assert "- e1 · leansearch 第 3 条：`c`" in second_looks
    assert "- e2 · leansearch 第 1 条：`x`" in second_looks
    assert "`d`" not in second_looks  # below the first hit: it changes nothing
    assert "theoremsearch" not in second_looks  # judged by a person, not by name
