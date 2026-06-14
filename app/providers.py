"""Pluggable market-data providers.

Each provider knows how to talk to one upstream price source and normalize its
response into a list of `RawQuote` rows. The `MarketService` stays source-
agnostic: it picks a provider via `get_provider()` (driven by
`config.MARKET_PROVIDER`), owns the polling loop, and computes the UP/DOWN tick
indicators on top of whatever the provider returns.

Two providers ship today:

* `CoinGeckoProvider` — a single reference (mid) price per coin, with optional
  *synthetic* bid/ask derived from `config.SPREAD_BPS`. Broad coin universe,
  rich metadata (name, image, market cap, rank), prices in any FIAT.
* `BinanceProvider`   — real best bid/ask from the exchange order book. The
  coin universe is the top-N {FIAT}-equivalent pairs by 24h quote volume; no
  market-cap ranking or logos (it's an exchange, not an aggregator).

Adding a third source = one subclass + a branch in `get_provider()`.
"""
from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional

import httpx

from . import config

log = logging.getLogger("providers")

# An order-book side: best level first, each level [price, quantity].
Book = list[list[float]]


@dataclass
class RawQuote:
    """A normalized, source-agnostic quote for one coin."""
    id: str                              # stable key used by holdings/trading
    symbol: str
    name: str
    price: float                         # mid / last — used for valuation
    bid: float                           # best bid — users SELL here
    ask: float                           # best ask — users BUY here
    image: Optional[str] = None
    market_cap: Optional[float] = None
    rank: Optional[int] = None
    change_24h_pct: Optional[float] = None
    volume_24h: Optional[float] = None   # 24h traded volume (fiat)
    # Order-book depth (best level first). None = no real book (CoinGecko).
    bids: Optional[Book] = None          # descending price
    asks: Optional[Book] = None          # ascending price


class MarketProvider(ABC):
    """Strategy interface for a price source."""

    #: Short identifier surfaced in the API (`MarketSnapshot.source`).
    name: str = "provider"

    @abstractmethod
    def make_client(self) -> httpx.AsyncClient:
        """Build the httpx client (base URL + headers) for this source."""

    @abstractmethod
    async def fetch(self, client: httpx.AsyncClient) -> list[RawQuote]:
        """Fetch and normalize the current top-N coins. May raise httpx errors."""


# --------------------------------------------------------------------------- #
# CoinGecko
# --------------------------------------------------------------------------- #
class CoinGeckoProvider(MarketProvider):
    name = "coingecko"

    def make_client(self) -> httpx.AsyncClient:
        headers = {"accept": "application/json"}
        if config.COINGECKO_API_KEY:
            headers["x-cg-demo-api-key"] = config.COINGECKO_API_KEY
        return httpx.AsyncClient(
            base_url=config.COINGECKO_BASE,
            timeout=config.HTTP_TIMEOUT,
            headers=headers,
        )

    async def fetch(self, client: httpx.AsyncClient) -> list[RawQuote]:
        params = {
            "vs_currency": config.FIAT_CURRENCY.lower(),
            "order": "market_cap_desc",
            "per_page": config.TOP_N_COINS,
            "page": 1,
            "price_change_percentage": "24h",
            "sparkline": "false",
        }
        resp = await client.get("/coins/markets", params=params)
        resp.raise_for_status()
        data = resp.json()

        # Half-spread each side of the reference price (synthetic order book).
        half = config.SPREAD_BPS / 2.0 / 10_000.0
        quotes: list[RawQuote] = []
        for item in data:
            cid = item.get("id")
            price = item.get("current_price")
            if cid is None or price is None:
                continue
            quotes.append(RawQuote(
                id=cid,
                symbol=(item.get("symbol") or "").upper(),
                name=item.get("name") or cid,
                price=price,
                bid=round(price * (1.0 - half), 12),
                ask=round(price * (1.0 + half), 12),
                image=item.get("image"),
                market_cap=item.get("market_cap"),
                volume_24h=item.get("total_volume"),
                rank=item.get("market_cap_rank"),
                change_24h_pct=item.get("price_change_percentage_24h"),
            ))
        return quotes


# --------------------------------------------------------------------------- #
# Binance
# --------------------------------------------------------------------------- #
# Leveraged-token and stablecoin bases we never want in the tracked universe.
_LEVERAGED = ("UP", "DOWN", "BULL", "BEAR")
_STABLES = {"USDC", "FDUSD", "TUSD", "BUSD", "DAI", "EUR", "EURI", "USDP"}


