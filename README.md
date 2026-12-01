# Kraken Funded Tracker

Decision support for a **Kraken Funded $1K challenge** (in the Kraken mobile app).
This repo tracks all 66 coins tradable in the challenge, values the account
against the pass/fail lines using live Kraken prices, and screens for the
setups the strategy calls for. **It does not trade** — see the last section.

## The challenge rules

- Start balance: **$1,000**. Challenge fee was $20 (non-refundable).
- **Pass:** balance reaches **$1,120** (+12%).
- **Fail:** balance touches **$970** (−3%) at any moment, even briefly.
  The floor is **static** — it never moves, no matter how high the balance climbs.
- One-step challenge. No time limit, no daily loss limit, no minimum trades.
- Spot crypto only, 1x (no leverage), bought/sold in dollar amounts in the app.
  No commission, but a ~0.04% spread per side is built into prices and counts
  toward both the target and the floor.
- The balance only moves while holding a coin; selling back to USD freezes it.
- If passed: the account becomes funded at $1,000. Funded-phase profits split
  80/20 (trader keeps 80%), withdrawable on request from $20 of profit,
  typically within 24 hours; each withdrawal resets the funded balance to $1,000.

## Dashboard

**[`SNAPSHOT.md`](SNAPSHOT.md)** is the live dashboard, regenerated every
30 minutes by GitHub Actions (and on demand via the workflow's manual run).
Its headline is the equity engine:

- **Equity** = cash + holdings valued at live Kraken prices
- **Cushion** = equity − $970 (what stands between the account and failure)
- **Distance to pass** = $1,120 − equity
- **Phase** = 1 while equity < $1,050, Phase 2 at/above (see strategy below)

`history.csv` keeps one summary row per run (timestamp, equity, cushion,
phase, pullback-candidate count) — the equity curve of the challenge.

## Files

| File | What it is |
|---|---|
| `coins.json` | All 66 coins in the challenge (name + ticker). Kraken pair names are resolved in code, not hardcoded. |
| `state.json` | Current challenge state: cash, holdings, pass/floor lines. **Updated by hand** after every app trade. |
| `trades.jsonl` | Append-only trade ledger — one JSON line per buy/sell, the receipts. |
| `decisions.jsonl` | Append-only signal log — one entry per tracker run in which a pullback candidate fired. |
| `tracker.py` | The tracker (Python 3, stdlib only, no API key). |
| `SNAPSHOT.md` | Generated dashboard — do not edit by hand. |
| `history.csv` | Generated equity-curve log — do not edit by hand. |

## Updating state after a trade (important)

The challenge account exists **only inside the Kraken app**. Kraken's public
API cannot read the challenge balance or holdings — there is no API access to
it at all. So after every buy or sell in the app:

1. Edit `state.json`: set `cash_usd`, adjust `holdings` (ticker + amount),
   and set `updated` to today's date.
2. Append one line to `trades.jsonl`, e.g.
   `{"date": "2026-12-02", "side": "buy", "ticker": "NEAR", "usd": 150.00, "amount": 45.2, "note": "pullback entry"}`.
3. Commit and push. The next tracker run (≤30 min, or run it manually) will
   value the new position in the snapshot.

## How to read the signals

- **PULLBACK_LONG candidates** — the Phase 1 setup: 24h change > +3% **and**
  price at least 2% below its 24h high. A coin that already ran today and is
  dipping. Each candidate carries a **recommended max size** =
  min(20% of equity, cushion ÷ 24h range) — sized so that one full 24h-range
  adverse swing would just consume the cushion and no more.
- **Big movers (≥ +8%)** — context only, **not** a signal. Chasing a coin that
  is already up double digits is how accounts hit the floor; the list exists
  so the temptation is at least labeled.
- **Under $1 / $1+ tables** — live classification of all 66 coins. Unit price
  alone says nothing about risk; the 24h range column is the risk gauge.

Note: the 24h change is computed against Kraken's ticker opening price, and
24h high/low/range come from the ticker's trailing-24h fields.

## Strategy summary

- **Phase 1 (equity < $1,050) — survive and stack.** Small positions
  ($100–$200) on wide-range coins, taken on pullbacks, sold into +4–5% gains,
  back to USD. At $100 sizing, breaching the floor needs a ~−30% flash move;
  normal wicks can't do it. Banked gains widen the cushion because the floor
  never moves.
- **Phase 2 (equity ≥ $1,050) — the ratio flips.** At $1,050, an all-in push
  needs +6.7% with −7.6% of room — roughly even odds instead of the 4-to-1
  uphill fight at the start. Earn the right to take the big swing.
- **Never** size so that a coin's normal 24h range can carry the balance
  through $970. The cushion gates every trade.

## What this repo cannot do

Trading in the challenge is **manual, in the Kraken app only** — no API, no
bots, no automated orders, and no stop-losses. This repo watches prices,
values the account, and flags setups; the taps are a human's. Prices come
from Kraken's public API, which needs no key and is read-only.
