"""Scans a liquid universe for ORB triggers and daily setups, and reads the market's mood."""
from __future__ import annotations

import datetime as dt
import statistics
import threading
from concurrent.futures import ThreadPoolExecutor

from . import clock, config, data, strategy

# Liquid US names: large caps plus the most-traded mid caps. Editable in trader/universe_app.txt.
DEFAULT_UNIVERSE = """
AAPL MSFT NVDA AMZN GOOGL META TSLA AVGO AMD NFLX ORCL CRM ADBE INTC QCOM MU TXN AMAT LRCX KLAC
MRVL ARM SMCI PLTR SNOW CRWD PANW ZS NET DDOG MDB SHOP UBER ABNB DASH SPOT RDDT COIN HOOD MSTR
SOFI PYPL SQ AFRM JPM BAC WFC C GS MS SCHW AXP V MA BLK BX KKR
UNH LLY JNJ PFE MRK ABBV AMGN GILD BMY CVS ELV HUM MDT ISRG VRTX REGN
WMT COST TGT HD LOW NKE SBUX MCD CMG LULU DIS CMCSA T VZ TMUS
XOM CVX COP OXY SLB EOG DVN FCX NEM
BA CAT DE GE HON LMT RTX UPS FDX
F GM RIVN LCID NIO BABA PDD JD
TSM ASML SNDK WDC STX DELL HPE HPQ IBM NOW INTU TEAM
""".split()

MARKET = ["SPY", "QQQ", "IWM", "^VIX"]
SECTORS = {"XLK": "Tech", "SMH": "Semis", "XLF": "Financials", "XLV": "Health care", "XLY": "Discretionary",
           "XLP": "Staples", "XLE": "Energy", "XLI": "Industrials", "XLB": "Materials", "XLU": "Utilities",
           "XLRE": "Real estate", "XLC": "Communication"}

UNIVERSE_FILE = config.TRADER / "universe_app.txt"


def universe() -> list[str]:
    if UNIVERSE_FILE.exists():
        syms = [s.strip().upper() for s in UNIVERSE_FILE.read_text(encoding="utf-8").split() if s.strip()]
        if syms:
            return list(dict.fromkeys(syms))
    return list(dict.fromkeys(DEFAULT_UNIVERSE))


def save_universe(symbols: list[str]) -> list[str]:
    clean = [s.strip().upper() for s in symbols if s.strip().replace(".", "").replace("-", "").isalnum()]
    UNIVERSE_FILE.write_text("\n".join(dict.fromkeys(clean)) + "\n", encoding="utf-8")
    return universe()


def _trend(symbol: str) -> dict:
    daily = data.bars(symbol, "6mo", "1d", ttl=600, regular_only=False)
    m = data.meta(symbol, ttl=30)
    closes = [b.c for b in daily]
    last = m["price"] or closes[-1]
    today = clock.now().date()
    # daily bars include today's partial bar during the session: compare against completed sessions
    done = closes[:-1] if daily and daily[-1].t.date() == today else closes
    prev = done[-1]
    ma20 = statistics.mean(done[-20:])
    ma50 = statistics.mean(done[-50:])
    out = {"symbol": symbol, "last": round(last, 2), "day_pct": round(100 * (last / prev - 1), 2),
           "vs_ma20_pct": round(100 * (last / ma20 - 1), 2), "vs_ma50_pct": round(100 * (last / ma50 - 1), 2),
           "five_day_pct": round(100 * (last / done[-5] - 1), 2) if len(done) >= 5 else None}
    if not symbol.startswith("^"):
        try:
            intr = data.bars(symbol, "1d", "5m", ttl=30)
            vol = sum(b.v for b in intr)
            if vol:
                out["vwap"] = round(sum(((b.h + b.l + b.c) / 3) * b.v for b in intr) / vol, 2)
                out["above_vwap"] = last > out["vwap"]
        except data.DataError:
            pass
    return out


