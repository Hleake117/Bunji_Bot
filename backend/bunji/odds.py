"""The odds engine ("time machine"): replays the rest of today 10,000 times from the stock's own
5-minute bars over the last ~60 days, and re-runs the same ORB rule on every past session.

A simulation built from recent bars, not a prediction.
"""
from __future__ import annotations

import datetime as dt
import random
import statistics

from . import clock
from .data import Bar, by_day

FULL_SESSION_BARS = 78  # 9:30-16:00 in 5-minute bars


def _ratio_pool(days: dict[dt.date, list[Bar]], before: dt.date) -> list[list[tuple]]:
    """Per past full session: each bar as (o, h, l, c) ratios to the previous bar's close."""
    pool = []
    for d, bs in sorted(days.items()):
        if d >= before or len(bs) != FULL_SESSION_BARS or d.isoformat() in clock.EARLY_CLOSES:
            continue
        rows = [None]
        for prev, b in zip(bs[:-1], bs[1:]):
            pc = prev.c
            rows.append((b.o / pc, b.h / pc, b.l / pc, b.c / pc))
        pool.append(rows)
    return pool


def _until_index(d: dt.date, until: dt.time) -> int:
    """Index of the last bar that closes at or before `until`."""
    close = min(until, clock.close_time(d))
    minutes = (close.hour * 60 + close.minute) - (9 * 60 + 30)
    return minutes // 5 - 1


def simulate(bars_60d: list[Bar], date: dt.date, entry: float, stop: float, target: float,
             entry_bar: int, until: dt.time, replays: int = 10_000, seed: int = 19,
             window: int = 2, cost_per_share: float = 0.0) -> dict:
    days = by_day(bars_60d)
    pool = _ratio_pool(days, date)
    if len(pool) < 20:
        raise ValueError(f"only {len(pool)} full past sessions; need 20")
    last = _until_index(date, until)
    if entry_bar >= last:
        raise ValueError("entry is at or after the flat-by time")
    risk = entry - stop
    rng = random.Random(seed)
    n_t = n_s = n_green = 0
    rs: list[float] = []
    closes: list[float] = []
    by_idx = {}
    for j in range(entry_bar + 1, last + 1):
        lo, hi = max(1, j - window), min(FULL_SESSION_BARS - 1, j + window)
        by_idx[j] = [s[k] for s in pool for k in range(lo, hi + 1)]
    for _ in range(replays):
        price = entry
        result = None
        for j in range(entry_bar + 1, last + 1):
            o, h, l, c = rng.choice(by_idx[j])
            bo, bh, bl, bc = price * o, price * h, price * l, price * c
            if bo <= stop or bl <= stop:  # gap or touch: stop first (conservative)
                result = "stop"
                break
            if bh >= target:
                result = "target"
                break
            price = bc
        if result == "stop":
            n_s += 1
            rs.append(-1.0)
            closes.append(stop)
        elif result == "target":
            n_t += 1
            n_green += 1
            rs.append((target - entry) / risk)
            closes.append(target)
        else:
            rs.append((price - entry) / risk)
            closes.append(price)
            if price > entry:
                n_green += 1
    closes.sort()
    target_r = (target - entry) / risk
    avg_r = statistics.mean(rs)
    cost_r = cost_per_share / risk if risk else 0
    hist = history(days, date, target_r, until)
    res = {
        "replays": replays, "seed": seed, "sessions": len(pool),
        "target_first": round(100 * n_t / replays, 1),
        "stop_first": round(100 * n_s / replays, 1),
        "neither": round(100 * (replays - n_t - n_s) / replays, 1),
        "green": round(100 * n_green / replays, 1),
        "avg_r": round(avg_r, 3), "cost_r": round(cost_r, 3), "net_r": round(avg_r - cost_r, 3),
        "close_median": round(closes[len(closes) // 2], 2),
        "close_p5": round(closes[int(len(closes) * 0.05)], 2),
        "close_p95": round(closes[int(len(closes) * 0.95)], 2),
        "until": until.strftime("%H:%M"),
        "history": hist,
    }
    res["verdict"] = verdict(res["target_first"], res["stop_first"], target_r)
    return res


def verdict(tf: float, sf: float, target_r: float) -> str:
    hit = tf + sf
    if hit <= 0:
        return "No replay hit the stop or the target: the closing price decides everything"
    need = 100 / (1 + target_r)
    got = 100 * tf / hit
    diff = got - need
    if abs(diff) < 5:
        return "Close to a coin flip" if abs(target_r - 1) < 1e-9 else "Close to break-even"
    side = "target" if diff > 0 else "stop"
    return ("Leans toward the " if abs(diff) < 15 else "Strongly toward the ") + side


def history(days: dict[dt.date, list[Bar]], before: dt.date, target_r: float, until: dt.time,
            or_bars: int = 3) -> dict:
    """The same ORB rule (midpoint stop, target_r target) on each past full session."""
    fired = t = s = n = 0
    rs = []
    for d, bs in sorted(days.items()):
        if d >= before or len(bs) != FULL_SESSION_BARS:
            continue
        hi = max(b.h for b in bs[:or_bars])
        lo = min(b.l for b in bs[:or_bars])
        stop = (hi + lo) / 2
        last = _until_index(d, until)
        entry = None
        for i in range(or_bars, last + 1):
            b = bs[i]
            if entry is None:
                close_t = (b.t + dt.timedelta(minutes=5)).time()
                if close_t >= dt.time(9, 45) and b.c > hi:
                    entry, risk = b.c, b.c - stop
                    target = entry + target_r * risk
                    fired += 1
                continue
            if b.l <= stop:
                s += 1
                rs.append(-1.0)
                break
            if b.h >= target:
                t += 1
                rs.append(target_r)
                break
        else:
            if entry is not None:
                n += 1
                rs.append((bs[last].c - entry) / risk)
    return {"fired": fired, "target": t, "stop": s, "neither": n,
            "avg_r": round(statistics.mean(rs), 3) if rs else None}
