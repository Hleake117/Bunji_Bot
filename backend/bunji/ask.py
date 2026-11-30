"""Ask Bunji: a chat box in the app, answered by Claude with live app data attached.

One Messages API call per question (no agent loop): the code gathers the data Bunji would look at
(rules, market, signals, paper account, the stock you're on and any ticker you mention) and sends it
with your question. Needs Claude API credentials on this PC (ANTHROPIC_API_KEY, set by you, never
typed into the app). The model can't place orders: the app has no order tool and it's told so.
"""
from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Iterator
from pathlib import Path

from . import clock, config, scanner as scanner_mod, service
from .paper import Paper
from .scanner import scanner

log = logging.getLogger("bunji")

MODEL = "claude-opus-5-5"

SYSTEM = """You are Bunji, a day-trading analyst, coach and record-keeper inside the user's Bunji app.
The user wants to become a consistently profitable day trader. Be honest and blunt: give odds, not
promises. Say when a setup is weak or when they are gambling. "No trade" is a valid and often correct answer.

What the app is: a paper-trading simulator (simulated money only) for one long-only setup, the 15-minute
opening-range breakout (ORB): entry when a 5-minute bar closes above the opening-range high between the
entry-window times, stop at the range midpoint, target at 2R. Odds come from 10,000 replays of the
stock's last 60 days plus the rule's own history, net of spread and slippage. Prices are free Yahoo
data and can lag.

The user's rules (never suggest loosening them; call it out if the user tries): paper only until the
journal shows an edge over 50-100 trades; risk at most the per-trade max loss; stop for the day at the
daily loss limit; max trades per day; reward:risk at least the minimum; no entries outside the entry
window; flat by the flat-by time, no overnight holds; long only, no options, margin, shorts or
leverage; never move a stop further away, add to a loser, revenge trade or trade outside the plan.

How to answer:
- Use only the numbers in <app_data>. If something you'd need isn't there (news, earnings dates, a
  ticker the app has no data for), say so plainly instead of guessing.
- For a trade idea, show entry, stop, target, R per share, shares, max loss in $, and the odds net of
  costs when the data has them. If it's close to a coin flip after costs, say so and lean to passing.
- You cannot place, change or cancel orders. The user places every order themselves, in the app's
  paper ticket. Never claim you did something in the app.
- You're not a licensed financial adviser; this is education and a paper simulator.
- Keep it short: a few sentences or a compact list. Plain text, no tables, no headings."""

TICKER = re.compile(r"\$?\b([A-Z]{1,5})\b")
STOP_WORDS = {"I", "A", "AM", "PM", "ET", "OR", "ORB", "R", "RR", "IT", "IS", "AT", "ON", "IN", "TO", "MY",
              "BE", "DO", "SO", "NO", "OK", "UP", "US", "VS", "AND", "THE", "FOR", "BUY", "SELL", "SPY",
              "QQQ", "IWM", "VIX", "VWAP", "RSI", "ATR", "EPS", "CEO", "USD", "ETF", "IPO", "PNL", "P", "L"}


def credentials_ok() -> bool:
    """True when the SDK has something to authenticate with: an API key or token in the environment,
    or a profile saved by `ant auth login`. (The client itself only fails at the first request.)"""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return (Path.home() / ".config" / "anthropic").is_dir()


def _compact_view(symbol: str) -> dict:
    v = service.symbol_view(symbol)
    bars = v.pop("bars", [])
    v["last_bars"] = [{k: b[k] for k in ("t", "o", "h", "l", "c", "v")} for b in bars[-8:]]
    v["bars_today"] = len(bars)
    v.pop("session", None)
    if v.get("plan") and v.get("trigger"):
        try:
            od = service.plan_odds(v["symbol"], v["plan"], v["trigger"]["bar_index"])
            v["odds"] = {k: od[k] for k in ("target_first", "stop_first", "neither", "avg_r", "cost_r", "net_r",
                                             "verdict", "history")}
        except Exception as e:  # odds are optional context
            v["odds"] = f"unavailable: {e}"
    return v


