"""Local SQLite cache: upstream answers, the cards built from them, and how the calls went.

What it is for (docs/design.md, 缓存):

- Save quota and time. A query repeated within its adapter's `cache_ttl_s` is
  answered from here without calling the upstream.
- Fall back when an upstream fails. An older answer, up to RESPONSE_MAX_AGE,
  is shown instead of nothing; the failure is still reported and the answer is
  marked with when it was fetched.
- Keep cards, so get_card opens a card from an earlier session.
- Remember for a day how each call went, so that list_upstreams can say how an
  upstream has been doing, a failure can say whether it is the first, and a search
  does not wait for an upstream that keeps failing (adapters/base.py, resting).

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

import hashlib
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
from .schema import Card, SourceCheck, Status, UpstreamState, UpstreamStatus

log = logging.getLogger(__name__)

FORMAT = 1  # stored as PRAGMA user_version; a file in another format is emptied and rebuilt
RESPONSE_MAX_AGE = timedelta(days=30)  # how long an expired answer stays as a fallback
CARD_MAX_AGE = timedelta(days=180)
CALL_MAX_AGE = timedelta(days=1)  # older calls say little about how an upstream is doing now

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
CREATE TABLE IF NOT EXISTS checks (
    card_id    TEXT NOT NULL,
    statement  TEXT NOT NULL,
    status     TEXT NOT NULL,
    source_check TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    PRIMARY KEY (card_id, statement)
);
CREATE TABLE IF NOT EXISTS calls (
    upstream   TEXT NOT NULL,
    state      TEXT NOT NULL,
    latency_ms INTEGER,
    quota_remaining INTEGER,
    called_at  TEXT NOT NULL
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


def _statement_key(card: Card) -> str:
    normalized = " ".join(card.statement_latex.split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def _stamp(moment: datetime) -> str:
    """UTC with a fixed width, so stored times compare correctly as text."""
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


@dataclass(frozen=True)
class CachedResponse:
    response: HttpResponse  # fetched_at is when the upstream gave this answer
    fresh: bool  # within the adapter's cache_ttl_s; otherwise only a fallback


@dataclass(frozen=True)
class Call:
    """How one request to an upstream went."""

    state: UpstreamState
    latency_ms: int | None
    quota_remaining: int | None
    called_at: datetime


class Cache:
    def __init__(self, path: Path, now: Callable[[], datetime] | None = None) -> None:
        self.path = path
        self.now = now or (lambda: datetime.now(UTC))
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
            conn.executescript(
                "DROP TABLE IF EXISTS responses; DROP TABLE IF EXISTS cards; DROP TABLE IF EXISTS checks;"
                "DROP TABLE IF EXISTS calls;"
            )
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(_TABLES)
        conn.execute(f"PRAGMA user_version = {FORMAT}")
        now = self.now()
        conn.execute("DELETE FROM responses WHERE fetched_at < ?", (_stamp(now - RESPONSE_MAX_AGE),))
        conn.execute("DELETE FROM cards WHERE stored_at < ?", (_stamp(now - CARD_MAX_AGE),))
        conn.execute("DELETE FROM checks WHERE checked_at < ?", (_stamp(now - CARD_MAX_AGE),))
        conn.execute("DELETE FROM calls WHERE called_at < ?", (_stamp(now - CALL_MAX_AGE),))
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
            age = self.now() - fetched_at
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
        stored_at = _stamp(self.now())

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
            if row is None or self.now() - datetime.fromisoformat(row[1]) > CARD_MAX_AGE:
                return None
            try:
                return Card.model_validate_json(row[0])
            except ValidationError:  # stored under an older card format
                return None

        return self._run("read", work, None)

    # --- source checks -----------------------------------------------------
    # Kept apart from cards so a later search, which builds its cards afresh, still
    # shows what was checked. Keyed by the statement too: a check says nothing about
    # a statement the upstream has since changed.

    def put_check(self, card: Card) -> None:
        check = card.verification.source_check
        if check is None:
            return

        def work(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT OR REPLACE INTO checks VALUES (?, ?, ?, ?, ?)",
                (
                    card.card_id,
                    _statement_key(card),
                    card.verification.source.value,
                    check.model_dump_json(),
                    _stamp(check.checked_at),
                ),
            )

        self._run("write", work, None)

    def get_checks(self, cards: list[Card]) -> dict[str, tuple[Status, SourceCheck]]:
        """Stored checks of these cards, by card_id, where the statement is unchanged."""
        if not cards:
            return {}
        keys = {(c.card_id, _statement_key(c)) for c in cards}

        def work(conn: sqlite3.Connection) -> dict[str, tuple[Status, SourceCheck]]:
            marks = ",".join("?" * len(keys))
            rows = conn.execute(
                f"SELECT card_id, statement, status, source_check FROM checks WHERE card_id IN ({marks})",
                [card_id for card_id, _ in keys],
            ).fetchall()
            out = {}
            for card_id, statement, status, check in rows:
                if (card_id, statement) not in keys:
                    continue
                try:
                    out[card_id] = (Status(status), SourceCheck.model_validate_json(check))
                except (ValidationError, ValueError):  # stored under an older format
                    continue
            return out

        return self._run("read", work, {})

    # --- calls -------------------------------------------------------------

    def put_call(self, status: UpstreamStatus) -> None:
        """Remember how a request that was sent just now went. Not for answers from the cache."""
        called_at = _stamp(self.now())

        def work(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT INTO calls VALUES (?, ?, ?, ?, ?)",
                (status.upstream, status.state.value, status.latency_ms, status.quota_remaining, called_at),
            )

        self._run("write", work, None)

    def get_calls(self, upstream: str) -> list[Call]:
        """The upstream's calls within CALL_MAX_AGE, newest first."""
        since = _stamp(self.now() - CALL_MAX_AGE)

        def work(conn: sqlite3.Connection) -> list[Call]:
            rows = conn.execute(
                "SELECT state, latency_ms, quota_remaining, called_at FROM calls "
                "WHERE upstream = ? AND called_at >= ? ORDER BY called_at DESC, rowid DESC",
                (upstream, since),
            )
            return [
                Call(UpstreamState(state), latency_ms, quota, datetime.fromisoformat(called_at))
                for state, latency_ms, quota, called_at in rows
            ]

        return self._run("read", work, [])

    # --- maintenance -------------------------------------------------------

    def stats(self) -> dict[str, Any]:
        def work(conn: sqlite3.Connection) -> dict[str, Any]:
            per_upstream = dict(
                conn.execute("SELECT upstream, COUNT(*) FROM responses GROUP BY upstream ORDER BY upstream")
            )
            cards = conn.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
            checks = conn.execute("SELECT COUNT(*) FROM checks").fetchone()[0]
            calls = conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
            return {"responses": per_upstream, "cards": cards, "checks": checks, "calls": calls}

        out: dict[str, Any] = self._run("read", work, {"responses": {}, "cards": 0, "checks": 0, "calls": 0})
        out["path"] = str(self.path)
        out["bytes"] = sum(
            p.stat().st_size for p in self.path.parent.glob(self.path.name + "*") if p.is_file()
        ) if self.path.parent.is_dir() else 0
        return out

    def clear(self) -> None:
        def work(conn: sqlite3.Connection) -> None:
            conn.execute("DELETE FROM responses")
            conn.execute("DELETE FROM cards")
            conn.execute("DELETE FROM checks")
            conn.execute("DELETE FROM calls")

        self._run("clear", work, None)
