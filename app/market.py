"""Market data service.

Polls a real crypto price API (CoinGecko) in the background at the configured
interval, keeps an in-memory snapshot, and computes UP/DOWN indicators:

* `change_24h_pct` / `direction_24h` — the 24h move reported by the API.
* `tick` — whether the price rose or fell since the *previous* poll.

The service degrades gracefully: if a fetch fails it keeps serving the last
good snapshot and marks it `stale=True`.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

import httpx

from . import config
from .models import Coin, MarketSnapshot
from .providers import MarketProvider, get_provider

log = logging.getLogger("market")


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


class MarketService:
    def __init__(self) -> None:
        self._coins: list[Coin] = []
        self._prev_prices: dict[str, float] = {}
        self._last_updated: Optional[float] = None
        self._stale: bool = False
        self._lock = asyncio.Lock()
        self._task: Optional[asyncio.Task] = None
        self._client: Optional[httpx.AsyncClient] = None
        self._provider: MarketProvider = get_provider()
        self._loop = asyncio.get_event_loop
        # Coroutines invoked after every successful price update (e.g. the
        # portfolio-value sampler). Kept decoupled to avoid import cycles.
        self._listeners: list[Callable[[], Awaitable[None]]] = []

    def add_listener(self, cb: Callable[[], Awaitable[None]]) -> None:
        self._listeners.append(cb)

    async def _notify(self) -> None:
        for cb in self._listeners:
            try:
                await cb()
            except Exception:  # noqa: BLE001 - a listener must not break polling
                log.exception("Market update listener failed")

    # ---- lifecycle -------------------------------------------------------- #
    async def start(self) -> None:
        self._client = self._provider.make_client()
        log.info("Market provider: %s", self._provider.name)
        # Fetch once synchronously so the first page render has data.
        await self._fetch_once()
        self._task = asyncio.create_task(self._poll_loop(), name="market-poller")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        if self._client:
            await self._client.aclose()

    # ---- polling ---------------------------------------------------------- #
    async def _poll_loop(self) -> None:
        while True:
            await asyncio.sleep(config.POLL_INTERVAL_SECONDS)
            try:
                await self._fetch_once()
            except Exception:  # noqa: BLE001 - keep the loop alive no matter what
                log.exception("Unexpected error in market poll loop")

    async def _fetch_once(self) -> None:
        assert self._client is not None
        try:
            quotes = await self._provider.fetch(self._client)
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("Market fetch failed: %s", exc)
            async with self._lock:
                self._stale = self._last_updated is not None
            return

        coins: list[Coin] = []
        new_prices: dict[str, float] = {}
        for q in quotes:
            new_prices[q.id] = q.price
            prev = self._prev_prices.get(q.id)
            if prev is None or q.price == prev:
                tick = "flat"
            elif q.price > prev:
                tick = "up"
            else:
                tick = "down"
            ch = q.change_24h_pct
            if ch is None:
                direction = "flat"
            elif ch > 0:
                direction = "up"
            elif ch < 0:
                direction = "down"
            else:
                direction = "flat"
            coins.append(
                Coin(
                    id=q.id,
                    symbol=q.symbol,
                    name=q.name,
                    image=q.image,
                    price=q.price,
                    bid=q.bid,
                    ask=q.ask,
                    bids=q.bids,
                    asks=q.asks,
                    market_cap=q.market_cap,
                    volume_24h=q.volume_24h,
                    rank=q.rank,
                    change_24h_pct=ch,
                    direction_24h=direction,
                    tick=tick,
                )
            )

        async with self._lock:
            self._coins = coins
            self._prev_prices = new_prices
            self._last_updated = _now()
            self._stale = False
        log.info("Market updated: %d coins", len(coins))
        # Fire listeners outside the lock (they may take the store lock, etc.).
        await self._notify()

    # ---- accessors -------------------------------------------------------- #
    async def snapshot(self) -> MarketSnapshot:
        async with self._lock:
            return MarketSnapshot(
                currency=config.FIAT_CURRENCY,
                coins=list(self._coins),
                last_updated=self._last_updated,
                last_updated_iso=_iso(self._last_updated) if self._last_updated else None,
                poll_interval_seconds=config.POLL_INTERVAL_SECONDS,
                source=self._provider.name,
                fee_bps=config.FEE_BPS,
                spread_bps=config.SPREAD_BPS,
                stale=self._stale,
            )

    def price_of(self, coin_id: str) -> Optional[float]:
        """Latest mid/last price for a coin (used for portfolio valuation)."""
        for c in self._coins:
            if c.id == coin_id:
                return c.price
        return None

    def execution_price(self, coin_id: str, side: str) -> Optional[float]:
        """Tradeable price for a side: ask on BUY, bid on SELL.

        Falls back to the mid price if the provider didn't supply a book side.
        """
        c = self.coin(coin_id)
        if c is None:
            return None
        if side.upper() == "BUY":
            return c.ask if c.ask is not None else c.price
        return c.bid if c.bid is not None else c.price

    def book(self, coin_id: str, side: str) -> Optional[list[list[float]]]:
        """Order-book side to fill against: asks on BUY, bids on SELL.

        Returns None when the active provider has no real book (CoinGecko) —
        the trading engine then falls back to a single-price fill.
        """
        c = self.coin(coin_id)
        if c is None:
            return None
        return c.asks if side.upper() == "BUY" else c.bids

    def coin(self, coin_id: str) -> Optional[Coin]:
        for c in self._coins:
            if c.id == coin_id:
                return c
        return None


def _now() -> float:
    return datetime.now(tz=timezone.utc).timestamp()


# Module-level singleton.
service = MarketService()
