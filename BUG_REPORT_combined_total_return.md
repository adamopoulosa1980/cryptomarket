# RESOLVED: not a bug — semantic distinction in OverviewResponse

**Reported**: 2026-06-14
**Resolved**: 2026-06-14 (same day)
**Reporter**: atlas-broker-bot integration
**Resolution**: Documentation + bot-side workaround. No cryptomarket
code change required.

## Resolution summary (from maintainer)

`combined_total_return` is a **chart-tracking metric** measuring return
from the curve's tracking baseline (where `history.json` started
recording), normalized so the chart starts at 100. It is intentionally
**not** the same as "lifetime P&L vs starting capital".

The observed €15.61 discrepancy in our case was exactly:

```
Σ starting_value_at_history_baseline − Σ starting_capital
= 30,015.61 − 30,000.00
= 15.61
```

This arose because `history.json` was wiped after the accounts had
already gained €15 — so the chart baseline is €30,015.61 while our
deposits sum to €30,000.

## Correct field for "lifetime P&L vs capital"

```python
lifetime_pnl = combined_realized + combined_pnl
# equivalently
lifetime_pnl = combined_value − Σ user.starting_capital
```

This is baseline-independent and matches per-user math exactly.

Verified live:

```
combined_realized + combined_pnl = 0.92 + (−37.77) = −36.85
combined_value − 30,000          = 29,963.15 − 30,000 = −36.85  ✓
```

## Bot-side workaround (already applied)

`fetch_report_inputs.py` now computes
`agg.total_return = combined_realized + combined_pnl` instead of
reading `combined_total_return`. The chart-baseline figure is
preserved under `agg.chart_baseline_return` for any future "P&L curve"
view that wants to display the normalized-100 chart.

## Pending (optional, maintainer-side)

Maintainer offered to add an explicit `combined_lifetime_pnl` field
to `OverviewResponse` as a self-documenting alias for
`combined_realized + combined_pnl`. The bot already opportunistically
reads this field when present (`if overview.get("combined_lifetime_pnl")
is not None`), so the switch will be transparent when it ships.

## Lessons learned for atlas-broker-bot

- When a paper-trading API exposes multiple aggregate "return" figures,
  read the field's docstring before assuming semantics. "Total return"
  in a charting context ≠ "total return" in an accounting context.
- Prefer derived identities (`realized + unrealized = lifetime`) over
  trusting any single aggregate field. The identity is baseline-
  independent.
- The fact that `history.json` could be wiped mid-trading is itself
  worth noting — future bot code should not depend on chart-baseline
  values being stable across cryptomarket restarts.
