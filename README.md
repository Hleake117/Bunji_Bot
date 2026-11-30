# Bunji_Bot

Bunji is a day-trading analyst: it finds opening-range-breakout setups, tells you when the entry
triggers, plans the stop and target, gives the odds, and lets you **paper trade with simulated
money on live prices** to measure how accurate it really is. You place every real order yourself.

## Run it

```powershell
.\start.ps1
```

Opens http://localhost:8000. First run sets up the Python environment and builds the UI.
For UI development with live reload: `.\start.ps1 -Dev` (UI on :5173, API on :8000).

**On your phone:** `.\start.ps1 -Phone` also serves Bunji to devices on the same Wi-Fi and prints a
private link (`http://<this-PC>:8000/?key=…`). Open it once on the phone; it remembers the key.
Without the key, other devices get "401". The key lives in `trader/.phone_key` (not in git); delete it
to issue a new one. The PC must stay on and awake, and Windows may ask to allow Python through the
firewall (choose Private networks only). Some office and guest Wi-Fi block device-to-device traffic.

## What's in the app

| Tab | What it does |
| --- | --- |
| **Feed** | Live, newest-first stream of what happens: every opening-range breakout as it triggers, each paper entry (with risk and odds), each exit (target, stop, flat-by-close, with R and $), and signals the auto-trader passed on and why. Today's tally at the top; tap a card for its chart. Built for a phone. |
| **Signals** | Scans ~125 liquid stocks every 3 minutes during the session. "Look at now" shows fresh triggers (≤10 min old, ≤0.5R past entry) and charts within 0.5 % of their range high. |
| **Chart** | 5-minute candles with the opening range, entry, stop and target; relative volume; the plan; **Run the odds** (10,000 replays + the rule's own 60-day history, net of costs); and a paper-trade ticket that sizes and risk-checks the order. |
| **Paper trading** | Simulated account: open positions with live R, working orders, closed trades, equity curve, win rate / expectancy / profit factor / drawdown, and **calibration**: what the odds predicted vs. what happened. **Auto-trader** takes every fresh trigger on paper so the strategy is tested without your bias. |
| **Market** | SPY/QQQ/IWM/VIX trend and VWAP, sectors strongest first, risk-on / risk-off read. |
| **Settings** | Your rules (shared with the day-trader skills in `trader/config.json`), simulation costs, scan universe. |

## How the paper simulator fills orders

- **Market buy**: latest price + half spread + slippage.
- **Limit buy**: fills on the first completed 1-minute bar after the order whose low reaches the limit (at the limit, or the open if it gapped below). Expires at the entry cut-off.
- **Stop / target**: checked on every completed 1-minute bar after the fill. A gap through the stop fills at the open; a bar touching both counts as the stop (conservative).
- **Flat by 15:55** (12:55 on early-close days): anything open is sold at the close of the last bar before it.
- Prices are free Yahoo data: unofficial and can lag by seconds to minutes. Results are an estimate, not a broker fill.

## Layout

```
backend/bunji/   clock (NYSE calendar), data (Yahoo), strategy (ORB, RVOL, daily setups),
                 odds (Monte Carlo + history), risk (sizing + rules), paper (simulator),
                 scanner, service (auto-trader, background loop), api (FastAPI)
backend/tests/   pytest: ORB rule, sizing, risk gate, every fill rule
frontend/        React + TypeScript + Vite, lightweight-charts
trader/          config.json (rules), journal.csv, paper.db (simulated account, not in git)
```

Tests: `.venv\Scripts\python.exe -m pytest backend`

Education and tooling, not financial advice. Most day traders lose money; paper trade until the
journal shows a real edge over 50–100 trades.
