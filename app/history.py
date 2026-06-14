"""Per-user portfolio-value history.

A small JSON-backed time series, sampled on every market poll, so the overview
chart can plot how each portfolio's *total value* actually moved over time —
something we cannot reconstruct from trades alone (we don't store past prices).

Each user maps to a list of [timestamp, value] pairs, capped to the most recent
`HISTORY_MAX_POINTS`. Writes are guarded by an asyncio lock and flushed
atomically, mirroring the user store.
"""
from __future__ import annotations

import asyncio
import json
import logging

from . import config

log = logging.getLogger("history")

Sample = list  # [timestamp: float, value: float]


class ValueHistory:
    def __init__(self) -> None:
        self._series: dict[str, list[Sample]] = {}
        self._lock = asyncio.Lock()

    # ---- lifecycle -------------------------------------------------------- #
    def load(self) -> None:
        if config.HISTORY_FILE.exists():
            try:
                raw = json.loads(config.HISTORY_FILE.read_text(encoding="utf-8"))
                self._series = {
                    name: [[float(t), float(v)] for t, v in pts]
                    for name, pts in raw.items()
                }
                log.info("Loaded value history for %d users", len(self._series))
            except (ValueError, TypeError) as exc:
                log.error("Failed to parse %s: %s — starting empty",
                          config.HISTORY_FILE, exc)
                self._series = {}

    def _flush(self) -> None:
        tmp = config.HISTORY_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._series, default=str), encoding="utf-8")
        tmp.replace(config.HISTORY_FILE)

    # ---- write ------------------------------------------------------------ #
    async def record(self, ts: float, samples: dict[str, float]) -> None:
        """Append one value sample per user at time `ts`, then cap + flush."""
        async with self._lock:
            for name, value in samples.items():
                pts = self._series.setdefault(name, [])
                # Collapse duplicate timestamps (e.g. re-sample within one poll).
                if pts and abs(pts[-1][0] - ts) < 1e-6:
                    pts[-1][1] = round(value, 2)
                else:
                    pts.append([round(ts, 3), round(value, 2)])
                excess = len(pts) - config.HISTORY_MAX_POINTS
                if excess > 0:
                    del pts[:excess]
            self._flush()

    # ---- read ------------------------------------------------------------- #
    def series(self, username: str) -> list[Sample]:
        return [list(p) for p in self._series.get(username, [])]


# Module-level singleton.
history = ValueHistory()
