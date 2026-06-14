"""FastAPI application entry point.

Run with:  uvicorn app.main:app --reload
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import config
from .history import history
from .price_history import price_store
from .market import service as market
from .routers import api as api_router
from .routers import ui as ui_router
from .storage import store
from .trading import build_portfolio_view

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)
log = logging.getLogger("app")


async def _sample_portfolio_values() -> None:
    """Record every user's current total value — runs after each market poll."""
    snap = await market.snapshot()
    if snap.last_updated is None:
        return
    samples = {u.username: round(build_portfolio_view(u).total_value, 2)
               for u in store.all()}
    if samples:
        await history.record(snap.last_updated, samples)


async def _sample_prices() -> None:
    """Record every tracked coin's full snapshot — runs after each market poll."""
    snap = await market.snapshot()
    if snap.last_updated is None:
        return
    price_store.record(snap.last_updated, snap.coins)


@asynccontextmanager
async def lifespan(app: FastAPI):
    store.load()                 # load/seed users (sync)
    history.load()               # load prior value samples (sync)
    price_store.load()           # open price-history DB (sync)
    market.add_listener(_sample_portfolio_values)  # sample portfolio value on every poll
    market.add_listener(_sample_prices)            # sample coin prices on every poll
    await market.start()         # initial fetch + background poller (samples once)
    log.info(
        "Crypto market app ready | currency=%s | tracking top %d | poll=%ds",
        config.FIAT_CURRENCY, config.TOP_N_COINS, config.POLL_INTERVAL_SECONDS,
    )
    try:
        yield
    finally:
        await market.stop()
        price_store.close()


app = FastAPI(
    title="Crypto Market",
    description="Live crypto prices with per-user portfolios and spot trading. "
                "Every UI action is also a REST endpoint under /api.",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(api_router.router)
app.include_router(ui_router.router)
app.mount("/static", StaticFiles(directory=str(config.BASE_DIR / "static")), name="static")


@app.get("/health", tags=["meta"])
async def health() -> dict:
    snap = await market.snapshot()
    return {
        "status": "ok",
        "coins_tracked": len(snap.coins),
        "last_updated": snap.last_updated_iso,
        "stale": snap.stale,
        "users": len(store.all()),
    }
