"""Read pinned checkouts of AI-result repositories into catalog.json.

Run by hand when a pin moves (see manifest.toml); never at query time. Each
layout reader takes only what the repository states. When a field is not there
it stays empty: no guessing, no model.

What a reader produces per result: the fields of a SourceRecord except
`upstream` and `fetched_at`, which the adapter adds at query time.
"""

from __future__ import annotations

import html
import json
import re
import subprocess
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..schema import (
    AiOrigin,
    ClaimStatus,
    Kind,
    License,
    Source,
    SourceType,
)

HERE = Path(__file__).parent
MANIFEST_PATH = HERE / "manifest.toml"
CATALOG_PATH = HERE / "catalog.json"
CATALOG_FORMAT = "mathcite-ai-results/1"


@dataclass(frozen=True)
class Pin:
    name: str
    url: str
    commit: str
    license: str
    producer: str
    layout: str

    @property
    def repo(self) -> str:
        return self.url.removeprefix("https://")

    def blob(self, path: str) -> str:
        return f"{self.url}/blob/{self.commit}/{path}"

    def tree(self, path: str) -> str:
        return f"{self.url}/tree/{self.commit}/{path}"


def load_manifest(path: Path = MANIFEST_PATH) -> list[Pin]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return [Pin(**entry) for entry in data["repo"]]


# --- Helpers ---------------------------------------------------------------


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _strip_md_links(text: str) -> str:
    """'[paper](eth/paper.pdf) in the folder' -> 'paper in the folder'."""
    return re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)


def _strip_html(text: str) -> str:
    """Inline HTML and Markdown emphasis -> plain text: '2<sup>o(*n*)</sup>' -> '2^(o(n))'."""
    text = re.sub(r"<sup>(.*?)</sup>", r"^(\1)", text)
    text = re.sub(r"<sub>(.*?)</sub>", r"_(\1)", text)
    text = re.sub(r"</?(?:i|b|em|strong)>", "", text)
    text = re.sub(r"\$`(.+?)`\$", r"$\1$", text)  # GitHub's $`x`$ math -> $x$
    text = html.unescape(text)
    return re.sub(r"(?<![\\*])\*{1,2}([^*\n]+?)\*{1,2}", r"\1", text)


def _toolchain(project: Path) -> str | None:
    file = project / "lean-toolchain"
    return _read(file).strip() if file.exists() else None


def lean_signature(source: str, name: str) -> str | None:
    """The `theorem ... :=` header of `name` in a Lean file, or None if it is not found.

    Challenge files state theorems either with the full name or inside a namespace,
    so try the full name and then each shorter suffix.
    """
    parts = name.split(".")
    for start in range(len(parts)):
        short = ".".join(parts[start:])
        match = re.search(
            r"(?m)^\s*(?:theorem|lemma)\s+" + re.escape(short) + r"(?=[\s:({\[])(.*?):=",
            source,
            flags=re.DOTALL,
        )
        if match:
            return _flat(f"theorem {short}{match.group(1)}").rstrip()
    return None


def _comparator_formals(root: Path, project_dir: Path, config_path: Path, package: str) -> list[dict[str, Any]]:
    """One Lean declaration per theorem a comparator configuration names, typed from its challenge file.

    Stored compactly; the adapter turns each into a Formal with the pinned commit and URL.
    """
    config = json.loads(_read(config_path))
    module = config.get("challenge_module") or ""
    challenge = project_dir / (module.replace(".", "/") + ".lean")
    text = _read(challenge) if challenge.exists() else ""
    out = []
    for theorem in config.get("theorem_names", []):
        item: dict[str, Any] = {"name": theorem, "package": package}
        signature = lean_signature(text, theorem) if text else None
        if signature:
            item["type_signature"] = signature
        if challenge.exists():
            item["file"] = challenge.relative_to(root).as_posix()
        out.append(item)
    return out


def _license(pin: Pin, attribution: str) -> License:
    return License(spdx=pin.license, attribution=attribution)


# --- openai/math -----------------------------------------------------------

