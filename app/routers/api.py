"""REST API — every UI action is available here too.

Endpoints
---------
GET    /api/market                         live prices + UP/DOWN + poll time
GET    /api/market/{coin_id}               single coin
GET    /api/users                          list users (summary)
POST   /api/users                          create user {username, initial_balance?}
GET    /api/users/{username}               full user record
GET    /api/users/{username}/portfolio     valued portfolio (P&L)
GET    /api/users/{username}/transactions  trade history
POST   /api/users/{username}/buy           {coin_id, quantity?|amount?}
POST   /api/users/{username}/sell          {coin_id, quantity?|amount?}
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from .. import config
from ..history import history
from ..price_history import price_store
from ..market import service as market
from ..models import (
    Coin,
    CreateUserRequest,
    MarketSnapshot,
    OrderRequest,
    OrderResult,
    OverviewResponse,
    PortfolioValue,
    PortfolioView,
    Transaction,
    User,
)
from ..storage import store
from ..trading import (
    TradingError,
    build_portfolio_view,
    build_value_series,
    execute_order,
)

router = APIRouter(prefix="/api", tags=["api"])


# ---- market ----------------------------------------------------------------#
@router.get("/market", response_model=MarketSnapshot)
async def get_market() -> MarketSnapshot:
    return await market.snapshot()


@router.get("/market/{coin_id}", response_model=Coin)
async def get_coin(coin_id: str) -> Coin:
    coin = market.coin(coin_id)
    if coin is None:
        raise HTTPException(404, f"Coin '{coin_id}' not tracked")
    return coin


@router.get("/market/{coin_id}/depth")
async def get_depth(coin_id: str) -> dict:
    """Order-book depth for a coin: price levels with quantities per side, so a
    client can compute the average fill price / slippage of a given order size
    before sending it. `bids`/`asks` are null when the provider has no real
    book (CoinGecko) — orders then fill at a single price (`bid`/`ask`)."""
    coin = market.coin(coin_id)
    if coin is None:
        raise HTTPException(404, f"Coin '{coin_id}' not tracked")
    return {
        "coin_id": coin.id,
        "symbol": coin.symbol,
        "bid": coin.bid,
        "ask": coin.ask,
        "bids": coin.bids,
        "asks": coin.asks,
        "has_book": coin.bids is not None or coin.asks is not None,
    }


@router.get("/market/{coin_id}/history")
async def get_coin_history(coin_id: str) -> dict:
    """Per-coin price line (sampled each poll) plus every user's BUY/SELL on that
    coin, positioned at their executed price. Powers the /coin/{id} chart.
    Additive — does not touch the existing market/trading endpoints."""
    coin = market.coin(coin_id)
    symbol = coin.symbol if coin else None
    markers = []
    for u in store.all():
        for t in u.transactions:
            if t.coin_id != coin_id:
                continue
            symbol = symbol or t.symbol
            markers.append({
                "timestamp": t.timestamp,
                "timestamp_iso": t.timestamp_iso,
                "type": t.type,
                "username": u.username,
                "quantity": t.quantity,
                "price": t.price,
                "total": t.total,
                "fee": t.fee,
                "slippage": t.slippage,
                "reasoning": t.reasoning,
            })
    markers.sort(key=lambda m: m["timestamp"])
    return {
        "coin_id": coin_id,
        "symbol": symbol or coin_id.upper(),
        "currency": config.FIAT_CURRENCY,
        "current_price": coin.price if coin else None,
        "tracked": coin is not None,
        "points": price_store.series(coin_id),
        "markers": markers,
    }


@router.get("/config")
async def get_config() -> dict:
    """Trading/execution parameters, so clients (incl. the bot) can price a
    trade before sending it: which provider, the bid/ask spread and the fee."""
    return {
        "fiat_currency": config.FIAT_CURRENCY,
        "provider": config.MARKET_PROVIDER,
        "fee_bps": config.FEE_BPS,
        "spread_bps": config.SPREAD_BPS,
        "depth_levels": config.DEPTH_LEVELS,
        "poll_interval_seconds": config.POLL_INTERVAL_SECONDS,
        "top_n_coins": config.TOP_N_COINS,
    }


# ---- overview --------------------------------------------------------------#
@router.get("/overview", response_model=OverviewResponse)
async def get_overview() -> OverviewResponse:
    """All users' equity curves (normalized) plus combined valuation."""
    snap = await market.snapshot()
    series = []
    combined_value = combined_invested = combined_pnl = combined_realized = 0.0
    combined_return = combined_start = 0.0
    for u in store.all():
        s = build_value_series(u, history.series(u.username))
        series.append(s)
        pv = build_portfolio_view(u)
        combined_value += pv.total_value
        combined_invested += pv.invested
        combined_pnl += pv.total_pnl
        combined_realized += pv.realized_pnl
        combined_return += s.total_return
        combined_start += s.start_value
    series.sort(key=lambda s: s.current_value, reverse=True)
    return OverviewResponse(
        fiat_currency=config.FIAT_CURRENCY,
        generated_at=snap.last_updated_iso or "",
        users=series,
        combined_value=round(combined_value, 2),
        combined_invested=round(combined_invested, 2),
        combined_pnl=round(combined_pnl, 2),
        combined_pnl_pct=round(combined_pnl / combined_invested * 100, 4) if combined_invested > 0 else 0.0,
        combined_realized=round(combined_realized, 2),
        combined_lifetime_pnl=round(combined_pnl + combined_realized, 2),
        combined_starting_capital=round(combined_value - (combined_pnl + combined_realized), 2),
        combined_total_return=round(combined_return, 2),
        combined_total_return_pct=round(combined_return / combined_start * 100, 4) if combined_start > 0 else 0.0,
        priced_at=snap.last_updated_iso,
        stale=snap.stale,
    )


