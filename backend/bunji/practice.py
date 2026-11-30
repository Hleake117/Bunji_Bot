"""Practice replay: trade a past session candle by candle with the same rules as paper trading.

The client gets the whole day's 5-minute bars but shows them one at a time. When you buy, the
server sizes and risk-checks the trade as of that bar's close, then plays it out on the bars that
follow (gap through the stop fills at the open, a bar touching both stop and target counts as the
stop, out at the close of the last bar before the flat-by time). The client reveals that result
only when the replay reaches the exit bar.
"""
from __future__ import annotations

import datetime as dt
import math
import random
import sqlite3
import threading

from . import clock, config, data, risk, strategy

SCHEMA = """
CREATE TABLE IF NOT EXISTS practice (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
  symbol TEXT NOT NULL, day TEXT NOT NULL, entry_time TEXT NOT NULL, entry REAL NOT NULL, stop REAL NOT NULL,
  target REAL NOT NULL, qty INTEGER NOT NULL, exit_time TEXT NOT NULL, exit REAL NOT NULL, reason TEXT NOT NULL,
  r REAL, pnl REAL NOT NULL, on_signal INTEGER NOT NULL, setup TEXT);
"""


class Practice:
    def __init__(self, path=None, bars_fn=None, cfg_fn=config.load):
        self.db = sqlite3.connect(str(path or config.DB_PATH), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()
        self.bars_fn = bars_fn or (lambda s: data.bars(s, "60d", "5m", ttl=1800))
        self.cfg_fn = cfg_fn

    # ---------- days ----------
    def days(self, symbol: str) -> list[str]:
        """Complete past sessions with a full set of bars, newest first (today excluded)."""
        today = clock.now().date()
        out = []
        for d, bs in data.by_day(self.bars_fn(symbol.upper())).items():
            if d < today and len(bs) >= 40 and bs[0].t.time() == clock.OPEN:  # 40: early-close days count
                out.append(d.isoformat())
        return sorted(out, reverse=True)

    def random_pick(self, symbols: list[str]) -> dict:
        rnd = random.Random()
        for sym in rnd.sample(symbols, min(len(symbols), 8)):
            try:
                ds = self.days(sym)
            except data.DataError:
                continue
            if ds:
                return {"symbol": sym, "date": rnd.choice(ds)}
        raise ValueError("no practice days available right now")

    def session(self, symbol: str, day: str) -> dict:
        symbol = symbol.upper()
        d = dt.date.fromisoformat(day)
        bs = data.by_day(self.bars_fn(symbol)).get(d)
        if not bs:
            raise ValueError(f"no bars for {symbol} on {day}")
        cfg = self.cfg_fn()
        rules = clock.session_rules(d, cfg)
        end = dt.datetime.combine(d, clock.close_time(d), clock.NY)
        o = strategy.orb(bs, end, cfg, int(cfg.get("or_minutes", 15)))
        prev = [b for b in self.bars_fn(symbol) if b.t.date() < d]
        return {"symbol": symbol, "date": day, "bars": [b.as_dict() for b in bs], "session": rules,
                "prev_close": prev[-1].c if prev else None,
                "or_bars": int(cfg.get("or_minutes", 15)) // 5, "or_high": o["or_high"], "or_low": o["or_low"],
                "trigger": o["trigger"], "plan": o["plan"], "rules": {
                    "max_loss": cfg["max_loss_per_trade_usd"], "min_rr": cfg.get("min_reward_risk"),
                    "target_r": cfg.get("target_r", 2.0)}}

    # ---------- a practice trade ----------
    def trade(self, symbol: str, day: str, bar_index: int, stop: float, target: float | None = None,
              record: bool = True, target_r: float | None = None) -> dict:
        """Buy at the close of bar `bar_index`. Give `target`, or `target_r` to set it that many R
        above the actual fill (so slippage doesn't shave the reward:risk under your minimum)."""
        symbol = symbol.upper()
        d = dt.date.fromisoformat(day)
        bs = data.by_day(self.bars_fn(symbol)).get(d) or []
        if not 0 <= bar_index < len(bs):
            raise ValueError("that bar is not in this session")
        cfg = self.cfg_fn()
        rules = clock.session_rules(d, cfg)
        b = bs[bar_index]
        at = b.t + dt.timedelta(minutes=5)            # you buy at that bar's close
        slip = cfg.get("sim_half_spread", 0.01) + b.c * cfg.get("sim_slippage_bps", 2.0) / 10_000
        entry = round(b.c + slip, 4)
        if target_r:
            # round UP to the cent so reward:risk never lands a hair under target_r
            target = math.ceil(round((entry + target_r * (entry - stop)) * 100, 6)) / 100 if entry > stop else entry
        if target is None:
            raise ValueError("give a target or target_r")
        budget = float(cfg["budget"])
        sz = risk.size(cfg, entry, stop, budget)
        chk = risk.check(cfg, entry=entry, stop=stop, target=target, shares=sz["shares"], cash=budget,
                         today_entries=0, today_risk=0, now=at, open_symbols=set(), symbol=symbol)
        base = {"symbol": symbol, "date": day, "entry_bar": bar_index, "entry_time": at.strftime("%H:%M"),
                "entry": round(entry, 2), "stop": stop, "target": target, "qty": sz["shares"],
                "sizing": sz, "risk": chk, "max_loss": round(sz["shares"] * (entry - stop), 2)}
        if not chk["ok"]:
            return {"ok": False, **base}

        flat = dt.datetime.combine(d, clock.parse_hhmm(rules["flat_by"]), clock.NY)
        exit_px, reason, exit_i = None, None, None
        for i in range(bar_index + 1, len(bs)):
            x = bs[i]
            if x.t + dt.timedelta(minutes=5) > flat:
                break
            s = cfg.get("sim_half_spread", 0.01) + stop * cfg.get("sim_slippage_bps", 2.0) / 10_000
            if x.o <= stop:
                exit_px, reason = x.o - s, "stop (gap)"
            elif x.l <= stop:
                exit_px, reason = stop - s, "stop"
            elif x.h >= target:
                exit_px, reason = max(target, x.o), "target"
            if reason:
                exit_i = i
                break
        if reason is None:  # flat by close: the last bar that ends by the flat-by time
            last_i = max(i for i in range(len(bs)) if bs[i].t + dt.timedelta(minutes=5) <= flat)
            last_i = max(last_i, bar_index)
            x = bs[last_i]
            exit_px = x.c - (cfg.get("sim_half_spread", 0.01) + x.c * cfg.get("sim_slippage_bps", 2.0) / 10_000)
            reason, exit_i = "flat by close", last_i
        exit_px = round(exit_px, 4)
        fees = 2 * float(cfg.get("sim_commission", 0))
        pnl = round(sz["shares"] * (exit_px - entry) - fees, 2)
        r = round(pnl / (sz["shares"] * (entry - stop)), 3) if sz["shares"] else None
        exit_t = (bs[exit_i].t + dt.timedelta(minutes=5)).strftime("%H:%M")
        sess = strategy.orb(bs, dt.datetime.combine(d, clock.close_time(d), clock.NY), cfg,
                            int(cfg.get("or_minutes", 15)))
        on_signal = bool(sess["trigger"] and sess["trigger"]["bar_index"] == bar_index)
        out = {"ok": True, **base, "exit": round(exit_px, 2), "exit_bar": exit_i, "exit_time": exit_t,
               "reason": reason, "pnl": pnl, "r": r, "on_signal": on_signal}
        if record:
            with self.lock:
                cur = self.db.execute(
                    "INSERT INTO practice (created_at, symbol, day, entry_time, entry, stop, target, qty, exit_time,"
                    " exit, reason, r, pnl, on_signal, setup) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (clock.now().isoformat(timespec="seconds"), symbol, day, out["entry_time"], out["entry"], stop,
                     target, sz["shares"], exit_t, out["exit"], reason, r, pnl, int(on_signal),
                     "ORB 15m" if on_signal else "own"))
                self.db.commit()
                out["id"] = cur.lastrowid
        return out

    def history(self, limit: int = 100) -> dict:
        with self.lock:
            rows = [dict(r) for r in self.db.execute("SELECT * FROM practice ORDER BY id DESC LIMIT ?", (limit,))]
        rs = [r["r"] for r in rows if r["r"] is not None]
        wins = [x for x in rs if x > 0]
        losses = [x for x in rs if x <= 0]
        by = {}
        for key, sel in (("on_signal", lambda r: r["on_signal"]), ("own", lambda r: not r["on_signal"])):
            sub = [r["r"] for r in rows if sel(r) and r["r"] is not None]
            by[key] = {"trades": len(sub), "avg_r": round(sum(sub) / len(sub), 3) if sub else None,
                       "win_rate": round(100 * sum(1 for x in sub if x > 0) / len(sub), 1) if sub else None}
        return {"trades": rows, "summary": {
            "trades": len(rs), "win_rate": round(100 * len(wins) / len(rs), 1) if rs else None,
            "avg_r": round(sum(rs) / len(rs), 3) if rs else None,
            "avg_win_r": round(sum(wins) / len(wins), 3) if wins else None,
            "avg_loss_r": round(sum(losses) / len(losses), 3) if losses else None,
            "total_r": round(sum(rs), 2), "pnl": round(sum(r["pnl"] for r in rows), 2), "by_entry": by}}

    def clear(self) -> None:
        with self.lock:
            self.db.execute("DELETE FROM practice")
            self.db.commit()