_FAMILY = re.compile(r"^\*\*(?P<num>\d{3})\. (?P<title>.+?)\*\* (?P<summary>.*)$")
_MANUSCRIPT = re.compile(r"^&emsp;\[(?P<title>.+?)\]\(preprints/(?P<dir>[^/]+)/[^)]*\)\s*$")
_README_TITLE = re.compile(r"^# \[(?P<title>.+?)\]\((?P<file>[^)]+)\)", re.MULTILINE)
_YEAR = re.compile(r"\b(20\d\d)\b")


def _first_sentence(text: str) -> str:
    match = re.match(r"(.+?[.!?])(\s|$)", text)
    return match.group(1) if match else text


def _openai_contents(root: Path) -> dict[str, dict[str, Any]]:
    """preprint dir -> {family, family_title, family_summary, abstract} from CONTENTS.md."""
    out: dict[str, dict[str, Any]] = {}
    family: dict[str, str] = {}
    lines = _read(root / "CONTENTS.md").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if m := _FAMILY.match(line):
            family = {
                "family": m["num"],
                "family_title": _strip_html(m["title"]).rstrip("."),
                "family_summary": _strip_html(m["summary"]),
            }
        elif m := _MANUSCRIPT.match(line):
            abstract: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].startswith("</td>"):
                abstract.append(lines[i])
                i += 1
            out[m["dir"]] = {**family, "abstract": _strip_html(_flat(" ".join(abstract)))}
            continue
        i += 1
    # A family's title and summary describe its lead result. Put them on a manuscript only
    # when the family has no other, or a sibling's claim would read as this one's.
    sizes: dict[str, int] = {}
    for info in out.values():
        sizes[info.get("family", "")] = sizes.get(info.get("family", ""), 0) + 1
    for info in out.values():
        if sizes[info.get("family", "")] > 1:
            info.pop("family_title", None)
            info.pop("family_summary", None)
    return out


def _openai_lean_links(root: Path) -> dict[str, tuple[list[Path], str, int]]:
    """preprint dir -> (comparator configurations, the lean/docs note, papers that note covers).

    A note covers one family. When it names several papers it does not say which
    comparator statement goes with which paper, so the count is kept for the card.
    """
    lean = root / "lean"
    links: dict[str, tuple[list[Path], str, int]] = {}
    for doc in sorted((lean / "docs").glob("*.md")):
        text = _read(doc)
        papers = list(dict.fromkeys(re.findall(r"\(\.\./\.\./preprints/([^/)]+)/", text)))
        challenges = re.findall(r"\(\.\./ComparatorChallenges/([^)]+)\.lean\)", text)
        configs = [
            lean / "ComparatorChallenges" / f"{name}.json"
            for name in dict.fromkeys(challenges)
            if (lean / "ComparatorChallenges" / f"{name}.json").exists()
        ]
        for paper in papers:
            known, _, _ = links.get(paper, ([], "", 0))
            links[paper] = (
                known + [c for c in configs if c not in known],
                doc.relative_to(root).as_posix(),
                len(papers),
            )
    return links


def _openai_catalogued(root: Path) -> set[str]:
    """Preprint dirs listed in lean/formalization.yaml `sources` (papers with a formalized main result)."""
    text = _read(root / "lean" / "formalization.yaml")
    return set(re.findall(r"id: \.\./preprints/([^/\s]+)/", text))


