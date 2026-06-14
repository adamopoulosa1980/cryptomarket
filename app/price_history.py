"""Per-coin market-snapshot history, backed by SQLite.

Sampled on every market poll (one row per tracked coin) to power the
`/coin/{id}` price chart with trade markers — and to retain the *full* per-coin
data over time (bid/ask, market cap, 24h volume, rank, and the order book).

SQLite is the right fit for this high-volume, append-heavy time series: O(1)
inserts via `executemany`, fast single-coin reads through the `(coin_id, ts)`
index, and no full-file rewrites (unlike the small JSON-backed user/value
stores). Scalar fields are columns (queryable/chartable directly); the order
book is a JSON blob (`PRICE_STORE_BOOK`).

Retention: trimmed to the most recent `PRICE_HISTORY_MAX_POINTS` per coin every
`PRICE_PRUNE_EVERY` polls (a window-function DELETE), so the DB stays bounded.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from typing import Optional

from . import config

log = logging.getLogger("price_history")

_COLUMNS = ("coin_id", "ts", "price", "bid", "ask",
           "market_cap", "volume_24h", "change_24h_pct", "rank", "book")


class PriceStore:
    def __init__(self) -> None:
        self._conn: Optional[sqlite3.Connection] = None
        self._since_prune = 0

    # ---- lifecycle -------------------------------------------------------- #
    def load(self) -> None:
        """Open the DB and ensure schema. Safe to call once at startup."""
        self._conn = sqlite3.connect(
            str(config.PRICE_DB_FILE), check_same_thread=False
        )
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS snapshots ("
            "  coin_id TEXT NOT NULL, ts REAL NOT NULL, price REAL NOT NULL,"
            "  bid REAL, ask REAL, market_cap REAL, volume_24h REAL,"
            "  change_24h_pct REAL, rank INTEGER, book TEXT)"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_snap_coin_ts ON snapshots(coin_id, ts)"
        )
        self._conn.commit()
        n = self._conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
        log.info("Price DB ready (%d rows) at %s", n, config.PRICE_DB_FILE)

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.commit()
                self._conn.close()
            finally:
                self._conn = None

    # ---- write ------------------------------------------------------------ #
    def record(self, ts: float, coins: list) -> None:
        """Insert one full snapshot row per coin for this poll. `coins` is the
        list of Coin models from the current market snapshot."""
        if self._conn is None or not coins:
            return
        ts = round(ts, 3)
        keep_book = config.PRICE_STORE_BOOK
        rows = []
        for c in coins:
            if c.price is None:
                continue
            book = json.dumps({"bids": c.bids, "asks": c.asks}) if keep_book else None
            rows.append((c.id, ts, c.price, c.bid, c.ask, c.market_cap,
                         c.volume_24h, c.change_24h_pct, c.rank, book))
        if not rows:
            return
        try:
            self._conn.executemany(
                f"INSERT INTO snapshots({','.join(_COLUMNS)}) "
                f"VALUES ({','.join('?' * len(_COLUMNS))})", rows
            )
            self._conn.commit()
        except sqlite3.Error as exc:
            log.error("Snapshot insert failed: %s", exc)
            return
        self._since_prune += 1
        if self._since_prune >= config.PRICE_PRUNE_EVERY:
            self.prune()

    def prune(self) -> None:
        """Keep only the most recent N rows per coin."""
        self._since_prune = 0
        if self._conn is None:
            return
        try:
            self._conn.execute(
                "DELETE FROM snapshots WHERE rowid IN ("
                "  SELECT rowid FROM ("
                "    SELECT rowid, ROW_NUMBER() OVER "
                "      (PARTITION BY coin_id ORDER BY ts DESC) AS rn FROM snapshots"
                "  ) WHERE rn > ?)",
                (config.PRICE_HISTORY_MAX_POINTS,),
            )
            self._conn.commit()
        except sqlite3.Error as exc:
            log.error("Snapshot prune failed: %s", exc)

    # ---- read ------------------------------------------------------------- #
    def series(self, coin_id: str, limit: Optional[int] = None) -> list[list[float]]:
        """[[ts, price], …] for a coin, oldest→newest (capped to `limit`). Light
        query for the price line — does not parse the order-book blob."""
        if self._conn is None:
            return []
        lim = limit or config.PRICE_HISTORY_MAX_POINTS
        rows = self._conn.execute(
            "SELECT ts, price FROM ("
            "  SELECT ts, price FROM snapshots WHERE coin_id=? ORDER BY ts DESC LIMIT ?"
            ") ORDER BY ts ASC",
            (coin_id, lim),
        ).fetchall()
        return [[float(t), float(p)] for t, p in rows]

    def snapshot_at(self, coin_id: str, ts: float) -> Optional[dict]:
        """Full retained snapshot for a coin at (or nearest before) `ts`."""
        if self._conn is None:
            return None
        row = self._conn.execute(
            "SELECT " + ",".join(_COLUMNS) + " FROM snapshots "
            "WHERE coin_id=? AND ts<=? ORDER BY ts DESC LIMIT 1",
            (coin_id, ts),
        ).fetchone()
        if row is None:
            return None
        d = dict(zip(_COLUMNS, row))
        if d.get("book"):
            try:
                d["book"] = json.loads(d["book"])
            except (ValueError, TypeError):
                d["book"] = None
        return d


# Module-level singleton.
price_store = PriceStore()