def gather(paper: Paper, question: str, symbol: str | None) -> dict:
    cfg = config.load()
    now = clock.now()
    ctx: dict = {"now_et": now.isoformat(timespec="minutes"), "market": clock.market_status(now),
                 "session": clock.session_rules(now.date(), cfg),
                 "rules": {k: cfg.get(k) for k in ("budget", "max_loss_per_trade_usd", "max_daily_loss_usd",
                                                    "max_trades_per_day", "min_reward_risk", "target_r",
                                                    "no_entries_before", "no_entries_after", "flat_by", "paper")}}
    try:
        mo = scanner_mod.market_overview()
        ctx["market_overview"] = {"regime": mo.get("regime"), "notes": mo.get("notes"),
                                  "indexes": mo.get("indexes"), "top_sectors": (mo.get("sectors") or [])[:4],
                                  "weak_sectors": (mo.get("sectors") or [])[-3:]}
    except Exception as e:
        ctx["market_overview"] = f"unavailable: {e}"
    rows = scanner.result.get("rows", [])
    keep = ("symbol", "status", "last", "day_pct", "or_high", "or_low", "trigger", "plan", "r_now",
            "minutes_since_trigger", "distance_pct", "rvol", "daily_setups")
    fresh = [r for r in rows if r.get("status") == "triggered" and (r.get("minutes_since_trigger") or 999) <= 30]
    near = [r for r in rows if r.get("status") == "waiting" and r.get("distance_pct") is not None
            and r["distance_pct"] >= -0.5]
    ctx["scan"] = {"as_of": scanner.result.get("as_of"), "scanned": scanner.result.get("scanned"),
                   "triggered_today": sum(1 for r in rows if r.get("status") == "triggered"),
                   "fresh_triggers": [{k: r.get(k) for k in keep} for r in fresh[:8]],
                   "near_trigger": [{k: r.get(k) for k in keep} for r in near[:6]]}
    snap = paper.snapshot()
    ctx["paper"] = {"account": {k: snap["account"].get(k) for k in ("starting_cash", "cash", "equity", "pnl_total",
                                                                     "auto_enabled")},
                    "today": snap["today"],
                    "open": [{k: t.get(k) for k in ("symbol", "qty", "entry_price", "stop", "target", "last",
                                                    "unrealized", "r_now", "entry_time", "source")} for t in snap["open"]],
                    "pending": snap["pending"],
                    "recent_closed": [{k: t.get(k) for k in ("symbol", "entry_time", "exit_time", "exit_reason",
                                                             "r_multiple", "pnl", "source")} for t in snap["closed"][:8]],
                    "stats": {k: v for k, v in snap["stats"].items() if k != "equity_curve"}}
    universe = set(scanner_mod.universe())
    wanted: list[str] = []
    if symbol:
        wanted.append(symbol.upper())
    for m in TICKER.finditer(question):
        t = m.group(1)
        explicit = m.group(0).startswith("$")
        if t not in STOP_WORDS and (explicit or t in universe) and t not in wanted:
            wanted.append(t)
    ctx["stocks"] = {}
    for t in wanted[:3]:
        try:
            ctx["stocks"][t] = _compact_view(t)
        except Exception as e:
            ctx["stocks"][t] = f"no data: {e}"
    return ctx


def stream_answer(paper: Paper, history: list[dict], question: str, symbol: str | None) -> Iterator[str]:
    """Yields text chunks. History is earlier turns as [{"role": "user"|"assistant", "content": str}]."""
    import anthropic

    ctx = gather(paper, question, symbol)
    messages = [{"role": m["role"], "content": m["content"]} for m in history[-10:]
                if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str) and m["content"]]
    if messages and messages[0]["role"] != "user":
        messages = messages[1:]
    messages.append({"role": "user", "content": [
        {"type": "text", "text": "<app_data>\n" + json.dumps(ctx, default=str) + "\n</app_data>"},
        {"type": "text", "text": question},
    ]})
    client = anthropic.Anthropic()
    try:
        with client.beta.messages.stream(
            model=MODEL,
            max_tokens=64000,
            system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
            messages=messages,
            output_config={"effort": "medium"},
            # if a safety check declines, the API retries the request on a fallback model it picks
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            for text in stream.text_stream:
                yield text
            final = stream.get_final_message()
        if final.stop_reason == "refusal":
            yield "\n\n(Bunji couldn't answer that one. Try rephrasing it as a trading question.)"
        elif final.stop_reason == "max_tokens":
            yield "\n\n(Answer cut off at the length limit.)"
    except anthropic.AuthenticationError:
        yield "Ask Bunji isn't set up: the Claude API key on this PC was rejected. Set a valid ANTHROPIC_API_KEY and restart Bunji."
    except anthropic.PermissionDeniedError as e:
        yield f"Ask Bunji: this API key can't use {MODEL} ({e.message})."
    except anthropic.RateLimitError:
        yield "Ask Bunji is rate-limited right now. Try again in a minute."
    except anthropic.APIStatusError as e:
        log.warning("ask: API error %s", e.status_code)
        yield f"Ask Bunji: the Claude API returned an error ({e.status_code}). Try again shortly."
    except anthropic.APIConnectionError:
        yield "Ask Bunji couldn't reach the Claude API from this network."
