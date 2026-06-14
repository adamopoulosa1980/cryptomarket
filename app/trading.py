"""Trading engine: buy/sell at the current spot price.

Operations are atomic per user: we take the store lock, mutate the in-memory
User, then flush to disk. Spot prices come from the live MarketService.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from . import config
from .market import service as market
from .models import (
    Holding,
    HoldingView,
    OrderResult,
    PortfolioView,
    Transaction,
    User,
    UserSeries,
    ValuePoint,
)
from .storage import store

# Round quantities/money to avoid float dust in the UI / stored data.
QTY_DP = 12
MONEY_DP = 8


class TradingError(Exception):
    """Raised for business-rule violations (insufficient funds, etc.)."""


def _now() -> tuple[float, str]:
    ts = datetime.now(tz=timezone.utc).timestamp()
    return ts, _iso(ts)


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


def _resolve_quantity(amount: Optional[float], quantity: Optional[float], price: float) -> float:
    if (quantity is None) == (amount is None):
        raise TradingError("Provide exactly one of 'quantity' or 'amount'.")
    if quantity is not None:
        return round(quantity, QTY_DP)
    return round(amount / price, QTY_DP)


def _walk_book(
    levels: list[list[float]],
    *,
    target_qty: Optional[float] = None,
    target_notional: Optional[float] = None,
    max_qty: Optional[float] = None,
) -> tuple[float, float]:
    """Consume an order-book side level-by-level (best first) and return the
    (filled_quantity, notional) actually executed.

    Stops at whichever limit is hit first: the requested quantity, the requested
    fiat notional, the holdings cap (`max_qty`), or simply running out of book
    depth. The shortfall vs the request is a *partial fill*.
    """
    EPS = 1e-15
    filled = 0.0
    notional = 0.0
    for price, avail in levels:
        price = float(price)
        avail = float(avail)
        if price <= 0 or avail <= 0:
            continue
        take = avail
        if target_qty is not None:
            take = min(take, target_qty - filled)
        if max_qty is not None:
            take = min(take, max_qty - filled)
        if target_notional is not None:
            take = min(take, (target_notional - notional) / price)
        if take <= EPS:
            break
        filled += take
        notional += take * price
        if target_qty is not None and filled >= target_qty - EPS:
            break
        if max_qty is not None and filled >= max_qty - EPS:
            break
        if target_notional is not None and notional >= target_notional - EPS:
            break
    return filled, notional


async def execute_order(username: str, side: str, coin_id: str,
                        amount: Optional[float], quantity: Optional[float],
                        reasoning: Optional[str] = None) -> OrderResult:
    side = side.upper()
    if side not in ("BUY", "SELL"):
        raise TradingError(f"Unknown side '{side}'")

    coin = market.coin(coin_id)
    # BUY lifts the asks, SELL hits the bids. With a real book we walk it; the
    # best-level price is the reference for slippage.
    book = market.book(coin_id, side)
    best_price = market.execution_price(coin_id, side)
    if coin is None or best_price is None or best_price <= 0:
        raise TradingError(f"No live price available for coin '{coin_id}'.")
    if (quantity is None) == (amount is None):
        raise TradingError("Provide exactly one of 'quantity' or 'amount'.")
    symbol = coin.symbol
    fee_rate = config.FEE_BPS / 10_000.0

    async with store.lock:
        user = store.get(username)
        if user is None:
            raise TradingError(f"User '{username}' not found.")

        # Holdings cap for a SELL — you can never sell more than you own.
        held = 0.0
        if side == "SELL":
            h = user.holdings.get(coin_id)
            held = h.quantity if h else 0.0
            if held <= 1e-12:
                raise TradingError(f"Insufficient holdings: you own 0 {symbol}.")

        # ---- resolve the fill (depth-aware, or flat fallback) --------------- #
        if book:
            max_qty = held if side == "SELL" else None
            filled, notional = _walk_book(
                book,
                target_qty=round(quantity, QTY_DP) if quantity is not None else None,
                target_notional=amount,
                max_qty=max_qty,
            )
        else:
            # No real book (CoinGecko): single-price fill at the best price.
            req = _resolve_quantity(amount, quantity, best_price)
            if side == "SELL":
                req = min(req, held)
            filled, notional = req, req * best_price

        filled = round(filled, QTY_DP)
        notional = round(notional, MONEY_DP)
        if filled <= 0 or notional <= 0:
            raise TradingError("Order resolves to zero — no liquidity available.")

        avg_price = round(notional / filled, QTY_DP)
        fee = round(notional * fee_rate, MONEY_DP)
        # Slippage: extra paid (BUY) / shortfall received (SELL) vs the best price.
        slippage = round(abs(avg_price - best_price) * filled, MONEY_DP)
        # Did we fall short of an explicit quantity request?
        partial = quantity is not None and filled + 1e-9 < round(quantity, QTY_DP)

        if side == "BUY":
            # You pay the notional plus the fee; the fee is capitalized into the
            # cost basis so P&L reflects the true break-even price.
            cash_out = round(notional + fee, MONEY_DP)
            if cash_out > user.fiat_balance + 1e-9:
                raise TradingError(
                    f"Insufficient funds: need {cash_out:.2f} {user.fiat_currency} "
                    f"({notional:.2f} + {fee:.2f} fee), have {user.fiat_balance:.2f}."
                )
            user.fiat_balance = round(user.fiat_balance - cash_out, MONEY_DP)
            h = user.holdings.get(coin_id) or Holding(coin_id=coin_id, symbol=symbol)
            h.quantity = round(h.quantity + filled, QTY_DP)
            h.cost_basis = round(h.cost_basis + cash_out, MONEY_DP)
            h.symbol = symbol
            user.holdings[coin_id] = h
        else:  # SELL
            h = user.holdings[coin_id]
            # Reduce cost basis proportionally to the fraction sold.
            frac = filled / h.quantity if h.quantity > 0 else 0.0
            released_cost = round(h.cost_basis * frac, MONEY_DP)
            h.quantity = round(h.quantity - filled, QTY_DP)
            h.cost_basis = round(h.cost_basis - released_cost, MONEY_DP)
            # You receive the notional minus the fee.
            proceeds = round(notional - fee, MONEY_DP)
            user.fiat_balance = round(user.fiat_balance + proceeds, MONEY_DP)
            if h.quantity <= 1e-12:
                user.holdings.pop(coin_id, None)
            else:
                user.holdings[coin_id] = h

        ts, ts_iso = _now()
        txn = Transaction(
            id=uuid.uuid4().hex[:12],
            type=side,
            coin_id=coin_id,
            symbol=symbol,
            quantity=filled,
            price=avg_price,
            total=notional,
            fee=fee,
            slippage=slippage,
            reasoning=(reasoning.strip() or None) if reasoning else None,
            timestamp=ts,
            timestamp_iso=ts_iso,
        )
        user.transactions.append(txn)
        store._users[username] = user  # noqa: SLF001 - within the same lock
        store._flush()                 # noqa: SLF001

    return OrderResult(
        ok=True, type=side, coin_id=coin_id, symbol=symbol,
        quantity=filled,
        requested_quantity=round(quantity, QTY_DP) if quantity is not None else None,
        partial=partial,
        price=avg_price, total=notional, fee=fee, slippage=slippage,
        fiat_balance=user.fiat_balance, transaction_id=txn.id,
    )


def realized_pnl(user: User) -> float:
    """Total realized P&L from closed round-trips, replaying transactions with
    the same average-cost accounting the engine uses (BUY fees capitalized into
    cost basis; SELL proceeds net of fee). Independent of current holdings."""
    qty: dict[str, float] = {}
    cost: dict[str, float] = {}
    realized = 0.0
    for t in sorted(user.transactions, key=lambda x: x.timestamp):
        c = t.coin_id
        if t.type == "BUY":
            qty[c] = qty.get(c, 0.0) + t.quantity
            cost[c] = cost.get(c, 0.0) + t.total + t.fee
        else:  # SELL
            q = qty.get(c, 0.0)
            cb = cost.get(c, 0.0)
            frac = t.quantity / q if q > 0 else 0.0
            released = cb * frac
            realized += (t.total - t.fee) - released
            qty[c] = q - t.quantity
            cost[c] = cb - released
    return round(realized, 2)


def build_portfolio_view(user: User) -> PortfolioView:
    holdings: list[HoldingView] = []
    crypto_value = 0.0
    invested = 0.0
    for h in user.holdings.values():
        cur = market.price_of(h.coin_id) or 0.0
        mv = h.quantity * cur
        pnl = mv - h.cost_basis
        crypto_value += mv
        invested += h.cost_basis
        holdings.append(
            HoldingView(
                coin_id=h.coin_id,
                symbol=h.symbol,
                quantity=h.quantity,
                avg_price=h.avg_price,
                current_price=cur,
                cost_basis=h.cost_basis,
                market_value=mv,
                pnl=pnl,
                pnl_pct=(pnl / h.cost_basis * 100) if h.cost_basis > 0 else 0.0,
            )
        )
    holdings.sort(key=lambda x: x.market_value, reverse=True)
    total_value = user.fiat_balance + crypto_value
    total_pnl = crypto_value - invested
    realized = realized_pnl(user)
    return PortfolioView(
        username=user.username,
        fiat_currency=user.fiat_currency,
        fiat_balance=user.fiat_balance,
        holdings=holdings,
        crypto_value=crypto_value,
        total_value=total_value,
        invested=invested,
        total_pnl=total_pnl,
        total_pnl_pct=(total_pnl / invested * 100) if invested > 0 else 0.0,
        realized_pnl=realized,
        # Lifetime P&L vs deposited capital = realized + unrealized. Equals
        # total_value - starting_capital, but baseline-independent (no need to
        # store initial balance; unaffected by history/curve resets).
        lifetime_pnl=round(realized + total_pnl, 2),
    )


def _interp_value(hist: list[list[float]], t: float) -> Optional[float]:
    """Linearly interpolate the portfolio value at time `t` from sampled history
    (clamped to the series range). Used to position trade markers on the curve."""
    if not hist:
        return None
    if t <= hist[0][0]:
        return hist[0][1]
    if t >= hist[-1][0]:
        return hist[-1][1]
    for i in range(1, len(hist)):
        t0, v0 = hist[i - 1]
        t1, v1 = hist[i]
        if t <= t1:
            if t1 == t0:
                return v1
            return v0 + (v1 - v0) * (t - t0) / (t1 - t0)
    return hist[-1][1]


def build_value_series(user: User, hist: list[list[float]]) -> UserSeries:
    """Build a user's value-over-time curve from sampled history.

    `hist` is a list of [timestamp, total_value] samples recorded on each market
    poll (see app.history). We append a live "now" value so the curve is current
    between polls, normalize to 100 at the first sample, and overlay each BUY/
    SELL as a marker positioned on the curve by interpolation. Trades don't jump
    the curve (no fees → value is continuous across a trade); they're just where
    on the trend the user acted.
    """
    series: list[list[float]] = sorted((list(p) for p in hist), key=lambda p: p[0])

    # Always extend to the present with a live valuation.
    pv = build_portfolio_view(user)
    cur_value = round(pv.total_value, MONEY_DP)
    now_ts, now_iso = _now()
    if not series or now_ts - series[-1][0] > 1.0:
        series.append([now_ts, cur_value])

    base = series[0][1] if series[0][1] > 0 else 1.0

    def _norm(v: float) -> float:
        return round(v / base * 100.0, 4)

    points: list[ValuePoint] = []
    for i, (t, v) in enumerate(series):
        event = "start" if i == 0 else "now" if i == len(series) - 1 else "sample"
        points.append(ValuePoint(
            timestamp=t, timestamp_iso=_iso(t),
            value=round(v, MONEY_DP), norm=_norm(v), event=event,
        ))

    t_lo, t_hi = series[0][0], series[-1][0]
    markers: list[ValuePoint] = []
    # Replay average-cost accounting alongside the markers so each SELL carries
    # its realized P/L (proceeds net of fee − released cost basis).
    _qty: dict[str, float] = {}
    _cost: dict[str, float] = {}
    for tx in sorted(user.transactions, key=lambda t: t.timestamp):
        pnl: Optional[float] = None
        c = tx.coin_id
        if tx.type == "BUY":
            _qty[c] = _qty.get(c, 0.0) + tx.quantity
            _cost[c] = _cost.get(c, 0.0) + tx.total + tx.fee
        else:  # SELL
            q = _qty.get(c, 0.0)
            cb = _cost.get(c, 0.0)
            frac = tx.quantity / q if q > 0 else 0.0
            released = cb * frac
            pnl = round((tx.total - tx.fee) - released, 2)
            _qty[c] = q - tx.quantity
            _cost[c] = cb - released
        v = _interp_value(series, tx.timestamp)
        if v is None:
            continue
        markers.append(ValuePoint(
            timestamp=min(max(tx.timestamp, t_lo), t_hi),
            timestamp_iso=tx.timestamp_iso,
            value=round(v, MONEY_DP), norm=_norm(v), event=tx.type,
            symbol=tx.symbol, coin_id=tx.coin_id, total=tx.total, pnl=pnl,
            reasoning=tx.reasoning,
        ))

    start_value = round(series[0][1], MONEY_DP)
    total_return = round(cur_value - start_value, MONEY_DP)
    return UserSeries(
        username=user.username,
        fiat_currency=user.fiat_currency,
        points=points,
        markers=markers,
        start_value=start_value,
        current_value=cur_value,
        total_return=total_return,
        total_return_pct=round(total_return / base * 100.0, 4),
    )
