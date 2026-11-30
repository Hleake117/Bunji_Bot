"""New York market clock: sessions, holidays and early closes (NYSE 2026-2027)."""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")

HOLIDAYS = {
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19",
    "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
    "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
}
EARLY_CLOSES = {"2026-11-27", "2026-12-24", "2027-11-26"}  # 1:00 PM close

OPEN = dt.time(9, 30)
CLOSE = dt.time(16, 0)
EARLY_CLOSE = dt.time(13, 0)


def now() -> dt.datetime:
    return dt.datetime.now(NY)


def is_trading_day(d: dt.date) -> bool:
    return d.weekday() < 5 and d.isoformat() not in HOLIDAYS


def close_time(d: dt.date) -> dt.time:
    return EARLY_CLOSE if d.isoformat() in EARLY_CLOSES else CLOSE


def shift(t: dt.time, minutes: int) -> dt.time:
    base = dt.datetime.combine(dt.date(2000, 1, 1), t) + dt.timedelta(minutes=minutes)
    return base.time()


def parse_hhmm(s: str) -> dt.time:
    h, m = s.split(":")
    return dt.time(int(h), int(m))


def session_rules(d: dt.date, cfg: dict) -> dict:
    """Entry window and flat-by time for a day; early closes pull them in by 3 hours."""
    early = d.isoformat() in EARLY_CLOSES
    no_before = parse_hhmm(cfg.get("no_entries_before") or "09:45")
    no_after = parse_hhmm(cfg.get("no_entries_after") or "15:30")
    flat_by = parse_hhmm(cfg.get("flat_by") or "15:55")
    if early:
        no_after = shift(no_after, -180)
        flat_by = shift(flat_by, -180)
    return {
        "date": d.isoformat(),
        "trading_day": is_trading_day(d),
        "early_close": early,
        "open": OPEN.strftime("%H:%M"),
        "close": close_time(d).strftime("%H:%M"),
        "no_entries_before": no_before.strftime("%H:%M"),
        "no_entries_after": no_after.strftime("%H:%M"),
        "flat_by": flat_by.strftime("%H:%M"),
    }


def market_status(t: dt.datetime | None = None) -> dict:
    t = t or now()
    d = t.date()
    if not is_trading_day(d):
        state = "closed"
    elif t.time() < OPEN:
        state = "pre"
    elif t.time() < close_time(d):
        state = "open"
    else:
        state = "post"
    return {"now": t.isoformat(timespec="seconds"), "state": state, "date": d.isoformat(),
            "early_close": d.isoformat() in EARLY_CLOSES, "close": close_time(d).strftime("%H:%M")}


def last_trading_day(t: dt.datetime | None = None) -> dt.date:
    t = t or now()
    d = t.date()
    if t.time() < OPEN:
        d -= dt.timedelta(days=1)
    while not is_trading_day(d):
        d -= dt.timedelta(days=1)
    return d
