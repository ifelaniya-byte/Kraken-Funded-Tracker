#!/usr/bin/env python3
"""Kraken Funded challenge tracker.

Pulls live prices for every coin in coins.json from Kraken's public API
(no API key needed), values the challenge state in state.json, screens for
Phase 1 pullback setups, and writes SNAPSHOT.md + history.csv.

The challenge itself lives only inside the Kraken app: balances and
holdings in state.json are maintained by hand (see README.md). This script
never trades and never touches the challenge account.

Stdlib only. Run:  python3 tracker.py
"""

import csv
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
API = "https://api.kraken.com/0/public"

# Tickers whose Kraken wsname base differs from the app ticker.
WSNAME_ALIASES = {"BTC": "XBT", "DOGE": "XDG"}

PHASE2_EQUITY = 1050.0      # at/above this balance the strategy flips to Phase 2
PULLBACK_MIN_CHANGE = 3.0   # 24h change must exceed +3%
PULLBACK_MIN_DIP = 2.0      # price must sit at least 2% below its 24h high
BIG_MOVER_CHANGE = 8.0      # context-only listing threshold
MAX_SIZE_EQUITY_FRAC = 0.20 # recommended size never exceeds 20% of equity


def api_get(path):
    req = urllib.request.Request(API + path, headers={"User-Agent": "kraken-funded-tracker/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.load(resp)
    if data.get("error"):
        raise RuntimeError(f"Kraken API error on {path}: {data['error']}")
    return data["result"]


def fmt_price(p):
    if p >= 1:
        return f"${p:,.2f}"
    if p >= 0.01:
        return f"${p:.4f}"
    return f"${p:.8f}".rstrip("0").rstrip(".") if "." in f"${p:.8f}" else f"${p:.8f}"


def fmt_pct(x):
    return f"{x:+.2f}%"


def main():
    coins = json.loads((ROOT / "coins.json").read_text())
    state = json.loads((ROOT / "state.json").read_text())

    # --- Resolve Kraken pair names dynamically by wsname (e.g. "XBT/USD") ---
    pairs = api_get("/AssetPairs")
    wsname_to_pair = {}
    for pair_key, info in pairs.items():
        ws = info.get("wsname")
        if ws:
            wsname_to_pair[ws] = pair_key

    resolved = {}   # ticker -> pair key
    unresolved = []
    for coin in coins:
        ticker = coin["ticker"]
        base = WSNAME_ALIASES.get(ticker, ticker)
        pair_key = wsname_to_pair.get(f"{base}/USD")
        if pair_key:
            resolved[ticker] = pair_key
        else:
            unresolved.append(ticker)

    # --- One batched Ticker call for every resolved pair ---
    tickers = api_get("/Ticker?pair=" + ",".join(resolved.values()))
    pair_to_ticker = {v: k for k, v in resolved.items()}

    rows = {}  # ticker -> computed stats
    for pair_key, t in tickers.items():
        ticker = pair_to_ticker.get(pair_key)
        if ticker is None:
            continue
        last = float(t["c"][0])
        open_ = float(t["o"])
        high = float(t["h"][1])   # last 24h high
        low = float(t["l"][1])    # last 24h low
        change = (last - open_) / open_ * 100 if open_ else 0.0
        rng = (high - low) / low * 100 if low else 0.0
        dist_high = (high - last) / high * 100 if high else 0.0
        rows[ticker] = {
            "last": last,
            "change": change,
            "high": high,
            "low": low,
            "range": rng,
            "dist_high": dist_high,
            "class": "under" if last < 1 else "over",
        }

    name_of = {c["ticker"]: c["name"] for c in coins}

    # --- Equity engine ---
    cash = float(state["cash_usd"])
    floor_usd = float(state["floor_usd"])
    pass_usd = float(state["pass_usd"])
    holdings_value = 0.0
    holding_lines = []
    for h in state.get("holdings", []):
        amt = float(h["amount"])
        price = rows.get(h["ticker"], {}).get("last")
        value = amt * price if price is not None else 0.0
        holdings_value += value
        holding_lines.append((h["ticker"], amt, price, value))
    equity = cash + holdings_value
    cushion = equity - floor_usd
    to_pass = pass_usd - equity
    phase = 1 if equity < PHASE2_EQUITY else 2
    status = "ACTIVE"
    if equity <= floor_usd:
        status = "FAIL — equity at/below the $970 floor"
    elif equity >= pass_usd:
        status = "PASS — equity at/above the $1,120 target"

    # --- Signals ---
    pullbacks = []
    for ticker, r in rows.items():
        if r["change"] > PULLBACK_MIN_CHANGE and r["dist_high"] >= PULLBACK_MIN_DIP:
            range_frac = r["range"] / 100.0
            if range_frac > 0 and cushion > 0:
                size = min(MAX_SIZE_EQUITY_FRAC * equity, cushion / range_frac)
            else:
                size = 0.0
            pullbacks.append((ticker, r, size))
    pullbacks.sort(key=lambda x: x[1]["change"], reverse=True)

    big_movers = sorted(
        ((t, r) for t, r in rows.items() if r["change"] >= BIG_MOVER_CHANGE),
        key=lambda x: x[1]["change"], reverse=True,
    )
    under = sorted((t for t, r in rows.items() if r["class"] == "under"))
    over = sorted((t for t, r in rows.items() if r["class"] == "over"))

    now = datetime.now(timezone.utc)
    ts = now.strftime("%Y-%m-%dT%H:%M:%SZ")

    # --- SNAPSHOT.md ---
    def coin_table(tickers_list):
        lines = ["| Coin | Ticker | Price | 24h | 24h range | Below 24h high |",
                 "|---|---|---|---|---|---|"]
        for t in tickers_list:
            r = rows[t]
            lines.append(
                f"| {name_of[t]} | {t} | {fmt_price(r['last'])} | {fmt_pct(r['change'])} "
                f"| {r['range']:.2f}% | {r['dist_high']:.2f}% |"
            )
        return lines

    md = []
    md.append("# Kraken Funded — Snapshot")
    md.append("")
    md.append(f"_Generated {ts} by tracker.py (Kraken public API, no key). "
              f"24h change is vs Kraken's ticker opening price._")
    md.append("")
    md.append("## Challenge status")
    md.append("")
    md.append(f"- **Equity: ${equity:,.2f}** (cash ${cash:,.2f} + holdings ${holdings_value:,.2f})")
    md.append(f"- **Cushion above the ${floor_usd:,.0f} floor: ${cushion:,.2f}**")
    md.append(f"- **Distance to the ${pass_usd:,.0f} pass line: ${to_pass:,.2f}**")
    md.append(f"- **Phase: {phase}** (Phase 1 below ${PHASE2_EQUITY:,.0f} equity, Phase 2 at/above)")
    md.append(f"- **Status: {status}**")
    md.append("")
    md.append("## Holdings")
    md.append("")
    if holding_lines:
        md.append("| Ticker | Amount | Live price | Value |")
        md.append("|---|---|---|---|")
        for ticker, amt, price, value in holding_lines:
            p = fmt_price(price) if price is not None else "n/a"
            md.append(f"| {ticker} | {amt:g} | {p} | ${value:,.2f} |")
    else:
        md.append("No open holdings — all cash.")
    md.append("")
    md.append("## Phase 1 pullback candidates (PULLBACK_LONG)")
    md.append("")
    md.append(f"_Rule: 24h change > +{PULLBACK_MIN_CHANGE:.0f}% AND price at least "
              f"{PULLBACK_MIN_DIP:.0f}% below its 24h high. Recommended max size = "
              f"min(20% of equity, cushion ÷ 24h range) — the size at which one full "
              f"24h-range adverse swing would just consume the cushion._")
    md.append("")
    if pullbacks:
        md.append("| Coin | Ticker | Price | 24h | 24h range | Below 24h high | Rec. max size |")
        md.append("|---|---|---|---|---|---|---|")
        for ticker, r, size in pullbacks:
            md.append(
                f"| {name_of[ticker]} | {ticker} | {fmt_price(r['last'])} | {fmt_pct(r['change'])} "
                f"| {r['range']:.2f}% | {r['dist_high']:.2f}% | ${size:,.2f} |"
            )
    else:
        md.append("None right now.")
    md.append("")
    md.append("## Big movers (context only — NOT a signal)")
    md.append("")
    if big_movers:
        md.append("| Coin | Ticker | Price | 24h |")
        md.append("|---|---|---|---|")
        for t, r in big_movers:
            md.append(f"| {name_of[t]} | {t} | {fmt_price(r['last'])} | {fmt_pct(r['change'])} |")
    else:
        md.append("None at +8% or more.")
    md.append("")
    md.append(f"## All coins under $1 ({len(under)})")
    md.append("")
    md.extend(coin_table(under))
    md.append("")
    md.append(f"## All coins at $1 and over ({len(over)})")
    md.append("")
    md.extend(coin_table(over))
    md.append("")
    if unresolved:
        md.append(f"_Not found on Kraken spot USD (skipped): {', '.join(sorted(unresolved))}._")
        md.append("")
    md.append(f"_Coins tracked: {len(rows)} of {len(coins)}._")
    md.append("")
    (ROOT / "SNAPSHOT.md").write_text("\n".join(md))

    # --- history.csv: one summary row per run ---
    hist = ROOT / "history.csv"
    new_file = not hist.exists()
    with hist.open("a", newline="") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["timestamp", "equity", "cushion", "phase", "pullback_candidates"])
        w.writerow([ts, f"{equity:.2f}", f"{cushion:.2f}", phase, len(pullbacks)])

    # --- decisions.jsonl: only when a pullback candidate fired ---
    if pullbacks:
        entry = {"ts": ts, "signal": "PULLBACK_LONG",
                 "coins": [t for t, _, _ in pullbacks]}
        with (ROOT / "decisions.jsonl").open("a") as f:
            f.write(json.dumps(entry) + "\n")

    print(f"equity=${equity:,.2f} cushion=${cushion:,.2f} phase={phase} "
          f"status={status} pullbacks={len(pullbacks)} coins={len(rows)}/{len(coins)}")
    if unresolved:
        print("unresolved:", ", ".join(sorted(unresolved)))


if __name__ == "__main__":
    main()