def market_overview() -> dict:
    with ThreadPoolExecutor(8) as ex:
        idx = list(ex.map(_safe(_trend), MARKET))
        sec = list(ex.map(_safe(_trend), SECTORS))
    for s in sec:
        if s:
            s["name"] = SECTORS[s["symbol"]]
    idx = [i for i in idx if i]
    sec = sorted([s for s in sec if s], key=lambda s: s["day_pct"], reverse=True)
    spy = next((i for i in idx if i["symbol"] == "SPY"), None)
    qqq = next((i for i in idx if i["symbol"] == "QQQ"), None)
    vix = next((i for i in idx if i["symbol"] == "^VIX"), None)
    notes = []
    if spy and qqq:
        up = sum(1 for i in (spy, qqq) if i["vs_ma20_pct"] > 0 and i.get("above_vwap"))
        down = sum(1 for i in (spy, qqq) if i["vs_ma20_pct"] < 0 and i.get("above_vwap") is False)
        regime = "risk-on" if up == 2 else "risk-off" if down == 2 else "mixed"
    else:
        regime = "unknown"
    if vix:
        if vix["last"] >= 25:
            notes.append(f"VIX {vix['last']}: high volatility, wider swings, stops get hit more")
        elif vix["last"] <= 15:
            notes.append(f"VIX {vix['last']}: calm tape")
    if regime == "risk-off":
        notes.append("SPY and QQQ below their 20-day average and VWAP: breakouts fail more often")
    return {"as_of": clock.now().isoformat(timespec="seconds"), "regime": regime, "indexes": idx,
            "sectors": sec, "notes": notes}


def _safe(fn):
    def wrap(*a):
        try:
            return fn(*a)
        except Exception:  # one bad symbol must not sink the overview
            return None
    return wrap


class Scanner:
    """Holds the latest scan. Runs on demand and every few minutes during the session."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.done.set()
        self.running = False
        self.result: dict = {"as_of": None, "rows": [], "scanned": 0, "failed": 0}

    def scan(self) -> dict:
        with self.lock:
            busy = self.running
            if not busy:
                self.running = True
                self.done.clear()
        if busy:  # a scan is already under way: wait for it instead of starting another
            self.done.wait(timeout=300)
            return self.result
        try:
            cfg = config.load()
            now = clock.now()
            syms = universe()
            with ThreadPoolExecutor(8) as ex:
                rows = list(ex.map(lambda s: self._one(s, now, cfg), syms))
            ok = [r for r in rows if r and not r.get("error")]
            order = {"triggered": 0, "waiting": 1, "forming": 2, "expired": 3, "too_tight": 4, "no_data": 5}
            ok.sort(key=lambda r: (order.get(r["status"], 9), -(r.get("dollar_volume") or 0)))
            self.result = {"as_of": now.isoformat(timespec="seconds"), "rows": ok, "scanned": len(syms),
                           "failed": len(syms) - len(ok), "session": clock.session_rules(now.date(), cfg)}
            return self.result
        finally:
            self.running = False
            self.done.set()

    def _one(self, sym: str, now: dt.datetime, cfg: dict) -> dict | None:
        try:
            daily = data.bars(sym, "3mo", "1d", ttl=3600, regular_only=False)
            closes_done = [b.c for b in daily if b.t.date() < now.date()]
            prev = closes_done[-1] if closes_done else None
            last_vol = daily[-2].v if len(daily) >= 2 and daily[-1].t.date() == now.date() else (daily[-1].v if daily else 0)
            row: dict = {"symbol": sym, "prev_close": prev, "daily_setups": strategy.daily_setups(closes_done),
                         "rsi": strategy.rsi14(closes_done)}
            status = clock.market_status(now)
            if status["state"] in ("open", "post") and clock.is_trading_day(now.date()):
                today = [b for b in data.bars(sym, "1d", "5m", ttl=45) if b.t.date() == now.date()]
                o = strategy.orb(today, now, cfg, int(cfg.get("or_minutes", 15)))
                row.update(o)
                vol_today = sum(b.v for b in today)
                row["dollar_volume"] = round(vol_today * (o["last"] or 0))
                if o["status"] in ("triggered", "waiting") and o["last"]:
                    try:
                        row["rvol"] = strategy.rvol(data.bars(sym, "60d", "5m", ttl=1800), now)
                    except data.DataError:
                        row["rvol"] = None
            else:
                row.update(status="closed" if status["state"] == "closed" else "pre", last=prev)
                row["dollar_volume"] = round((prev or 0) * last_vol)
            if row.get("last") and prev:
                row["day_pct"] = round(100 * (row["last"] / prev - 1), 2)
            return row
        except Exception as e:
            return {"symbol": sym, "error": str(e)}


scanner = Scanner()