class BinanceProvider(MarketProvider):
    name = "binance"

    def __init__(self) -> None:
        # Failover endpoints, all serving the same universe/ids. `_idx` is the
        # current working base (sticky: once one works we keep using it).
        self._bases = list(config.BINANCE_BASES) or [config.BINANCE_BASE]
        self._idx = 0

    def make_client(self) -> httpx.AsyncClient:
        # No base_url: `_get` builds absolute URLs so it can switch endpoints
        # mid-flight on failure without recreating the client.
        return httpx.AsyncClient(
            timeout=config.HTTP_TIMEOUT,
            headers={"accept": "application/json"},
        )

    async def _get(self, client: httpx.AsyncClient, path: str,
                   params: Optional[dict] = None) -> httpx.Response:
        """GET `path` with endpoint failover. Tries the current base first, then
        rotates through the rest on 5xx/451/connection errors (4xx are raised
        immediately — failover won't fix a bad request). A working endpoint
        becomes sticky for subsequent calls."""
        last_exc: Optional[Exception] = None
        n = len(self._bases)
        for off in range(n):
            i = (self._idx + off) % n
            base = self._bases[i]
            try:
                resp = await client.get(base + path, params=params)
                resp.raise_for_status()
                if i != self._idx:
                    log.warning("Binance endpoint failover -> %s", base)
                    self._idx = i
                return resp
            except httpx.HTTPStatusError as exc:
                last_exc = exc
                code = exc.response.status_code
                if code < 500 and code != 451:
                    raise  # client error (e.g. bad symbol) — don't waste failovers
            except httpx.HTTPError as exc:  # connection/timeout/etc.
                last_exc = exc
        assert last_exc is not None
        raise last_exc

    async def fetch(self, client: httpx.AsyncClient) -> list[RawQuote]:
        # One call returns last price, best bid/ask, 24h change and volume for
        # every symbol. We price against USDT (deepest markets) and convert to
        # FIAT using the {FIAT}USDT rate.
        resp = await self._get(client, "/api/v3/ticker/24hr")
        data = resp.json()

        fiat = config.FIAT_CURRENCY.upper()
        rate = 1.0  # USDT per 1 unit of FIAT (e.g. EURUSDT ~ 1.08)
        for d in data:
            if d.get("symbol") == f"{fiat}USDT":
                try:
                    rate = float(d["lastPrice"]) or 1.0
                except (TypeError, ValueError):
                    rate = 1.0
                break

        cands: list[tuple[float, dict, str]] = []
        for d in data:
            sym = d.get("symbol", "")
            if not sym.endswith("USDT"):
                continue
            base = sym[:-4]
            if base in _STABLES or any(tag in base for tag in _LEVERAGED):
                continue
            try:
                qv = float(d.get("quoteVolume") or 0.0)
            except (TypeError, ValueError):
                continue
            if qv <= 0:
                continue
            cands.append((qv, d, base))

        cands.sort(key=lambda x: x[0], reverse=True)
        top = cands[: config.TOP_N_COINS]

        # Fetch each selected pair's order book concurrently, but cap the fan-out
        # with a semaphore so a large TOP_N_COINS doesn't exhaust the HTTP pool.
        # A failed/missing book falls back to the ticker's top-of-book.
        sem = asyncio.Semaphore(config.DEPTH_CONCURRENCY)

        async def _bounded_depth(symbol: str) -> dict:
            async with sem:
                return await self._depth(client, symbol)

        books = await asyncio.gather(
            *(_bounded_depth(d["symbol"]) for _qv, d, _base in top),
            return_exceptions=True,
        )

        quotes: list[RawQuote] = []
        for rank, ((_qv, d, base), book) in enumerate(zip(top, books), start=1):
            try:
                last = float(d["lastPrice"])
                t_bid = float(d["bidPrice"])
                t_ask = float(d["askPrice"])
                chg = float(d.get("priceChangePercent") or 0.0)
            except (TypeError, ValueError, KeyError):
                continue

            if isinstance(book, dict):
                bids = self._levels(book.get("bids"), rate)
                asks = self._levels(book.get("asks"), rate)
            else:  # depth call failed → single top-of-book level from ticker
                bids = asks = None
            if not bids:
                bids = [[t_bid / rate, float(d.get("bidQty") or 0.0)]] if rate > 0 else None
            if not asks:
                asks = [[t_ask / rate, float(d.get("askQty") or 0.0)]] if rate > 0 else None

            bid = bids[0][0] if bids else (t_bid / rate if rate > 0 else t_bid)
            ask = asks[0][0] if asks else (t_ask / rate if rate > 0 else t_ask)
            price = last / rate if rate > 0 else last

            quotes.append(RawQuote(
                id=base.lower(),
                symbol=base,
                name=base,
                price=price,
                bid=bid,
                ask=ask,
                image=None,
                market_cap=None,
                volume_24h=(_qv / rate if rate > 0 else _qv),  # quoteVolume → fiat
                rank=rank,
                change_24h_pct=chg,
                bids=bids,
                asks=asks,
            ))
        return quotes

    async def _depth(self, client: httpx.AsyncClient, symbol: str) -> dict:
        resp = await self._get(
            client, "/api/v3/depth",
            params={"symbol": symbol, "limit": config.DEPTH_LEVELS},
        )
        return resp.json()

    @staticmethod
    def _levels(raw: Optional[list], rate: float) -> Optional[Book]:
        """Convert Binance [["price","qty"], ...] rows into FIAT-priced levels."""
        if not raw or rate <= 0:
            return None
        out: Book = []
        for row in raw:
            try:
                price = float(row[0]) / rate
                qty = float(row[1])
            except (TypeError, ValueError, IndexError):
                continue
            if qty > 0:
                out.append([price, qty])
        return out or None


# --------------------------------------------------------------------------- #
# Factory
# --------------------------------------------------------------------------- #
def get_provider() -> MarketProvider:
    name = config.MARKET_PROVIDER
    if name == "coingecko":
        return CoinGeckoProvider()
    if name == "binance":
        return BinanceProvider()
    raise ValueError(
        f"Unknown MARKET_PROVIDER '{name}'. Use 'coingecko' or 'binance'."
    )
