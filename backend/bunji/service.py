"""Glue: odds for a symbol, the auto-trader, and the background loop."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import threading
import time

from . import clock, config, data, odds, strategy
from .paper import Paper
from .scanner import scanner

log = logging.getLogger("bunji")

_odds_cache: dict[tuple, tuple[float, dict]] = {}
_odds_lock = threading.Lock()


def symbol_view(symbol: str) -> dict:
    symbol = symbol.upper()
    cfg = config.load()
    now = clock.now()
    day = clock.last_trading_day(now)
    five = [b for b in data.bars(symbol, "5d", "5m", ttl=30) if b.t.date() == day]
    eval_at = now if day == now.date() else dt.datetime.combine(day, clock.close_time(day), clock.NY)
    o = strategy.orb(five, eval_at, cfg, int(cfg.get("or_minutes", 15)))
    m = data.meta(symbol)
    out = {"symbol": symbol, "name": m["name"], "date": day.isoformat(), "last": m["price"],
           "prev_close": m["prev_close"], "bars": [b.as_dict() for b in five], **o,
           "session": clock.session_rules(day, cfg)}
    try:
        out["rvol"] = strategy.rvol(data.bars(symbol, "60d", "5m", ttl=1800), eval_at)
    except data.DataError:
        out["rvol"] = None
    out["stats"] = day_stats(five, m["price"], m["prev_close"])
    return out


def day_stats(five: list, last: float | None, prev_close: float | None) -> dict:
    """The stat strip: day range, volume, and change over 5 min / 30 min / the day."""
    def chg(n: int):
        if len(five) <= n or not last:
            return None
        ref = five[-n - 1].c
        return round(100 * (last / ref - 1), 2) if ref else None
    return {
        "day_high": max((b.h for b in five), default=None), "day_low": min((b.l for b in five), default=None),
        "volume": sum(b.v for b in five), "dollar_volume": round(sum(b.v * b.c for b in five)),
        "chg_5m": chg(1), "chg_30m": chg(6),
        "chg_day": round(100 * (last / prev_close - 1), 2) if last and prev_close else None,
    }


RANGES = {"1d": ("5d", "5m"), "5d": ("5d", "15m"), "1mo": ("1mo", "1d"), "6mo": ("6mo", "1d")}


def chart_bars(symbol: str, rng: str) -> dict:
    """Bars for the chart's range buttons. 1D = the latest session's 5-minute bars."""
    if rng not in RANGES:
        raise ValueError(f"range must be one of {', '.join(RANGES)}")
    yr, iv = RANGES[rng]
    bs = data.bars(symbol.upper(), yr, iv, ttl=30 if iv.endswith("m") else 600)
    if rng == "1d" and bs:
        day = bs[-1].t.date()
        bs = [b for b in bs if b.t.date() == day]
    return {"symbol": symbol.upper(), "range": rng, "interval": iv, "bars": [b.as_dict() for b in bs]}


def activity(paper: Paper, symbol: str) -> dict:
    """Everything you and Bunji did in one stock: open position, working orders, past trades, signals."""
    symbol = symbol.upper()
    snap = paper.snapshot()
    with paper.lock:
        sig = [dict(r) for r in paper.db.execute(
            "SELECT id, at, data FROM feed WHERE symbol = ? AND kind = 'signal' ORDER BY at DESC LIMIT 30", (symbol,))]
    for s in sig:
        s.update(json.loads(s.pop("data")))
    closed = [t for t in snap["closed"] if t["symbol"] == symbol]
    rs = [t["r_multiple"] for t in closed if t["r_multiple"] is not None]
    return {
        "symbol": symbol,
        "open": [t for t in snap["open"] if t["symbol"] == symbol],
        "pending": [o for o in snap["pending"] if o["symbol"] == symbol],
        "closed": closed[:50],
        "signals": sig,
        "summary": {"trades": len(closed), "wins": sum(1 for r in rs if r > 0),
                    "total_r": round(sum(rs), 2), "pnl": round(sum(t["pnl"] or 0 for t in closed), 2)},
        "account": {"cash": snap["account"]["cash"], "equity": snap["account"]["equity"]},
        "today": snap["today"],
    }


def plan_odds(symbol: str, plan: dict, entry_bar: int, day: dt.date | None = None,
              seed: int = 19) -> dict:
    cfg = config.load()
    day = day or clock.now().date()
    key = (symbol, day, plan["entry"], plan["stop"], plan["target"], entry_bar, seed)
    with _odds_lock:
        hit = _odds_cache.get(key)
        if hit and time.time() - hit[0] < 3600:
            return hit[1]
    rules = clock.session_rules(day, cfg)
    res = odds.simulate(data.bars(symbol, "60d", "5m", ttl=1800), day, plan["entry"], plan["stop"],
                        plan["target"], entry_bar, clock.parse_hhmm(rules["flat_by"]), seed=seed,
                        cost_per_share=config.cost_per_share(cfg, plan["entry"]))
    with _odds_lock:
        _odds_cache[key] = (time.time(), res)
    return res


def entry_bar_for(now: dt.datetime) -> int:
    """Index of the last completed 5-minute bar right now (an entry 'now' is at its close)."""
    minutes = (now.hour * 60 + now.minute) - (9 * 60 + 30)
    return max(0, minutes // 5 - 1)


def record_signals(paper: Paper) -> int:
    """Put each stock's first ORB trigger of the day on the feed, stamped at the trigger bar's close."""
    now = clock.now()
    res = scanner.result
    if not res.get("as_of") or dt.datetime.fromisoformat(res["as_of"]).date() != now.date():
        return 0
    added = 0
    with paper.lock:
        for row in res.get("rows", []):
            if row.get("status") != "triggered" or not row.get("plan") or not row.get("trigger"):
                continue
            sym = row["symbol"]
            if paper.has_feed("signal", sym, now.date()):
                continue
            trig = row["trigger"]
            at = dt.datetime.combine(now.date(), clock.parse_hhmm(trig["time"]), clock.NY)
            paper.feed_add("signal", sym, {
                "setup": "ORB 15m", "trigger_time": trig["time"], "trigger_price": trig["price"],
                "vol_x_range": trig.get("vol_x_range"), "or_high": row.get("or_high"), "or_low": row.get("or_low"),
                "plan": row["plan"], "rvol": row.get("rvol"), "day_pct": row.get("day_pct"),
                "daily_setups": row.get("daily_setups") or []}, at)
            added += 1
        if added:
            paper.db.commit()
    return added


def after_scan(paper: Paper) -> list[str]:
    record_signals(paper)
    return auto_trade(paper)


def auto_trade(paper: Paper) -> list[str]:
    """Take fresh ORB triggers on paper, exactly like a disciplined trader following the rules.
    Fresh = triggered within the last 10 minutes; price not already more than 0.5R past the entry."""
    acct = paper.account()
    if not acct["auto_enabled"]:
        return []
    now = clock.now()
    if clock.market_status(now)["state"] != "open":
        return []
    msgs = []
    skips: list[tuple[str, str, float | None]] = []
    res = scanner.result
    for row in res.get("rows", []):
        if row.get("status") != "triggered" or not row.get("plan"):
            continue
        age = row.get("minutes_since_trigger")
        if age is None or age > 10 or (row.get("r_now") or 0) > 0.5:
            continue
        sym = row["symbol"]
        if sym in paper._busy_symbols() or _traded_today(paper, sym, now.date()):
            continue
        plan = row["plan"]
        try:
            od = plan_odds(sym, plan, row["trigger"]["bar_index"])
        except Exception as e:
            od = None
            log.info("odds failed for %s: %s", sym, e)
        if acct["auto_require_edge"] and (not od or od["net_r"] <= 0):
            msgs.append(f"auto: skipped {sym} (no edge after costs: "
                        f"{od['net_r'] if od else 'n/a'}R)")
            skips.append((sym, "no edge after costs" if od else "odds unavailable", od["net_r"] if od else None))
            continue
        # target = target_r x risk from the actual fill, not from the trigger close: otherwise spread
        # and slippage shave reward:risk under the minimum and the risk check blocks the trade
        r = paper.place(sym, plan["stop"], None, "market", source="auto", setup="ORB 15m",
                        odds=od, note=f"trigger {row['trigger']['time']} @ {row['trigger']['price']}",
                        target_r=plan["target_r"])
        if r["ok"]:
            msgs.append(f"auto: bought {r['preview']['qty']} {sym}")
        else:
            msgs.append(f"auto: {sym} blocked: {'; '.join(r['preview']['risk']['reasons'])}")
            skips.append((sym, "risk check: " + "; ".join(r["preview"]["risk"]["reasons"]), od["net_r"] if od else None))
            if "trades today" in " ".join(r["preview"]["risk"]["reasons"]):
                break
    if msgs:
        with paper.lock:
            for m in msgs:
                if m.startswith("auto: skipped") or "blocked" in m:
                    paper.log("auto", m[6:])
            for sym, why, net_r in skips:  # the scan repeats every 3 min: one skip card per stock per day
                if not paper.has_feed("skip", sym, now.date()):
                    paper.feed_add("skip", sym, {"reason": why, "net_r": net_r, "source": "auto"})
            paper.db.commit()
    return msgs


def _traded_today(paper: Paper, sym: str, day: dt.date) -> bool:
    return bool(paper.db.execute("SELECT 1 FROM trades WHERE symbol = ? AND substr(entry_time,1,10) = ?",
                                 (sym, day.isoformat())).fetchone())


async def background_loop(paper: Paper, stop: asyncio.Event) -> None:
    """During the session: paper engine every 15 s, scan every 3 min (plus right after 9:45)."""
    last_scan = 0.0
    while not stop.is_set():
        try:
            st = clock.market_status()
            if st["state"] == "open" or paper.db.execute(
                    "SELECT 1 FROM trades WHERE status='open' UNION SELECT 1 FROM orders WHERE status='pending'").fetchone():
                await asyncio.to_thread(paper.tick)
            if st["state"] == "open" and time.time() - last_scan > 180:
                await asyncio.to_thread(scanner.scan)
                last_scan = time.time()
                await asyncio.to_thread(after_scan, paper)
        except Exception as e:  # keep the loop alive; the UI shows the last error
            log.warning("background loop: %s", e)
        try:
            await asyncio.wait_for(stop.wait(), timeout=15)
        except asyncio.TimeoutError:
            pass