# ---- users -----------------------------------------------------------------#
@router.get("/users")
async def list_users() -> list[dict]:
    out = []
    for u in store.all():
        pv = build_portfolio_view(u)
        out.append({
            "username": u.username,
            "fiat_currency": u.fiat_currency,
            "fiat_balance": round(u.fiat_balance, 2),
            "crypto_value": round(pv.crypto_value, 2),
            "total_value": round(pv.total_value, 2),
            "total_pnl": round(pv.total_pnl, 2),
            "holdings_count": len(u.holdings),
        })
    return out


@router.post("/users", response_model=User, status_code=201)
async def create_user(req: CreateUserRequest) -> User:
    try:
        return await store.create(req.username.strip(), req.initial_balance)
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.get("/users/{username}", response_model=User)
async def get_user(username: str) -> User:
    user = store.get(username)
    if user is None:
        raise HTTPException(404, f"User '{username}' not found")
    return user


@router.get("/users/{username}/portfolio", response_model=PortfolioView)
async def get_portfolio(username: str) -> PortfolioView:
    user = store.get(username)
    if user is None:
        raise HTTPException(404, f"User '{username}' not found")
    return build_portfolio_view(user)


@router.get("/users/{username}/value", response_model=PortfolioValue)
async def get_portfolio_value(username: str) -> PortfolioValue:
    """Current total value of the user's portfolio (cash + crypto at spot)."""
    user = store.get(username)
    if user is None:
        raise HTTPException(404, f"User '{username}' not found")
    pv = build_portfolio_view(user)
    snap = await market.snapshot()
    return PortfolioValue(
        username=pv.username,
        fiat_currency=pv.fiat_currency,
        fiat_balance=round(pv.fiat_balance, 2),
        crypto_value=round(pv.crypto_value, 2),
        total_value=round(pv.total_value, 2),
        total_pnl=round(pv.total_pnl, 2),
        total_pnl_pct=round(pv.total_pnl_pct, 4),
        priced_at=snap.last_updated_iso,
        stale=snap.stale,
    )


@router.get("/users/{username}/transactions", response_model=list[Transaction])
async def get_transactions(username: str) -> list[Transaction]:
    user = store.get(username)
    if user is None:
        raise HTTPException(404, f"User '{username}' not found")
    return list(reversed(user.transactions))


# ---- trading ---------------------------------------------------------------#
@router.post("/users/{username}/buy", response_model=OrderResult)
async def buy(username: str, order: OrderRequest) -> OrderResult:
    return await _order(username, "BUY", order)


@router.post("/users/{username}/sell", response_model=OrderResult)
async def sell(username: str, order: OrderRequest) -> OrderResult:
    return await _order(username, "SELL", order)


async def _order(username: str, side: str, order: OrderRequest) -> OrderResult:
    if not store.exists(username):
        raise HTTPException(404, f"User '{username}' not found")
    try:
        return await execute_order(username, side, order.coin_id, order.amount,
                                   order.quantity, order.reasoning)
    except TradingError as exc:
        raise HTTPException(400, str(exc))
