"""Free Yahoo Finance chart data (unofficial, can lag) with a small in-memory TTL cache."""
from __future__ import annotations

import datetime as dt
import threading
import time
from dataclasses import dataclass

import httpx

from .clock import NY, OPEN, close_time

HOSTS = ("https://query2.finance.yahoo.com", "https://query1.finance.yahoo.com")
HEADERS = {"User-Agent": "Mozilla/5.0 (bunji-bot paper trading)"}


@dataclass(frozen=True)
class Bar:
    t: dt.datetime  # bar start, New York time
    o: float
    h: float
    l: float
    c: float
    v: float

    def as_dict(self) -> dict:
        return {"time": int(self.t.timestamp()), "t": self.t.isoformat(), "o": self.o, "h": self.h,
                "l": self.l, "c": self.c, "v": self.v}


class DataError(Exception):
    pass


_cache: dict[tuple, tuple[float, object]] = {}
_lock = threading.Lock()
_client = httpx.Client(timeout=20, headers=HEADERS, follow_redirects=True)


def _get_json(path: str, params: dict) -> dict:
    last = None
    for host in HOSTS:
        for attempt in range(2):
            try:
                r = _client.get(host + path, params=params)
                if r.status_code == 429 and attempt == 0:
                    time.sleep(3)
                    continue
                if r.status_code >= 500 or r.status_code == 429:
                    last = DataError(f"Yahoo {r.status_code}")
                    break
                r.raise_for_status()
                return r.json()
            except httpx.HTTPError as e:  # network problem: try the other host
                last = DataError(str(e))
                break
    raise last or DataError("Yahoo unavailable")


def chart_raw(symbol: str, rng: str, interval: str, ttl: float) -> dict:
    key = (symbol, rng, interval)
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]  # type: ignore[return-value]
    js = _get_json(f"/v8/finance/chart/{symbol}", {"range": rng, "interval": interval,
                                                    "includePrePost": "false"})
    res = (js.get("chart") or {}).get("result")
    if not res:
        err = (js.get("chart") or {}).get("error") or {}
        raise DataError(err.get("description") or f"no data for {symbol}")
    with _lock:
        _cache[key] = (time.time(), res[0])
    return res[0]


def bars(symbol: str, rng: str = "1d", interval: str = "5m", ttl: float = 30,
         regular_only: bool = True) -> list[Bar]:
    """Bars in New York time. Intraday bars are limited to the regular session and to the
    5/1-minute grid (Yahoo's live tick, e.g. 10:58:07, is dropped)."""
    r = chart_raw(symbol, rng, interval, ttl)
    ts = r.get("timestamp") or []
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    out: list[Bar] = []
    intraday = interval.endswith("m")
    step = int(interval[:-1]) if intraday else 0
    for i, t in enumerate(ts):
        o, h, l, c, v = (q.get(k, [None] * len(ts))[i] for k in ("open", "high", "low", "close", "volume"))
        if None in (o, h, l, c):
            continue
        tt = dt.datetime.fromtimestamp(t, NY)
        if intraday:
            if tt.second or tt.minute % step:
                continue
            if regular_only and not (OPEN <= tt.time() < close_time(tt.date())):
                continue
        out.append(Bar(tt, float(o), float(h), float(l), float(c), float(v or 0)))
    return out


def meta(symbol: str, ttl: float = 30) -> dict:
    r = chart_raw(symbol, "1d", "5m", ttl)
    m = r.get("meta") or {}
    return {"symbol": symbol, "price": m.get("regularMarketPrice"),
            "prev_close": m.get("chartPreviousClose") or m.get("previousClose"),
            "name": m.get("shortName") or m.get("longName") or symbol}


def completed(bs: list[Bar], minutes: int, at: dt.datetime) -> list[Bar]:
    """Only bars whose period has fully ended by `at`."""
    return [b for b in bs if b.t + dt.timedelta(minutes=minutes) <= at]


def by_day(bs: list[Bar]) -> dict[dt.date, list[Bar]]:
    out: dict[dt.date, list[Bar]] = {}
    for b in bs:
        out.setdefault(b.t.date(), []).append(b)
    return out