def read_openai(pin: Pin, root: Path) -> list[dict[str, Any]]:
    contents = _openai_contents(root)
    lean_links = _openai_lean_links(root)
    formalized = _openai_catalogued(root)
    toolchain = _toolchain(root / "lean")
    entries = []
    for directory in sorted(p for p in (root / "preprints").iterdir() if p.is_dir()):
        readme = directory / "README.md"
        if not readme.exists():
            continue
        head = _read(readme)
        title_match = _README_TITLE.search(head)
        if not title_match:
            continue
        title = title_match["title"].strip()
        year_match = _YEAR.search(head[title_match.end() : title_match.end() + 200])
        info = contents.get(directory.name, {})
        configs, note, papers_in_note = lean_links.get(directory.name, ([], None, 0))
        formal = [
            f
            for config in configs
            for f in _comparator_formals(root, root / "lean", config, pin.name)
        ]
        is_formal = bool(configs) or directory.name in formalized
        source = Source(
            type=SourceType.preprint,
            id=f"{pin.name}/{directory.name}",
            title=title,
            url=pin.tree(f"preprints/{directory.name}"),
            authors=["OpenAI"],
            year=int(year_match.group(1)) if year_match else None,
        )
        entries.append(
            {
                # CONTENTS.md gives an abstract for most manuscripts. A manuscript it does
                # not list yet has only its title, and the card says so by kind 'other'.
                "kind": Kind.other,
                "title": info.get("family_title"),
                "statement_latex": info.get("abstract") or title,
                "statement_text": _first_sentence(info["family_summary"]) if info.get("family_summary") else None,
                "source": source,
                "license": _license(
                    pin,
                    f'OpenAI, "{title}", OpenAI Math Release preprint, {pin.repo} '
                    f"(commit {pin.commit[:7]})",
                ),
                "formal": formal,
                # Read by the adapter to word each Formal's match_evidence.
                "formal_scope": (
                    {"note": note, "papers": papers_in_note} if formal and papers_in_note > 1 else None
                ),
                "ai_origin": AiOrigin(
                    producer=pin.producer,
                    contribution="result",
                    claim_status=ClaimStatus.formal if is_formal else ClaimStatus.paper,
                    repo=pin.repo,
                    commit=pin.commit,
                    path=f"preprints/{directory.name}",
                    toolchain=toolchain if is_formal else None,
                    checker_configs=[c.relative_to(root).as_posix() for c in configs],
                ),
            }
        )
    return entries


# --- anthropics/formal-math ------------------------------------------------

_TABLE_ROW = re.compile(r"^\| \[`(?P<dir>[^`/]+)/`\]\([^)]*\) \| (?P<statement>.+?) \| (?P<pins>.+?) \|\s*$")
_ARXIV = re.compile(r"arXiv:(\d{4}\.\d{4,5})")


def read_formal_math(pin: Pin, root: Path) -> list[dict[str, Any]]:
    entries = []
    for line in _read(root / "README.md").splitlines():
        m = _TABLE_ROW.match(line)
        if not m:
            continue
        project = root / m["dir"]
        if not project.is_dir():
            continue
        statement = _flat(_strip_md_links(m["statement"]))
        arxiv = _ARXIV.search(statement)
        configs = sorted(
            [*project.glob("comparator*.json"), *(project / "comparator").glob("config*.json")]
        )
        formal = [
            f
            for config in configs
            for f in _comparator_formals(root, project, config, f"{pin.name}/{m['dir']}")
        ]
        readme = project / "README.md"
        title = None
        if readme.exists():
            heading = re.search(r"^# (.+)$", _read(readme), re.MULTILINE)
            title = _flat(_strip_html(heading.group(1))) if heading else None
        entries.append(
            {
                "kind": Kind.theorem,
                "title": title,
                "statement_latex": statement,
                "statement_text": None,
                "source": Source(
                    type=SourceType.preprint,
                    id=f"{pin.name}/{m['dir']}",
                    title=title,
                    url=pin.tree(m["dir"]),
                    authors=["Anthropic"],
                ),
                "license": _license(
                    pin, f"Anthropic, formal-math/{m['dir']}, {pin.repo} (commit {pin.commit[:7]})"
                ),
                "formal": formal,
                "ai_origin": AiOrigin(
                    producer=pin.producer,
                    # A row that cites an arXiv paper formalizes a human result; the others
                    # name Claude as the author of the result and ship its paper in the folder.
                    contribution="formalization" if arxiv else "result",
                    claim_status=ClaimStatus.formal if configs else ClaimStatus.paper,
                    repo=pin.repo,
                    commit=pin.commit,
                    path=m["dir"],
                    toolchain=_toolchain(project),
                    checker_configs=[c.relative_to(root).as_posix() for c in configs],
                    paper=f"arXiv:{arxiv.group(1)}" if arxiv else None,
                ),
            }
        )
    return entries


# --- google/gemini-math ----------------------------------------------------


def _latex_group(text: str, start: int) -> str | None:
    """The balanced {...} group that opens at text[start]."""
    if start >= len(text) or text[start] != "{":
        return None
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1 : i]
    return None


