"""Paper-trading simulator: fake money, live (free, possibly delayed) prices.

Orders behave like broker bracket orders:
  * market buy  -> fills at the latest price + half spread + slippage
  * limit buy   -> fills on the first completed 1-minute bar after the order whose low reaches the
                   limit, at min(limit, that bar's open); expires at the entry cut-off if unfilled
  * open trade  -> on each completed 1-minute bar after the fill: a gap or touch through the stop
                   exits at the stop (or the open, if it gapped) minus spread and slippage; else a
                   high at or above the target exits at the target. A bar that touches both counts
                   as the stop (conservative).
  * flat by     -> anything still open at the flat-by time is sold at the latest price.
All fill rules are deterministic, so a replay gives the same answer.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import sqlite3
import statistics
import threading
from typing import Callable

from . import clock, config, data, risk

SCHEMA = """
CREATE TABLE IF NOT EXISTS account (id INTEGER PRIMARY KEY CHECK (id = 1), starting_cash REAL NOT NULL,
  cash REAL NOT NULL, created_at TEXT NOT NULL, auto_enabled INTEGER NOT NULL DEFAULT 0,
  auto_require_edge INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL,
  qty INTEGER NOT NULL, type TEXT NOT NULL, limit_price REAL, stop REAL NOT NULL, target REAL NOT NULL,
  status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, source TEXT NOT NULL,
  setup TEXT, note TEXT, odds TEXT, plan_entry REAL);
