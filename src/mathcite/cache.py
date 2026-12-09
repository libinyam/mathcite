"""Local SQLite cache: upstream answers, and the cards built from them.

What it is for (docs/design.md, 缓存):

- Save quota and time. A query repeated within its adapter's `cache_ttl_s` is
  answered from here without calling the upstream.
- Fall back when an upstream fails. An older answer, up to RESPONSE_MAX_AGE,
  is shown instead of nothing; the failure is still reported and the answer is
  marked with when it was fetched.
- Keep cards, so get_card opens a card from an earlier session.

What is stored is the upstream's raw answer, read again by the current adapter
each time, so a fixed adapter also fixes cached answers. Only answers the
adapter could read are stored: never a rate-limit reply, an error or a broken
body.

Tests and benchmarks never use it: they replay committed fixtures.

It never holds a credential: the key is built from the HttpRequest, and the
transport adds credentials only when sending.

A cache that cannot be opened, read or written is a miss, never an error: the
search goes on without it.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

from pydantic import ValidationError

from .http import HttpRequest, HttpResponse
from .schema import Card

log = logging.getLogger(__name__)

FORMAT = 1  # stored as PRAGMA user_version; a file in another format is emptied and rebuilt
RESPONSE_MAX_AGE = timedelta(days=30)  # how long an expired answer stays as a fallback
CARD_MAX_AGE = timedelta(days=180)

_TABLES = """
CREATE TABLE IF NOT EXISTS responses (
    upstream   TEXT NOT NULL,
    request    TEXT NOT NULL,
    status     INTEGER NOT NULL,
    body       TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (upstream, request)
);
CREATE TABLE IF NOT EXISTS cards (
    card_id   TEXT PRIMARY KEY,
    card      TEXT NOT NULL,
    stored_at TEXT NOT NULL
);
"""

T = TypeVar("T")


def default_path() -> Path | None:
    """MATHCITE_CACHE if set ('off' turns the cache off), else the platform's cache directory."""
    env = os.environ.get("MATHCITE_CACHE")
    if env:
        return None if env.strip().lower() == "off" else Path(env).expanduser()
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "mathcite" / "cache.sqlite3"


def request_key(request: HttpRequest) -> str:
    return json.dumps(request.to_dict(), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _stamp(moment: datetime) -> str:
    """UTC with a fixed width, so stored times compare correctly as text."""
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


@dataclass(frozen=True)
class CachedResponse:
    response: HttpResponse  # fetched_at is when the upstream gave this answer
    fresh: bool  # within the adapter's cache_ttl_s; otherwise only a fallback


class Cache:
    def __init__(self, path: Path, now: Callable[[], datetime] | None = None) -> None:
        self.path = path
        self._now = now or (lambda: datetime.now(UTC))
        self._ready = False

    @classmethod
    def default(cls) -> Cache | None:
        """The cache at default_path(), or None when MATHCITE_CACHE=off."""
        path = default_path()
        return cls(path) if path is not None else None

    # --- plumbing ----------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        # One short-lived connection per operation: safe across threads (the MCP
        # server may run sync tools in a worker) and across processes (WAL).
        if not self._ready:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        if not self._ready:
            try:
                self._setup(conn)
            except BaseException:
                conn.close()
                raise
            self._ready = True
        return conn

    def _setup(self, conn: sqlite3.Connection) -> None:
        if conn.execute("PRAGMA user_version").fetchone()[0] not in (0, FORMAT):
            conn.executescript("DROP TABLE IF EXISTS responses; DROP TABLE IF EXISTS cards;")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(_TABLES)
        conn.execute(f"PRAGMA user_version = {FORMAT}")
        now = self._now()
        conn.execute("DELETE FROM responses WHERE fetched_at < ?", (_stamp(now - RESPONSE_MAX_AGE),))
        conn.execute("DELETE FROM cards WHERE stored_at < ?", (_stamp(now - CARD_MAX_AGE),))
        conn.commit()

    def _run(self, what: str, work: Callable[[sqlite3.Connection], T], default: T) -> T:
        try:
            with closing(self._connect()) as conn, conn:
                return work(conn)
        except (sqlite3.Error, OSError, ValueError) as exc:
            log.warning("cache %s failed at %s (%s: %s); going on without it", what, self.path, type(exc).__name__, exc)
            return default

    # --- upstream answers --------------------------------------------------

    def get_response(self, upstream: str, request: HttpRequest, ttl_s: float) -> CachedResponse | None:
        def work(conn: sqlite3.Connection) -> CachedResponse | None:
            row = conn.execute(
                "SELECT status, body, fetched_at FROM responses WHERE upstream = ? AND request = ?",
                (upstream, request_key(request)),
            ).fetchone()
            if row is None:
                return None
            fetched_at = datetime.fromisoformat(row[2])
            age = self._now() - fetched_at
            if age > RESPONSE_MAX_AGE:
                return None
            response = HttpResponse(row[0], json.loads(row[1]), fetched_at)
            return CachedResponse(response, fresh=age.total_seconds() < ttl_s)

        return self._run("read", work, None)

    def put_response(self, upstream: str, request: HttpRequest, response: HttpResponse) -> None:
        def work(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT OR REPLACE INTO responses VALUES (?, ?, ?, ?, ?)",
                (
                    upstream,
                    request_key(request),
                    response.status,
                    json.dumps(response.body, ensure_ascii=False),
                    _stamp(response.fetched_at),
                ),
            )

        self._run("write", work, None)

    # --- cards -------------------------------------------------------------

    def put_cards(self, cards: list[Card]) -> None:
        stored_at = _stamp(self._now())

        def work(conn: sqlite3.Connection) -> None:
            conn.executemany(
                "INSERT OR REPLACE INTO cards VALUES (?, ?, ?)",
                [(card.card_id, card.model_dump_json(), stored_at) for card in cards],
            )

        self._run("write", work, None)

    def get_card(self, card_id: str) -> Card | None:
        def work(conn: sqlite3.Connection) -> Card | None:
            row = conn.execute(
                "SELECT card, stored_at FROM cards WHERE card_id = ?", (card_id,)
            ).fetchone()
            if row is None or self._now() - datetime.fromisoformat(row[1]) > CARD_MAX_AGE:
                return None
            try:
                return Card.model_validate_json(row[0])
            except ValidationError:  # stored under an older card format
                return None

        return self._run("read", work, None)

    # --- maintenance -------------------------------------------------------

    def stats(self) -> dict[str, Any]:
        def work(conn: sqlite3.Connection) -> dict[str, Any]:
            per_upstream = dict(
                conn.execute("SELECT upstream, COUNT(*) FROM responses GROUP BY upstream ORDER BY upstream")
            )
            cards = conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
            return {"responses": per_upstream, "cards": cards}

        out = self._run("read", work, {"responses": {}, "cards": 0})
        out["path"] = str(self.path)
        out["bytes"] = sum(
            p.stat().st_size for p in self.path.parent.glob(self.path.name + "*") if p.is_file()
        ) if self.path.parent.is_dir() else 0
        return out

    def clear(self) -> None:
        def work(conn: sqlite3.Connection) -> None:
            conn.execute("DELETE FROM responses")
            conn.execute("DELETE FROM cards")

        self._run("clear", work, None)
