"""Check cited Mathlib names against the Mathlib docs built by doc-gen4.

exists:     the name is in the docs' declaration list (declarations/declaration-data.bmp,
            which includes names that to_additive and structures generate).
deprecated: the declaration's block on its docs page carries a deprecated attribute;
            `replacement` is the name the attribute points to, when it gives one.

usage: python scripts/lean_names.py DECLARATION_DATA CACHE_DIR NAME... > checks/lean_check.jsonl
Pages are kept in CACHE_DIR, so each module page is fetched once.
"""

import hashlib
import html
import json
import re
import sys
import urllib.request
from pathlib import Path

BASE = "https://leanprover-community.github.io/mathlib4_docs/"


def page(link: str, cache: Path) -> str:
    url = BASE + link.split("#")[0].removeprefix("./")
    path = cache / (hashlib.sha1(url.encode()).hexdigest() + ".html")
    if not path.exists():
        with urllib.request.urlopen(url, timeout=60) as response:
            path.write_bytes(response.read())
    return path.read_text(encoding="utf-8")


def text(fragment: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", fragment))).strip()


def check(name: str, declarations: dict, cache: Path) -> dict:
    entry = declarations.get(name)
    if entry is None:
        return {"name": name, "exists": False}
    source = page(entry["docLink"], cache)
    start = source.find(f'id="{name}"')
    block = source[start : start + 20000] if start >= 0 else ""
    head = block.split('<div class="decl_header">')[0]
    attrs = re.search(r'<div class="attributes">(.*?)</div>', head)
    attributes = text(attrs.group(1)) if attrs else ""
    deprecated = re.search(r"deprecated\s*([^\s(]*)", attributes)
    return {
        "name": name,
        "exists": True,
        "kind": entry.get("kind"),
        "deprecated": bool(deprecated),
        "replacement": (deprecated.group(1) or None) if deprecated else None,
    }


def main() -> None:
    declarations = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["declarations"]
    cache = Path(sys.argv[2])
    cache.mkdir(parents=True, exist_ok=True)
    for name in sys.argv[3:]:
        print(json.dumps(check(name, declarations, cache), ensure_ascii=False))


if __name__ == "__main__":
    main()