CREATE TABLE IF NOT EXISTS trades (id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL,
  symbol TEXT NOT NULL, qty INTEGER NOT NULL, entry_time TEXT NOT NULL, entry_price REAL NOT NULL,
  stop REAL NOT NULL, target REAL NOT NULL, risk_per_share REAL NOT NULL, exit_time TEXT, exit_price REAL,
  exit_reason TEXT, pnl REAL, r_multiple REAL, status TEXT NOT NULL, source TEXT NOT NULL, setup TEXT,
  odds TEXT, fees REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL,
  message TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS feed (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL,
  symbol TEXT, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS feed_kind_symbol ON feed (kind, symbol, at);
"""
# Feed kinds: signal (ORB triggered), entry (paper buy filled), exit (target / stop / flat / manual),
# skip (auto-trader passed on a signal), expire (limit order never filled).

# Price source: (symbol) -> latest price, and (symbol) -> today's 1-minute bars. Swappable in tests.
PriceFn = Callable[[str], float]
BarsFn = Callable[[str], list]


def live_price(symbol: str) -> float:
    bs = data.bars(symbol, "1d", "1m", ttl=10)
    if bs:
        return bs[-1].c
    p = data.meta(symbol, ttl=10)["price"]
    if p is None:
        raise data.DataError(f"no price for {symbol}")
    return float(p)


def live_bars_1m(symbol: str) -> list:
    # 5 days so a trade left open while the app was closed is still settled on the real bars
    return data.bars(symbol, "5d", "1m", ttl=10)


class Paper:
    def __init__(self, path=None, price_fn: PriceFn = live_price, bars_fn: BarsFn = live_bars_1m,
                 now_fn: Callable[[], dt.datetime] = clock.now, cfg_fn: Callable[[], dict] = config.load):
        self.db = sqlite3.connect(str(path or config.DB_PATH), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()
        self.price_fn, self.bars_fn, self.now_fn, self.cfg_fn = price_fn, bars_fn, now_fn, cfg_fn
        if not self.db.execute("SELECT 1 FROM account").fetchone():
            self.reset()

    # ---------- helpers ----------
    def _now(self) -> dt.datetime:
        return self.now_fn()

    def _iso(self, t: dt.datetime | None = None) -> str:
        return (t or self._now()).isoformat(timespec="seconds")

    def log(self, kind: str, message: str) -> None:
        self.db.execute("INSERT INTO events (at, kind, message) VALUES (?,?,?)", (self._iso(), kind, message))

    def feed_add(self, kind: str, symbol: str | None, data: dict, at: dt.datetime | None = None) -> None:
        self.db.execute("INSERT INTO feed (at, kind, symbol, data) VALUES (?,?,?,?)",
                        (self._iso(at), kind, symbol, json.dumps(data)))

    def feed(self, after: int = 0, limit: int = 100) -> list[dict]:
        """Newest first by event time. `after` returns only items with a larger id (for polling)."""
        with self.lock:
            rows = self.db.execute("SELECT * FROM feed WHERE id > ? ORDER BY at DESC, id DESC LIMIT ?",
                                   (after, max(1, min(limit, 500)))).fetchall()
        return [{"id": r["id"], "at": r["at"], "kind": r["kind"], "symbol": r["symbol"], **json.loads(r["data"])}
                for r in rows]

    def has_feed(self, kind: str, symbol: str, day: dt.date) -> bool:
        return bool(self.db.execute("SELECT 1 FROM feed WHERE kind = ? AND symbol = ? AND substr(at,1,10) = ?",
                                    (kind, symbol, day.isoformat())).fetchone())

    def account(self) -> dict:
        return dict(self.db.execute("SELECT * FROM account WHERE id = 1").fetchone())

    def reset(self, starting_cash: float | None = None) -> None:
        with self.lock:
            cash = float(starting_cash or self.cfg_fn().get("budget", 5000))
            self.db.executescript("DELETE FROM orders; DELETE FROM trades; DELETE FROM events; DELETE FROM feed;"
                                  " DELETE FROM account;")
            self.db.execute("INSERT INTO account (id, starting_cash, cash, created_at) VALUES (1,?,?,?)",
                            (cash, cash, self._iso()))
            self.log("reset", f"paper account reset to ${cash:,.2f}")
            self.db.commit()

    def set_auto(self, enabled: bool, require_edge: bool) -> dict:
        with self.lock:
            self.db.execute("UPDATE account SET auto_enabled = ?, auto_require_edge = ? WHERE id = 1",
                            (int(enabled), int(require_edge)))
            self.log("auto", f"auto-trader {'ON' if enabled else 'OFF'}"
                             f"{' (only trades with a positive edge after costs)' if require_edge and enabled else ''}")
            self.db.commit()
        return self.account()

    def _slip(self, cfg: dict, price: float) -> float:
        return cfg.get("sim_half_spread", 0.01) + price * cfg.get("sim_slippage_bps", 2.0) / 10_000

    def today_stats(self) -> dict:
        today = self._now().date().isoformat()
        rows = self.db.execute("SELECT qty, risk_per_share FROM trades WHERE substr(entry_time,1,10) = ?",
                               (today,)).fetchall()
        pend = self.db.execute("SELECT qty, COALESCE(limit_price, plan_entry) AS e, stop FROM orders "
                               "WHERE status = 'pending' AND substr(created_at,1,10) = ?", (today,)).fetchall()
        risk_used = sum(r["qty"] * r["risk_per_share"] for r in rows) + sum(p["qty"] * (p["e"] - p["stop"]) for p in pend)
        return {"entries": len(rows) + len(pend), "risk_used": round(risk_used, 2)}

    def _busy_symbols(self) -> set[str]:
        a = {r[0] for r in self.db.execute("SELECT symbol FROM trades WHERE status = 'open'")}
        b = {r[0] for r in self.db.execute("SELECT symbol FROM orders WHERE status = 'pending'")}
        return a | b

    def _reserved_cash(self) -> float:
        return sum(r[0] * r[1] for r in self.db.execute(
            "SELECT qty, limit_price FROM orders WHERE status = 'pending' AND type = 'limit'"))

    # ---------- orders ----------
    def preview(self, symbol: str, stop: float, target: float | None, order_type: str = "market",
                limit_price: float | None = None, qty: int | None = None, target_r: float | None = None) -> dict:
        """`target_r` sets the target that many R above the expected fill instead of a fixed price,
        so spread and slippage don't shave reward:risk under your minimum."""
        cfg = self.cfg_fn()
        symbol = symbol.upper()
        last = self.price_fn(symbol)
        entry = float(limit_price) if order_type == "limit" else last + self._slip(cfg, last)
        if target_r:
            # round UP to the cent: rounding down would leave reward:risk a hair under target_r
            target = math.ceil(round((entry + target_r * (entry - stop)) * 100, 6)) / 100 if entry > stop else entry
        if target is None:
            raise ValueError("give a target or target_r")
        cash = self.account()["cash"] - self._reserved_cash()
        sz = risk.size(cfg, entry, stop, cash)
        shares = int(qty) if qty else sz["shares"]
        ts = self.today_stats()
        chk = risk.check(cfg, entry=entry, stop=stop, target=target, shares=shares, cash=cash,
                         today_entries=ts["entries"], today_risk=ts["risk_used"], now=self._now(),
                         open_symbols=self._busy_symbols(), symbol=symbol)
        return {"symbol": symbol, "type": order_type, "last": round(last, 2), "entry": round(entry, 2),
                "stop": stop, "target": target, "qty": shares, "sizing": sz, "risk": chk,
                "max_loss": round(shares * (entry - stop), 2),
                "reward_risk": round((target - entry) / (entry - stop), 2) if entry > stop else None}

    def place(self, symbol: str, stop: float, target: float | None, order_type: str = "market",
              limit_price: float | None = None, qty: int | None = None, source: str = "manual",
              setup: str | None = None, odds: dict | None = None, note: str | None = None,
              target_r: float | None = None) -> dict:
        with self.lock:
            pv = self.preview(symbol, stop, target, order_type, limit_price, qty, target_r)
            if not pv["risk"]["ok"]:
                return {"ok": False, "preview": pv}
            target = pv["target"]
            now = self._iso()
            cur = self.db.execute(
                "INSERT INTO orders (symbol, qty, type, limit_price, stop, target, status, created_at, updated_at,"
                " source, setup, note, odds, plan_entry) VALUES (?,?,?,?,?,?, 'pending', ?,?,?,?,?,?,?)",
                (pv["symbol"], pv["qty"], order_type, limit_price, stop, target, now, now, source, setup, note,
                 json.dumps(odds) if odds else None, pv["entry"]))
            oid = cur.lastrowid
            self.log("order", f"{source} {order_type} buy {pv['qty']} {pv['symbol']}"
                              f"{f' @ {limit_price}' if limit_price else ''}, stop {stop}, target {target}")
            if order_type == "market":
                self._fill(oid, pv["entry"], self._now())
            self.db.commit()
            return {"ok": True, "order_id": oid, "preview": pv}

    def cancel(self, order_id: int) -> bool:
        with self.lock:
            n = self.db.execute("UPDATE orders SET status = 'cancelled', updated_at = ? WHERE id = ? AND "
                                "status = 'pending'", (self._iso(), order_id)).rowcount
            if n:
                self.log("cancel", f"order #{order_id} cancelled")
            self.db.commit()
            return bool(n)

    def _fill(self, order_id: int, price: float, at: dt.datetime) -> None:
        o = self.db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        cfg = self.cfg_fn()
        fee = float(cfg.get("sim_commission", 0))
        price = round(price, 4)
        self.db.execute("UPDATE orders SET status = 'filled', updated_at = ? WHERE id = ?", (self._iso(at), order_id))
        self.db.execute(
            "INSERT INTO trades (order_id, symbol, qty, entry_time, entry_price, stop, target, risk_per_share,"
            " status, source, setup, odds, fees) VALUES (?,?,?,?,?,?,?,?, 'open', ?,?,?,?)",
            (order_id, o["symbol"], o["qty"], self._iso(at), price, o["stop"], o["target"],
             round(price - o["stop"], 4), o["source"], o["setup"], o["odds"], fee))
        self.db.execute("UPDATE account SET cash = cash - ? WHERE id = 1", (o["qty"] * price + fee,))
        self.log("fill", f"bought {o['qty']} {o['symbol']} @ {price:.2f}")
        od = json.loads(o["odds"]) if o["odds"] else None
        self.feed_add("entry", o["symbol"], {
            "qty": o["qty"], "price": price, "stop": o["stop"], "target": o["target"], "source": o["source"],
            "setup": o["setup"], "risk_usd": round(o["qty"] * (price - o["stop"]), 2),
            "target_first": od.get("target_first") if od else None, "net_r": od.get("net_r") if od else None}, at)

    def _exit(self, trade: sqlite3.Row, price: float, at: dt.datetime, reason: str) -> None:
        cfg = self.cfg_fn()
        fee = float(cfg.get("sim_commission", 0))
        price = round(price, 4)
        fees = trade["fees"] + fee
        pnl = round(trade["qty"] * (price - trade["entry_price"]) - fees, 2)
        r = round(pnl / (trade["qty"] * trade["risk_per_share"]), 3) if trade["risk_per_share"] > 0 else None
        self.db.execute("UPDATE trades SET exit_time = ?, exit_price = ?, exit_reason = ?, pnl = ?, r_multiple = ?,"
                        " status = 'closed', fees = ? WHERE id = ?",
                        (self._iso(at), price, reason, pnl, r, fees, trade["id"]))
        self.db.execute("UPDATE account SET cash = cash + ? WHERE id = 1", (trade["qty"] * price - fee,))
        r_txt = f" ({r:+.2f}R)" if r is not None else ""
        self.log("exit", f"sold {trade['qty']} {trade['symbol']} @ {price:.2f} ({reason}): "
                         f"{'+' if pnl >= 0 else ''}{pnl:.2f}{r_txt}")
        self.feed_add("exit", trade["symbol"], {
            "qty": trade["qty"], "entry": trade["entry_price"], "price": price, "reason": reason, "pnl": pnl,
            "r": r, "source": trade["source"], "setup": trade["setup"], "entry_time": trade["entry_time"]}, at)

    def close_trade(self, trade_id: int, reason: str = "manual") -> bool:
        with self.lock:
            t = self.db.execute("SELECT * FROM trades WHERE id = ? AND status = 'open'", (trade_id,)).fetchone()
            if not t:
                return False
            cfg = self.cfg_fn()
            last = self.price_fn(t["symbol"])
            self._exit(t, last - self._slip(cfg, last), self._now(), reason)
            self.db.commit()
            return True

    # ---------- the engine ----------
    def tick(self) -> list[str]:
        """Advance every pending order and open trade against the latest completed 1-minute bars."""
        with self.lock:
            now = self._now()
            cfg = self.cfg_fn()
            rules = clock.session_rules(now.date(), cfg)
            no_after = clock.parse_hhmm(rules["no_entries_after"])
            before = self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]

            for o in self.db.execute("SELECT * FROM orders WHERE status = 'pending'").fetchall():
                created = dt.datetime.fromisoformat(o["created_at"])
                if created.date() < now.date() or now.time() > no_after:
                    self.db.execute("UPDATE orders SET status = 'expired', updated_at = ? WHERE id = ?",
                                    (self._iso(), o["id"]))
                    self.log("expire", f"order #{o['id']} {o['symbol']} expired unfilled")
                    self.feed_add("expire", o["symbol"], {"qty": o["qty"], "limit": o["limit_price"],
                                                          "source": o["source"]})
                    continue
                for b in self._bars_after(o["symbol"], created, now):
                    if b.l <= o["limit_price"]:
                        self._fill(o["id"], min(o["limit_price"], b.o), b.t + dt.timedelta(minutes=1))
                        break

            for t in self.db.execute("SELECT * FROM trades WHERE status = 'open'").fetchall():
                entered = dt.datetime.fromisoformat(t["entry_time"])
                day_rules = clock.session_rules(entered.date(), cfg)
                day_flat = dt.datetime.combine(entered.date(), clock.parse_hhmm(day_rules["flat_by"]), clock.NY)
                done = False
                last_bar = None
                for b in self._bars_after(t["symbol"], entered, now):
                    bar_end = b.t + dt.timedelta(minutes=1)
                    if bar_end > day_flat:
                        break
                    last_bar = b
                    slip = self._slip(cfg, t["stop"])
                    if b.o <= t["stop"]:
                        self._exit(t, b.o - slip, bar_end, "stop (gap)")
                        done = True
                    elif b.l <= t["stop"]:
                        self._exit(t, t["stop"] - slip, bar_end, "stop")
                        done = True
                    elif b.h >= t["target"]:
                        self._exit(t, max(t["target"], b.o), bar_end, "target")  # a gap above fills at the open
                        done = True
                    if done:
                        break
                if not done and now >= day_flat:
                    # out at the flat-by time: the close of the last bar before it (or the latest price)
                    px = last_bar.c if last_bar else self.price_fn(t["symbol"])
                    self._exit(t, px - self._slip(cfg, px), day_flat, "flat by close")
            self.db.commit()
            after = self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            return [r[0] for r in self.db.execute("SELECT message FROM events WHERE id > ? ORDER BY id",
                                                  (before,))] if after > before else []

    def _bars_after(self, symbol: str, start: dt.datetime, now: dt.datetime) -> list:
        """Completed 1-minute bars that start at or after the minute following `start`."""
        first = start.replace(second=0, microsecond=0) + dt.timedelta(minutes=1)
        return [b for b in self.bars_fn(symbol) if b.t >= first and b.t + dt.timedelta(minutes=1) <= now]

    # ---------- reporting ----------
    def snapshot(self) -> dict:
        with self.lock:
            acct = self.account()
            open_trades = [dict(r) for r in self.db.execute("SELECT * FROM trades WHERE status = 'open' ORDER BY id")]
            equity = acct["cash"]
            for t in open_trades:
                try:
                    last = self.price_fn(t["symbol"])
                except Exception:
                    last = t["entry_price"]
                t["last"] = round(last, 2)
                t["unrealized"] = round(t["qty"] * (last - t["entry_price"]), 2)
                t["r_now"] = round((last - t["entry_price"]) / t["risk_per_share"], 2) if t["risk_per_share"] else None
                equity += t["qty"] * last
            pending = [dict(r) for r in self.db.execute("SELECT * FROM orders WHERE status = 'pending' ORDER BY id")]
            closed = [dict(r) for r in self.db.execute("SELECT * FROM trades WHERE status = 'closed' ORDER BY exit_time DESC")]
            events = [dict(r) for r in self.db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 60")]
            for row in open_trades + closed:
                row["odds"] = json.loads(row["odds"]) if row.get("odds") else None
            return {"account": {**acct, "equity": round(equity, 2),
                                "pnl_total": round(equity - acct["starting_cash"], 2)},
                    "open": open_trades, "pending": pending, "closed": closed, "events": events,
                    "stats": stats(closed, acct["starting_cash"]), "today": self.today_stats()}


def stats(closed: list[dict], starting_cash: float) -> dict:
    """Process stats for the weekly review: win rate, R, expectancy, profit factor, drawdown,
    and how well the simulated odds lined up with what happened."""
    if not closed:
        return {"trades": 0}
    rs = [c["r_multiple"] for c in closed if c["r_multiple"] is not None]
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    gross_win = sum(c["pnl"] for c in closed if c["pnl"] > 0)
    gross_loss = -sum(c["pnl"] for c in closed if c["pnl"] <= 0)
    curve, eq, peak, mdd = [], starting_cash, starting_cash, 0.0
    for c in sorted(closed, key=lambda c: c["exit_time"]):
        eq += c["pnl"]
        peak = max(peak, eq)
        mdd = max(mdd, peak - eq)
        curve.append({"t": c["exit_time"], "equity": round(eq, 2)})
    win_pct = len(wins) / len(rs) if rs else 0
    # calibration: predicted chance of the target first vs how often the target was really hit
    with_odds = [c for c in closed if c.get("odds") and c["odds"].get("target_first") is not None]
    calib = None
    if with_odds:
        predicted = statistics.mean(c["odds"]["target_first"] for c in with_odds)
        actual = 100 * sum(1 for c in with_odds if c["exit_reason"] == "target") / len(with_odds)
        pred_r = statistics.mean(c["odds"].get("net_r", c["odds"].get("avg_r", 0)) for c in with_odds)
        act_r = statistics.mean(c["r_multiple"] for c in with_odds if c["r_multiple"] is not None)
        calib = {"trades": len(with_odds), "predicted_target_pct": round(predicted, 1),
                 "actual_target_pct": round(actual, 1), "predicted_avg_r": round(pred_r, 3),
                 "actual_avg_r": round(act_r, 3)}
    by_reason: dict[str, int] = {}
    for c in closed:
        by_reason[c["exit_reason"]] = by_reason.get(c["exit_reason"], 0) + 1
    return {
        "trades": len(closed), "win_rate": round(100 * win_pct, 1),
        "avg_win_r": round(statistics.mean(wins), 3) if wins else None,
        "avg_loss_r": round(statistics.mean(losses), 3) if losses else None,
        "expectancy_r": round(statistics.mean(rs), 3) if rs else None,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        "net_pnl": round(sum(c["pnl"] for c in closed), 2), "max_drawdown": round(mdd, 2),
        "equity_curve": curve, "exits": by_reason, "calibration": calib,
    }
