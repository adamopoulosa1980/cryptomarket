"""Application configuration.

All values can be overridden via environment variables so the same code runs
in dev and behind a real deployment without edits.
"""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

# ---- Market data source (pluggable provider) --------------------------------
# Which price source to use: "coingecko" (mid price + synthetic spread) or
# "binance" (real best bid/ask from the exchange order book).
MARKET_PROVIDER = os.getenv("MARKET_PROVIDER", "coingecko").strip().lower()

# CoinGecko public API (no key required). Docs: https://docs.coingecko.com
COINGECKO_BASE = os.getenv("COINGECKO_BASE", "https://api.coingecko.com/api/v3")
# Optional Pro/Demo API key. If set, sent as x-cg-demo-api-key header.
COINGECKO_API_KEY = os.getenv("COINGECKO_API_KEY", "").strip()

# Binance public API (no key required for market data). The provider ranks
# {FIAT_CURRENCY}-priced coins by 24h quote volume and reads real bid/ask.
BINANCE_BASE = os.getenv("BINANCE_BASE", "https://api.binance.com")

# Failover endpoints (tried in order on 5xx/451/connection errors). api1-3 are
# functional mirrors; data-api.binance.vision is the public market-data mirror.
# Same coin universe/ids across all, so failover is seamless. Override with a
# comma-separated BINANCE_BASES to fully control the list.
_BINANCE_FALLBACKS = (
    "https://api1.binance.com,https://api2.binance.com,"
    "https://api3.binance.com,https://data-api.binance.vision"
)
BINANCE_BASES = [
    b.strip() for b in
    os.getenv("BINANCE_BASES", f"{BINANCE_BASE},{_BINANCE_FALLBACKS}").split(",")
    if b.strip()
]

# ---- Execution model: spread + fees -----------------------------------------
# Synthetic bid/ask spread (basis points) applied around the reference price.
# Only used by providers that don't supply a real order book (CoinGecko).
# 0 = no spread (buy price == sell price). 10 bps = 0.10%.
SPREAD_BPS = float(os.getenv("SPREAD_BPS", "0"))

# Transaction fee (basis points) charged on every BUY and SELL, like an
# exchange taker fee. 10 bps = 0.10% (Binance-like). Set 0 to disable.
FEE_BPS = float(os.getenv("FEE_BPS", "10"))

# Order-book depth: how many price levels per side to fetch / expose. Drives
# depth-aware fills (orders walk the book → realistic average price + slippage).
# Only providers with a real order book (Binance) populate it; CoinGecko orders
# fall back to a single-price fill at bid/ask.
DEPTH_LEVELS = int(os.getenv("DEPTH_LEVELS", "20"))

# Max concurrent order-book (depth) requests per poll. Binance fetches one depth
# call per tracked coin; this caps the fan-out so a large TOP_N_COINS (e.g. 100)
# doesn't exhaust the HTTP connection pool. Keep ≤ httpx pool size.
DEPTH_CONCURRENCY = int(os.getenv("DEPTH_CONCURRENCY", "16"))

# Fiat currency every portfolio is denominated in.
FIAT_CURRENCY = os.getenv("FIAT_CURRENCY", "EUR").upper()

# How many top coins (by market cap) to track / display.
TOP_N_COINS = int(os.getenv("TOP_N_COINS", "30"))

# Polling interval in seconds. CoinGecko's free tier allows ~10-30 calls/min,
# so we stay comfortably under it. The real, honoured interval is reported by
# the API in the /api/market response (`poll_interval_seconds`).
POLL_INTERVAL_SECONDS = int(os.getenv("POLL_INTERVAL_SECONDS", "20"))

# Initial fiat capital handed to every newly-created user.
INITIAL_FIAT_BALANCE = float(os.getenv("INITIAL_FIAT_BALANCE", "10000"))

# Persistence file for users / portfolios / transactions.
USERS_FILE = DATA_DIR / "users.json"

# Per-user portfolio-value time series, sampled on every market poll. Powers the
# overview trend chart. Capped to the most recent HISTORY_MAX_POINTS per user.
HISTORY_FILE = DATA_DIR / "history.json"
HISTORY_MAX_POINTS = int(os.getenv("HISTORY_MAX_POINTS", "1000"))

# Per-coin price history (sampled each poll) — powers the /coin/{id} chart with
# trade markers. Backed by SQLite (append-only, indexed per coin): O(1) inserts,
# fast single-coin queries, no large-file rewrites. Trimmed to the most recent
# PRICE_HISTORY_MAX_POINTS per coin every PRICE_PRUNE_EVERY polls.
PRICE_DB_FILE = DATA_DIR / "prices.db"
PRICE_HISTORY_MAX_POINTS = int(os.getenv("PRICE_HISTORY_MAX_POINTS", "1000"))
PRICE_PRUNE_EVERY = int(os.getenv("PRICE_PRUNE_EVERY", "30"))
# Keep the full per-coin snapshot each poll (bid/ask/market_cap/volume/rank as
# columns + the order book as a JSON blob). Set 0 to skip the book blob and save
# space (the book dominates storage: ~1KB/coin/poll).
PRICE_STORE_BOOK = os.getenv("PRICE_STORE_BOOK", "1").strip() not in ("0", "false", "")

# Usernames seeded on first launch (each gets INITIAL_FIAT_BALANCE).
SEED_USERS = [u.strip() for u in os.getenv("SEED_USERS", "user1,user2,user3").split(",") if u.strip()]

# HTTP request timeout (seconds) for the upstream market API.
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "15"))
