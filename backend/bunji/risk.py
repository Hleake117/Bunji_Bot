"""Position sizing and the risk gate, mirroring trader-budget and trader-risk."""
from __future__ import annotations

import datetime as dt
import math

from . import clock


def size(cfg: dict, entry: float, stop: float, cash: float | None = None) -> dict:
    risk = entry - stop
    if risk <= 0:
        return {"shares": 0, "binding": "stop", "limits": {}, "reason": "the stop must be below the entry"}
    budget = float(cfg["budget"])
    buffer_cash = budget * float(cfg.get("cash_buffer_pct", 10)) / 100
    avail = budget - buffer_cash if cash is None else cash - buffer_cash
    limits = {
        "max loss": math.floor(float(cfg["max_loss_per_trade_usd"]) / risk + 1e-9),
        "position cap": math.floor(budget * float(cfg.get("max_position_pct", 75)) / 100 / entry),
        "max order": math.floor(float(cfg.get("max_order_usd", budget)) / entry),
        "cash": max(0, math.floor(avail / entry)),
    }
    binding = min(limits, key=limits.get)
    shares = max(0, limits[binding])
    return {"shares": shares, "binding": binding, "limits": limits, "risk_per_share": round(risk, 2),
            "max_loss": round(shares * risk, 2), "notional": round(shares * entry, 2)}


def check(cfg: dict, *, entry: float, stop: float | None, target: float | None, shares: int,
          cash: float, today_entries: int, today_risk: float, now: dt.datetime,
          open_symbols: set[str], symbol: str) -> dict:
    """Return {"ok": bool, "reasons": [...], "warnings": [...]} for a new long entry."""
    reasons: list[str] = []
    warnings: list[str] = []
    rules = clock.session_rules(now.date(), cfg)
    if shares <= 0:
        reasons.append("size is zero shares under your limits")
    if cfg.get("require_stop", True) and not stop:
        reasons.append("a stop is required")
    if stop and stop >= entry:
        reasons.append("the stop must be below the entry")
    if target is not None and target <= entry:
        reasons.append("the target must be above the entry")
    if stop and shares > 0:
        loss = shares * (entry - stop)
        if loss > float(cfg["max_loss_per_trade_usd"]) + 1e-6:
            reasons.append(f"max loss ${loss:.2f} is over your ${cfg['max_loss_per_trade_usd']} per trade")
        if today_risk + loss > float(cfg["max_daily_loss_usd"]) + 1e-6:
            reasons.append(f"today's risk would be ${today_risk + loss:.2f}, over your "
                           f"${cfg['max_daily_loss_usd']} daily loss limit")
    if stop and target and entry > stop:
        rr = (target - entry) / (entry - stop)
        if rr + 1e-9 < float(cfg.get("min_reward_risk", 1)):
            reasons.append(f"reward:risk {rr:.2f} is under your minimum {cfg.get('min_reward_risk')}")
    if today_entries >= int(cfg.get("max_trades_per_day", 3)):
        reasons.append(f"already {today_entries} of {cfg.get('max_trades_per_day')} trades today")
    notional = shares * entry
    if notional and notional < float(cfg.get("min_order_usd", 0)):
        reasons.append("order is under your minimum order size")
    if notional > float(cfg.get("max_order_usd", 1e12)) + 1e-6:
        reasons.append("order is over your maximum order size")
    buffer_cash = float(cfg["budget"]) * float(cfg.get("cash_buffer_pct", 10)) / 100
    if cash - notional < buffer_cash - 1e-6:
        reasons.append("not enough cash after your cash buffer")
    if symbol in open_symbols:
        reasons.append(f"already holding or ordering {symbol}")
    if symbol.upper() in {s.upper() for s in cfg.get("blocked", [])}:
        reasons.append(f"{symbol} is on your blocked list")
    if not rules["trading_day"]:
        reasons.append("the market is closed today")
    else:
        t = now.time()
        if t < clock.parse_hhmm(rules["no_entries_before"]):
            reasons.append(f"no entries before {rules['no_entries_before']} ET")
        if t > clock.parse_hhmm(rules["no_entries_after"]):
            reasons.append(f"no entries after {rules['no_entries_after']} ET")
    if rules["early_close"]:
        warnings.append(f"early close today: flat by {rules['flat_by']} ET")
    return {"ok": not reasons, "reasons": reasons, "warnings": warnings}
