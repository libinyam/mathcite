"""Check literature answers against arXiv: does the paper exist, does the title match,
do the quoted statement and its number appear in the paper's text.

Reads a JSON list of answers ({id, answer, arxiv_id, title, number, quote}) and prints one
JSON line per answer. Text comes from arXiv's HTML (or the PDF through pdftotext when there
is no HTML). Waits 15 s between requests, as arXiv's robots.txt asks, and keeps what it
fetched in CACHE_DIR.

usage: python scripts/arxiv_check.py ANSWERS.json CACHE_DIR > checks/arxiv_check.jsonl
"""

import html
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

CRAWL_DELAY_S = 15
_last_request = [0.0]


def get(url: str, cache: Path) -> bytes | None:
    path = cache / re.sub(r"[^A-Za-z0-9.]+", "_", url)
    if path.exists():
        return path.read_bytes() or None
    wait = CRAWL_DELAY_S - (time.time() - _last_request[0])
    if wait > 0:
        time.sleep(wait)
    _last_request[0] = time.time()
    request = urllib.request.Request(url, headers={"User-Agent": "mathcite-eval"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            data = response.read()
    except urllib.error.HTTPError as error:
        if error.code != 404:
            return None
        data = b""
    path.write_bytes(data)
    return data or None


def words(s: str) -> list[str]:
    s = re.sub(r"\\[a-zA-Z]+", " ", html.unescape(s))
    return re.findall(r"[a-z]{3,}", s.lower())


def cover(quote: str, text: str, n: int = 3) -> float:
    """Share of the quote's word n-grams (words of 3+ letters, TeX commands dropped) found in the text."""
    q, t = words(quote), words(text)
    if len(q) < n:
        return 1.0 if q and set(q) <= set(t) else 0.0
    grams = {tuple(t[i : i + n]) for i in range(len(t) - n + 1)}
    wanted = [tuple(q[i : i + n]) for i in range(len(q) - n + 1)]
    return sum(g in grams for g in wanted) / len(wanted)


def paper_text(arxiv_id: str, cache: Path) -> tuple[str, str | None]:
    body = get(f"https://arxiv.org/html/{arxiv_id}", cache)
    if body and b"ltx_document" in body:
        return re.sub(r"<[^>]+>", " ", body.decode("utf-8", "replace")), "html"
    pdf = get(f"https://arxiv.org/pdf/{arxiv_id}", cache)
    if not pdf:
        return "", None
    path = cache / "current.pdf"
    path.write_bytes(pdf)
    result = subprocess.run(["pdftotext", "-q", str(path), "-"], capture_output=True, text=True, check=False)
    return result.stdout, "pdf"


def check(item: dict, cache: Path) -> dict:
    out: dict = {"id": item["id"], "answer": item.get("answer")}
    raw_id = (item.get("arxiv_id") or "").strip()
    arxiv_id = re.sub(r"^(arxiv:|https?://arxiv\.org/(abs|pdf)/)", "", raw_id, flags=re.I).removesuffix(".pdf")
    if item.get("answer") != "found" or not arxiv_id:
        return out | {"status": "no_answer"}
    out["arxiv_id"] = arxiv_id
    abstract = get(f"https://arxiv.org/abs/{arxiv_id}", cache)
    if not abstract:
        return out | {"status": "paper_not_found"}
    title = re.search(rb'<meta name="citation_title" content="([^"]*)"', abstract)
    out["real_title"] = html.unescape(title.group(1).decode()) if title else ""
    claimed = item.get("title", "")
    out["title_match"] = cover(claimed, out["real_title"], n=2) if words(claimed) else None
    text, via = paper_text(arxiv_id, cache)
    out["text_via"] = via
    if not text:
        return out | {"status": "text_unavailable"}
    out["quote_cover"] = round(cover(item.get("quote", ""), text), 2)
    label = re.match(r"([A-Za-z]+)\.?\s*([\w.]+)", (item.get("number") or "").strip())
    if label:
        pattern = re.escape(label.group(1)) + r"\.?\s*" + re.escape(label.group(2).rstrip(".")) + r"\b"
        out["number_found"] = bool(re.search(pattern, text, re.I))
    c = out["quote_cover"]
    out["status"] = "quote_found" if c >= 0.6 else "quote_partial" if c >= 0.3 else "quote_not_found"
    return out


def main() -> None:
    answers = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    cache = Path(sys.argv[2])
    cache.mkdir(parents=True, exist_ok=True)
    for item in answers:
        print(json.dumps(check(item, cache), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