def read_gemini(pin: Pin, root: Path) -> list[dict[str, Any]]:
    entries = []
    for directory in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")):
        tex_path = directory / "latex" / "paper.tex"
        if not tex_path.exists():
            continue
        tex = _read(tex_path)
        title_at = tex.find("\\title{")
        title = _latex_group(tex, title_at + len("\\title")) if title_at >= 0 else None
        title = _flat(title.replace("\\\\", " ")) if title else directory.name
        theorem = re.search(
            r"\\begin\{theorem\}(?:\[(?P<name>[^\]]*)\])?(?P<body>.*?)\\end\{theorem\}", tex, re.DOTALL
        )
        if theorem:
            body = re.sub(r"\\label\{[^}]*\}", "", theorem["body"])
            statement, label, kind = _flat(body), theorem["name"], Kind.theorem
        else:
            statement, label, kind = title, None, Kind.other
        lean = directory / "lean"
        has_lean = lean.is_dir() and any(lean.glob("*.lean"))
        entries.append(
            {
                "kind": kind,
                "title": None,
                "statement_latex": statement,
                "statement_text": None,
                "source": Source(
                    type=SourceType.preprint,
                    id=f"{pin.name}/{directory.name}",
                    label=label,
                    title=title,
                    url=pin.tree(directory.name),
                    authors=["Gemini"],
                ),
                "license": _license(
                    pin, f'Gemini (Google), "{title}", {pin.repo} (commit {pin.commit[:7]})'
                ),
                # The Lean packages audit many declarations with `#print axioms` but do not
                # say which one is the paper's main theorem, so no Formal entry is guessed.
                "formal": [],
                "ai_origin": AiOrigin(
                    producer=pin.producer,
                    contribution="result",
                    claim_status=ClaimStatus.formal if has_lean else ClaimStatus.paper,
                    repo=pin.repo,
                    commit=pin.commit,
                    path=f"{directory.name}/lean" if has_lean else directory.name,
                    toolchain=_toolchain(lean) if has_lean else None,
                ),
            }
        )
    return entries


READERS: dict[str, Callable[[Pin, Path], list[dict[str, Any]]]] = {
    "openai": read_openai,
    "formal-math": read_formal_math,
    "gemini": read_gemini,
}


# --- Catalog ---------------------------------------------------------------


def checkout_commit(path: Path) -> str | None:
    try:
        out = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip()


def build_catalog(
    checkouts: dict[str, Path], pins: list[Pin], verify_commit: bool = True
) -> dict[str, Any]:
    """Read every pinned repository from its local checkout. All pins must be given."""
    missing = [p.name for p in pins if p.name not in checkouts]
    if missing:
        raise ValueError(f"no checkout given for: {', '.join(missing)}")
    sources = []
    entries: list[dict[str, Any]] = []
    for pin in pins:
        root = checkouts[pin.name]
        if verify_commit:
            head = checkout_commit(root)
            if head != pin.commit:
                raise ValueError(f"{pin.name}: checkout is at {head}, manifest pins {pin.commit}")
        read = READERS[pin.layout](pin, root)
        sources.append({"name": pin.name, "url": pin.url, "commit": pin.commit, "entries": len(read)})
        entries += read
    return {
        "format": CATALOG_FORMAT,
        "read_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "sources": sources,
        "entries": [_dump(e) for e in entries],
    }


def _dump(entry: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for key, value in entry.items():
        if value in (None, []):
            continue
        if hasattr(value, "model_dump"):
            out[key] = value.model_dump(mode="json", exclude_defaults=True)
        else:
            out[key] = value.value if hasattr(value, "value") else value
    return out


def _indent(text: str) -> str:
    return text.replace("\n", "\n ")


def write_catalog(catalog: dict[str, Any], path: Path = CATALOG_PATH) -> None:
    """One entry per line, so a moved pin shows up as a readable diff."""
    fields = [
        f" {json.dumps(k, ensure_ascii=False)}: {_indent(json.dumps(v, ensure_ascii=False, indent=1))}"
        for k, v in catalog.items()
        if k != "entries"
    ]
    lines = ",\n".join(json.dumps(e, ensure_ascii=False, separators=(",", ":")) for e in catalog["entries"])
    fields.append(f' "entries": [\n{lines}\n ]' if lines else ' "entries": []')
    path.write_text("{\n" + ",\n".join(fields) + "\n}\n", encoding="utf-8")
