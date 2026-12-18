"""The benchmark runner: judging, keeping people's verdicts, and the report. No network."""

import dataclasses
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from mathcite import bench, cli
from mathcite.adapters import LEANSEARCH, THEOREMGRAPH, THEOREMSEARCH
from mathcite.http import ReplayTransport
from mathcite.testing import load_fixture

QUERY = load_fixture(THEOREMSEARCH, "happy").query["text"]  # LeanSearch's happy fixture asks the same, limit 3

ENTRY: dict[str, Any] = {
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
    "trap": "Nonemptiness is easy to leave out.",
    "checked_by": "someone",
    "checked_on": "2026-12-12",
}


def recorded(at: datetime | None = None) -> ReplayTransport:
    """The happy fixtures, which all ask QUERY with limit 3. `at` dates their answers."""
    fixtures = {a.name: load_fixture(a, "happy") for a in bench.UPSTREAMS}
    if at is not None:
        fixtures = {name: dataclasses.replace(f, recorded_at=at) for name, f in fixtures.items()}
    return ReplayTransport(fixtures)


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
    graph = [r for r in rows if r["upstream"] == THEOREMGRAPH.name]
    assert [(r["result"], r["hit"], r["by"]) for r in graph] == [
        ("ContractingWith.fixedPoint", "n", "auto"),
        ("ContractingWith.exists_fixedPoint", "n", "auto"),
        ("ContractingWith.fixedPoint_unique", "y", "auto"),
    ]
    assert len(papers) == 3 and all(r["hit"] == "" for r in papers)
    assert all(r["expected"] == ENTRY["expected"]["statement"] for r in papers)
    # What the person needs to judge is on the row: the entry's exclusions, and the
    # upstream's paraphrase, which an agent sees on the card too.
    assert all(r["trap"] == ENTRY["trap"] for r in rows)
    assert papers[0]["in_words"] == "A contraction on a complete metric space has a unique fixed point."
    assert "| leansearch | 3 | 1 | 0 | 0 | 0 | 100% |" in text
    assert "| theoremsearch | 3 | 0 | 0 | 1 | 0 | — |" in text  # waiting for a person
    for name in ("run.json", "entries.jsonl", "results.jsonl", "report.md", "cache.sqlite3"):
        assert (tmp_path / name).exists(), name


def test_a_rerun_keeps_what_people_judged_and_asks_nothing_again(tmp_path):
    # A replayed answer is dated when its fixture was recorded, and a kept answer is only
    # fresh for a while (TheoremSearch: 7 days). On the real clock the rerun asked again
    # from 2026-12-16 on, so the answers get one date and the clock stands still an hour later.
    answered = datetime(2026, 12, 18, tzinfo=UTC)

    def clock() -> datetime:
        return answered + timedelta(hours=1)

    bench.run([ENTRY], tmp_path, recorded(answered), drafts=False, limits=[3], progress=None, now=clock)
    rows = bench.read_sheet(tmp_path / bench.SHEET)
    for row in rows:
        if row["upstream"] == THEOREMSEARCH.name:
            row.update(hit="n", by="tester")
        elif row["result"] == "ContractingWith.fixedPoint":
            row.update(hit="y", by="tester", note="also states uniqueness")
    bench.write_sheet(tmp_path / bench.SHEET, rows)

    # Nothing to replay: every answer has to come from the run's own cache.
    text = bench.run([ENTRY], tmp_path, ReplayTransport({}), drafts=False, limits=[3], progress=None, now=clock)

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
    assert "- e1 · leansearch `c`：limit 3、5 第 3 条" in second_looks
    assert "- e2 · leansearch `x`：limit 5 第 1 条" in second_looks  # at limit 3 it is below the hit
    assert "`d`" not in second_looks  # below the first hit: it changes nothing
    assert "theoremsearch" not in second_looks  # judged by a person, not by name


def judged(runs, marks, by="tester"):
    """The sheet of these runs with a person's marks; results not in `marks` are still blank."""
    rows = bench.judgment_rows([ENTRY], runs)
    for row in rows:
        if row["result"] in marks:
            row.update(hit=marks[row["result"]], by=by)
    return rows


def section(text, title):
    return text.split(f"## {title}")[1].split("\n## ")[0]


def test_the_report_lists_what_is_left_when_limits_order_results_differently():
    # `right` is new at limit 5, above z. Judging down the sheet and stopping at `right`
    # leaves z blank, and whether limit 3 misses depends on z.
    runs = [
        run("an-001", "theoremsearch", 3, ["x", "y", "z"]),
        run("an-001", "theoremsearch", 5, ["x", "right", "y", "z", "w"]),
    ]
    stopped = {"x": "n", "y": "n", "right": "y"}

    text = bench.report([ENTRY], runs, judged(runs, stopped), drafts=False, ran_at="now")
    assert "还有 1 个结果要判" in text
    assert "- an-001 · theoremsearch `z`：limit 3 第 3 条" in section(text, "还要判的")
    assert "`w`" not in text  # below the hit at every limit: it changes nothing
    lost = section(text, "limit 从 5 降到 3 会丢掉的")
    assert "还有 1 处没判完" in lost and "没有" not in lost

    text = bench.report([ENTRY], runs, judged(runs, {**stopped, "z": "n"}), drafts=False, ran_at="now")
    assert "还要判的" not in text
    assert "- an-001 · theoremsearch：limit 5 时排第 2" in section(text, "limit 从 5 降到 3 会丢掉的")


def test_the_report_lists_names_left_for_a_person():
    entry = {**ENTRY, "expected": {**ENTRY["expected"], "lean": ["Module.Basis.ofVectorSpace", "right"]}}
    runs = [run("an-001", "leansearch", 5, ["other", "Basis.ofVectorSpace", "right"])]

    text = bench.report([entry], runs, bench.judgment_rows([entry], runs), drafts=False, ran_at="now")

    assert "- an-001 · leansearch `Basis.ofVectorSpace`：limit 5 第 2 条" in section(text, "还要判的")
    assert "`other`" not in section(text, "还要判的")  # judged by name: in the second-look list instead
    assert "| an-001 | ≤ 3 |" in text


def test_a_query_nobody_has_judged_is_one_line():
    runs = [run("an-001", "theoremsearch", 5, ["a", "b", "c"])]

    text = bench.report([ENTRY], runs, judged(runs, {}), drafts=False, ran_at="now")

    assert "- an-001 · theoremsearch：3 条都还没判" in section(text, "还要判的")
