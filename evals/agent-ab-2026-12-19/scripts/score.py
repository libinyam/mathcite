"""Tally the run: cited Mathlib names (exists / deprecated) and key-lemma use per group,
and literature answers with their arXiv check.

usage: python scripts/score.py   (run from this folder)
"""

import collections
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> None:
    tasks = {t["id"]: t for t in load_jsonl(HERE / "tasks.jsonl")}
    names = {d["name"]: d for d in load_jsonl(HERE / "checks" / "lean_check.jsonl")}
    arxiv = {d["id"]: d for d in load_jsonl(HERE / "checks" / "arxiv_check.jsonl")}
    for group in "AB":
        tally: collections.Counter[str] = collections.Counter()
        for path in sorted((HERE / "answers").glob(f"{group}_p*.json")):
            for answer in json.loads(path.read_text(encoding="utf-8")):
                task = tasks[answer["id"]]
                cited = {c["name"] for c in answer["cited"]}
                for name in cited:
                    check = names[name]
                    tally["missing" if not check["exists"] else "deprecated" if check["deprecated"] else "ok"] += 1
                if cited & set(task["key"]):
                    tally["key: current name"] += 1
                elif cited & set(task["old"]):
                    tally["key: deprecated name"] += 1
                else:
                    tally["key: other"] += 1
        for path in sorted((HERE / "answers").glob(f"{group}_l*.json")):
            for answer in json.loads(path.read_text(encoding="utf-8")):
                if answer["answer"] != "found":
                    tally["lit: not found"] += 1
                elif group == "B":
                    tally[f"lit: {arxiv[answer['id']]['status']}"] += 1
                else:
                    tally["lit: found (not checked)"] += 1
        print(group, dict(sorted(tally.items())))


if __name__ == "__main__":
    main()
