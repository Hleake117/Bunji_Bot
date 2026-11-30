"""Opening-range breakout (ORB) rule, daily setups and relative volume.

The ORB rule (long only):
  * opening range = the first `or_minutes` of the session (three 5-minute bars by default)
  * trigger = the first COMPLETED 5-minute bar after the range that closes above the range high,
    inside the entry window; the entry time is that bar's close time
  * stop = opening-range midpoint, rounded down to the cent; target = entry + target_r x risk
"""
from __future__ import annotations

import datetime as dt
import math
import statistics

from . import clock
from .data import Bar


def floor_cent(x: float) -> float:
    return math.floor(round(x * 100, 6)) / 100


def round_cent(x: float) -> float:
    return math.floor(x * 100 + 0.5) / 100


def plan_from(entry: float, stop: float, target_r: float) -> dict | None:
    risk = round(entry - stop, 4)
    if risk <= 0 or risk < entry * 0.0005:  # under 0.05 % of price: too tight to survive the spread
        return None
    return {"entry": round(entry, 2), "stop": stop, "target": round_cent(entry + target_r * risk),
            "risk_per_share": round(risk, 2), "target_r": target_r}


def orb(today: list[Bar], now: dt.datetime, cfg: dict, or_minutes: int = 15) -> dict:
    """Evaluate the ORB rule on today's regular-session 5-minute bars (any order)."""
    bars = sorted(today, key=lambda b: b.t)
    rules = clock.session_rules(now.date(), cfg)
    done = [b for b in bars if b.t + dt.timedelta(minutes=5) <= now]
    n_or = or_minutes // 5
    out: dict = {"status": "forming", "or_high": None, "or_low": None, "trigger": None, "plan": None,
                 "last": bars[-1].c if bars else None, "bars_done": len(done)}
    if len(done) < n_or:
        out["status"] = "forming" if bars else "no_data"
        return out
    first = done[:n_or]
    if first[0].t.time() != clock.OPEN:
        out["status"] = "no_data"  # missing the 9:30 bar: halt or thin stock
        return out
    hi = max(b.h for b in first)
    lo = min(b.l for b in first)
    out.update(or_high=hi, or_low=lo, or_mid=round((hi + lo) / 2, 4))
    no_before = clock.parse_hhmm(rules["no_entries_before"])
    no_after = clock.parse_hhmm(rules["no_entries_after"])
    for i, b in enumerate(done[n_or:], start=n_or):
        close_t = (b.t + dt.timedelta(minutes=5)).time()
        if close_t < no_before:
            continue
        if close_t > no_after:
            break
        if b.c > hi:
            out["status"] = "triggered"
            out["trigger"] = {"time": close_t.strftime("%H:%M"), "bar_index": i, "price": b.c,
                              "bar_volume": b.v,
                              "vol_x_range": round(b.v / (sum(x.v for x in first) / n_or), 2)
                              if sum(x.v for x in first) else None}
            stop = floor_cent((hi + lo) / 2)
            out["plan"] = plan_from(b.c, stop, float(cfg.get("target_r") or 2.0))
            if out["plan"] is None:
                out["status"] = "too_tight"
            break
    else:
        if now.time() > no_after:
            out["status"] = "expired"
        else:
            out["status"] = "waiting"
    if out["status"] == "waiting" and done:
        out["distance_pct"] = round(100 * (done[-1].c / hi - 1), 2)
    if out["plan"] and out["last"]:
        p = out["plan"]
        out["r_now"] = round((out["last"] - p["entry"]) / p["risk_per_share"], 2)
        trig_close = dt.datetime.combine(now.date(), clock.parse_hhmm(out["trigger"]["time"]), clock.NY)
        out["minutes_since_trigger"] = int((now - trig_close).total_seconds() // 60)
    return out


def rvol(intraday_60d: list[Bar], now: dt.datetime) -> float | None:
    """Volume so far today vs the average volume by the same time over the last 20 sessions."""
    days: dict[dt.date, list[Bar]] = {}
    for b in intraday_60d:
        days.setdefault(b.t.date(), []).append(b)
    today = days.pop(now.date(), [])
    if not today:
        return None
    cut = now.time()
    done = [b for b in today if (b.t + dt.timedelta(minutes=5)).time() <= cut]
    if not done:
        return None
    last_t = done[-1].t.time()
    vol = sum(b.v for b in done)
    past = [sum(b.v for b in bs if b.t.time() <= last_t) for d, bs in sorted(days.items())[-20:]
            if d.isoformat() not in clock.EARLY_CLOSES]
    past = [p for p in past if p > 0]
    if not past:
        return None
    return round(vol / statistics.mean(past), 2)


def rsi14(closes: list[float]) -> float | None:
    if len(closes) < 16:
        return None
    gains, losses = [], []
    for a, b in zip(closes[:-1], closes[1:]):
        d = b - a
        gains.append(max(d, 0))
        losses.append(max(-d, 0))
    ag = sum(gains[:14]) / 14
    al = sum(losses[:14]) / 14
    for g, l in zip(gains[14:], losses[14:]):
        ag = (ag * 13 + g) / 14
        al = (al * 13 + l) / 14
    if al == 0:
        return 100.0
    return round(100 - 100 / (1 + ag / al), 1)


def daily_setups(closes: list[float]) -> list[str]:
    """Setups on daily closes (the last close is the last COMPLETED session)."""
    tags: list[str] = []
    if len(closes) < 22:
        return tags
    last = closes[-1]
    if last > max(closes[-21:-1]):
        tags.append("20d breakout")
    ma_now = statistics.mean(closes[-20:])
    ma_prev = statistics.mean(closes[-21:-1])
    if closes[-2] < ma_prev and last > ma_now:
        tags.append("reclaimed 20d avg")
    if len(closes) >= 16:
        base = closes[-16:-6]
        flag = closes[-5:]
        if base[0] > 0 and base[-1] / base[0] > 1.10 and (max(flag) - min(flag)) / max(flag) < 0.05:
            tags.append("bull flag")
    r = rsi14(closes)
    r_prev = rsi14(closes[:-1])
    if r is not None and r < 30:
        tags.append("oversold")
    if r_prev is not None and r_prev < 30 and last > closes[-2]:
        tags.append("oversold bounce")
    return tags
