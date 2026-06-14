"""Pydantic models: API request/response schemas and internal domain types."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


# --------------------------------------------------------------------------- #
# Market
# --------------------------------------------------------------------------- #
class Coin(BaseModel):
    id: str
    symbol: str
    name: str
    image: Optional[str] = None
    price: float                                     # mid / last price (valuation)
    bid: Optional[float] = None                      # best bid — you SELL here
    ask: Optional[float] = None                      # best ask — you BUY here
    # Order-book depth (best level first). Each level is [price, quantity].
    # Populated only by providers with a real book (Binance); None otherwise.
    bids: Optional[list[list[float]]] = None         # descending price (sell into)
    asks: Optional[list[list[float]]] = None         # ascending price (buy from)
    market_cap: Optional[float] = None               # None on exchange providers (Binance)
    volume_24h: Optional[float] = None               # 24h traded volume (fiat)
    rank: Optional[int] = None
    change_24h_pct: Optional[float] = None          # % change over last 24h
    direction_24h: Literal["up", "down", "flat"] = "flat"
    tick: Literal["up", "down", "flat"] = "flat"     # change vs previous poll


class MarketSnapshot(BaseModel):
    currency: str
    coins: list[Coin]
    last_updated: Optional[float] = None             # unix seconds
    last_updated_iso: Optional[str] = None
    poll_interval_seconds: int
    source: str = "coingecko"                        # active price provider
    fee_bps: float = 0.0                             # taker fee charged per trade (basis points)
    spread_bps: float = 0.0                          # synthetic bid/ask spread (basis points)
    stale: bool = False                              # True if last fetch failed


# --------------------------------------------------------------------------- #
# Users / portfolio
# --------------------------------------------------------------------------- #
class Holding(BaseModel):
    coin_id: str
    symbol: str
    quantity: float = 0.0
    # Cumulative EUR cost of the currently-held quantity (for avg price / P&L).
    cost_basis: float = 0.0

    @property
    def avg_price(self) -> float:
        return self.cost_basis / self.quantity if self.quantity > 0 else 0.0


class Transaction(BaseModel):
    id: str
    type: Literal["BUY", "SELL"]
    coin_id: str
    symbol: str
    quantity: float
    price: float                                     # avg executed price per coin (book-walked)
    total: float                                     # quantity * avg price (fiat notional, excl. fee)
    fee: float = 0.0                                 # transaction fee paid (fiat)
    slippage: float = 0.0                            # fiat cost of walking the book vs best price
    reasoning: Optional[str] = None                  # optional free-text rationale for the order
    timestamp: float
    timestamp_iso: str


class User(BaseModel):
    username: str
    fiat_currency: str
    fiat_balance: float
    created_at: float
    holdings: dict[str, Holding] = Field(default_factory=dict)
    transactions: list[Transaction] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Computed / response views
# --------------------------------------------------------------------------- #
class HoldingView(BaseModel):
    coin_id: str
    symbol: str
    quantity: float
    avg_price: float
    current_price: float
    cost_basis: float
    market_value: float
    pnl: float
    pnl_pct: float


class PortfolioView(BaseModel):
    username: str
    fiat_currency: str
    fiat_balance: float
    holdings: list[HoldingView]
    crypto_value: float
    total_value: float
    invested: float                                  # cost basis of open holdings
    total_pnl: float                                 # unrealized P&L on open holdings
    total_pnl_pct: float
    realized_pnl: float = 0.0                         # realized P&L from closed round-trips
    lifetime_pnl: float = 0.0                         # realized + unrealized = value − deposited capital


class PortfolioValue(BaseModel):
    """Lightweight current valuation of a user's portfolio."""
    username: str
    fiat_currency: str
    fiat_balance: float                              # uninvested cash
    crypto_value: float                             # market value of holdings
    total_value: float                              # fiat_balance + crypto_value
    total_pnl: float                                # unrealized P&L on open holdings
    total_pnl_pct: float
    priced_at: Optional[str] = None                 # market snapshot timestamp (ISO)
    stale: bool = False                             # True if last market fetch failed


# --------------------------------------------------------------------------- #
# Overview / valuation series (all users)
# --------------------------------------------------------------------------- #
class ValuePoint(BaseModel):
    """A single point on a user's portfolio-value curve (or a trade marker)."""
    timestamp: float
    timestamp_iso: str
    value: float                                     # total portfolio value (fiat)
    norm: float                                      # value normalized to 100 at start
    event: Literal["start", "sample", "BUY", "SELL", "now"]
    symbol: Optional[str] = None                     # coin traded (BUY/SELL only)
    coin_id: Optional[str] = None                    # coin id, for linking to /coin/{id}
    total: Optional[float] = None                    # fiat size of the trade
    pnl: Optional[float] = None                      # realized P/L (SELL markers only)
    reasoning: Optional[str] = None                  # order rationale (BUY/SELL markers)


class UserSeries(BaseModel):
    username: str
    fiat_currency: str
    points: list[ValuePoint]                         # sampled value curve over time
    markers: list[ValuePoint]                        # BUY/SELL events on the curve
    start_value: float                               # value when tracking began (base)
    current_value: float                             # latest total value (live prices)
    total_return: float                              # current_value - start_value
    total_return_pct: float


class OverviewResponse(BaseModel):
    fiat_currency: str
    generated_at: str
    users: list[UserSeries]
    combined_value: float                            # Σ total_value of all users
    combined_invested: float                         # Σ cost basis of open holdings
    combined_pnl: float                              # Σ unrealized P&L (open holdings)
    combined_pnl_pct: float
    combined_realized: float = 0.0                    # Σ realized P&L (closed round-trips)
    combined_lifetime_pnl: float = 0.0                # Σ (realized + unrealized) = value − capital
    combined_starting_capital: float = 0.0            # Σ deposited capital (= value − lifetime_pnl)
    combined_total_return: float = 0.0                # Σ value change since *tracking* start (chart metric)
    combined_total_return_pct: float = 0.0
    priced_at: Optional[str] = None
    stale: bool = False


# --------------------------------------------------------------------------- #
# Request bodies
# --------------------------------------------------------------------------- #
class CreateUserRequest(BaseModel):
    username: str = Field(min_length=1, max_length=40)
    initial_balance: Optional[float] = Field(default=None, ge=0)


class OrderRequest(BaseModel):
    """Buy/sell order. Provide exactly one of `quantity` or `amount`.

    - quantity: number of coins to trade.
    - amount:   fiat amount to spend (BUY) / receive target (SELL by value).
    """
    coin_id: str
    quantity: Optional[float] = Field(default=None, gt=0)
    amount: Optional[float] = Field(default=None, gt=0)
    # Optional free-text rationale for the order (e.g. the bot's decision logic).
    # Stored on the resulting transaction and surfaced in the UI/charts.
    reasoning: Optional[str] = Field(default=None, max_length=500)


class OrderResult(BaseModel):
    ok: bool
    type: Literal["BUY", "SELL"]
    coin_id: str
    symbol: str
    quantity: float                                  # quantity actually filled
    requested_quantity: Optional[float] = None       # requested (quantity-mode only)
    partial: bool = False                            # True if the book couldn't fully fill
    price: float                                     # average fill price
    total: float
    fee: float = 0.0
    slippage: float = 0.0                            # fiat cost vs best price
    fiat_balance: float
    transaction_id: str
