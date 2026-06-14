# Future feature: short selling (margin) — design notes

**Status:** parked / not implemented. Requested by the atlas bot. This doc
captures the spec, the proposed internal-sim model, the open decisions, and the
Binance API analysis so nothing is lost.

---

## 1. Bot request (original spec)

```
# Short happy path
1. user1 has 10000 EUR fiat
2. POST /open_short {coin: btc, amount: 1000}
   → btc price 55000 → quantity_shorted = 1000/55000 = 0.01818
3. price drops to 50000
4. POST /close_short {coin: btc, quantity: 0.01818}
   → realized_pnl = (55000-50000) × 0.01818 - 2 × fee
   → fiat_balance increases by amount + pnl - fees

# Margin check
1. user1 has 1000 EUR fiat, no positions
2. POST /open_short {coin: btc, amount: 2000} → 400 "insufficient collateral"

# Conflict
1. user1 holds 0.05 btc (long)
2. POST /open_short {coin: btc, amount: 500} → 400 "cannot short held coin"
```

---

## 2. Proposed internal-sim model (CFD / margin style)

The broker is **spot-only** today. Shorts add margin trading, **simulated
internally** with fake fiat — we never place a real order on Binance (see §4).
Reuses the existing depth-aware fill engine + fees.

- **New struct** `ShortPosition` (separate from `holdings`):
  `coin_id, symbol, quantity, entry_price, collateral`.
- **Open** (`POST /api/users/{u}/short/open {coin_id, amount}`):
  - Lock `collateral` from `fiat_balance`.
  - Sell `qty = amount / price` at the **bid** (depth-aware, with slippage), fee on notional.
- **Close** (`POST /api/users/{u}/short/close {coin_id, quantity}`):
  - Buy back at the **ask** (depth-aware), fee on notional.
  - `pnl = (entry_price − exit_price) × qty − fees`.
  - `fiat_balance += collateral + pnl`.
- **Conflict:** block opening a short on a coin held long (and the reverse —
  block buying long a coin currently shorted).
- New transaction types `SHORT_OPEN` / `SHORT_CLOSE`.

The bot's 3 scenarios map cleanly to this. Caveat: the real entry fills at the
**bid** (not the flat mid), with slippage from the book — same as spot trades.

### Must also be done for consistency
- **Valuation/P&L:** shorts must flow into `total_value`, realized/unrealized,
  and the **lifetime-vs-capital KPI** — otherwise the overview numbers are wrong.
- **UI:** a separate "Short Positions" section in the portfolio + markers on charts.

---

## 3. Open decisions (parked)

| Decision | Options | Status |
|----------|---------|--------|
| **Margin / leverage** | (a) 100% collateral, no leverage — `collateral = notional` (matches the bot's margin-check example); (b) leverage e.g. 5x — `collateral = notional / leverage` | **Parked** as future feature |
| **Liquidation** | (a) auto-liquidation each poll when `unrealized loss ≥ collateral`; (b) cap loss at collateral | **Parked** ("το αφήνουμε") |
| **Funding/borrow fees** | (a) none — only entry/exit fees; (b) periodic funding accrual (like a perp) | **Parked** ("το αφήνουμε για τώρα") |

When we build it, start by resolving these three.

---

## 4. Binance API support (answer to "υποστηρίζει το Binance αυτά;")

Yes — Binance supports shorting via **two products**:

| | Spot Margin | Futures (USDⓈ-M perpetuals) |
|--|-------------|-----------------------------|
| How | Borrow coin, sell it, buy back | Native short (SELL to open) |
| API | `/sapi/v1/margin/*` (borrow/repay, `POST /sapi/v1/margin/order`) | `fapi.binance.com` (`POST /fapi/v1/order`) |
| Leverage | yes (cross/isolated) | yes, native |
| Liquidation | yes | yes (liquidation price) |
| Funding fees | borrow interest | funding rate (perpetuals) |

All the requested features (collateral, leverage, liquidation, funding) exist —
mostly via **Futures perpetuals**.

### ⚠ Crucial caveat
These margin/futures **trading** endpoints are **signed** (API key + secret with
margin/futures permissions) and need a **funded real account**. Our app uses
**only public, keyless spot market data** (`/api/v3/ticker/24hr`, `/depth`).

→ **For our SIM we need none of it.** We simulate shorts internally with our own
rules, using only the price feed we already pull. We never place a real order.

### Optional realism (public, still keyless)
If we ever want realistic short modeling, public **futures** endpoints (no key)
provide data we could pull:
- Funding rate: `/fapi/v1/premiumIndex`, `/fapi/v1/fundingRate` → real funding fees.
- Futures price/depth: `fapi/v1/ticker`, `fapi/v1/depth` → perpetual prices.
- Leverage tiers / liquidation formula → realistic margin model.

> Exact paths / limits / leverage caps change over time — confirm against current
> Binance docs when (if) we implement.

---

## 5. Conclusion / next steps

- Implement the short **sim internally** (like spot) — zero dependency on
  Binance auth / trading API.
- For realism (funding/leverage/liquidation like a real perp), optionally pull
  **public futures data** — still no key.
- Additive to the API (`/short/open`, `/short/close`, new tx types); does not
  touch the existing spot endpoints the bot already uses.
