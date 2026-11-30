"""Paths and the trading rules in trader/config.json (the same file the day-trader skills read)."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRADER = ROOT / "trader"
CONFIG_PATH = TRADER / "config.json"
DB_PATH = TRADER / "paper.db"

# App-only settings, added on first load if missing. Rules the user set are never loosened here.
APP_DEFAULTS = {
    "target_r": 2.0,
    "or_minutes": 15,
    "sim_half_spread": 0.01,      # $ per share paid on each side (half the bid/ask spread)
    "sim_slippage_bps": 2.0,      # extra slippage on market and stop fills, basis points
    "sim_commission": 0.0,        # $ per order
}

# Fields the UI may edit, with sane bounds.
EDITABLE = {
    "budget": (100, 10_000_000), "cash_buffer_pct": (0, 90), "max_position_pct": (1, 100),
    "max_order_usd": (5, 10_000_000), "min_order_usd": (0, 10_000), "max_loss_per_trade_usd": (1, 1_000_000),
    "max_daily_loss_usd": (1, 1_000_000), "max_trades_per_day": (1, 50), "min_reward_risk": (0.5, 10),
    "target_r": (0.5, 10), "sim_half_spread": (0, 1), "sim_slippage_bps": (0, 100), "sim_commission": (0, 50),
}
TIME_FIELDS = ("no_entries_before", "no_entries_after", "flat_by")


def load() -> dict:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
    for k, v in APP_DEFAULTS.items():
        cfg.setdefault(k, v)
    return cfg


def save(cfg: dict) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def update(changes: dict) -> dict:
    cfg = load()
    for k, v in changes.items():
        if k in EDITABLE:
            lo, hi = EDITABLE[k]
            v = float(v)
            if not lo <= v <= hi:
                raise ValueError(f"{k} must be between {lo} and {hi}")
            cfg[k] = int(v) if k == "max_trades_per_day" else v
        elif k in TIME_FIELDS:
            h, m = str(v).split(":")
            if not (0 <= int(h) < 24 and 0 <= int(m) < 60):
                raise ValueError(f"{k} must be HH:MM")
            cfg[k] = f"{int(h):02d}:{int(m):02d}"
        else:
            raise ValueError(f"{k} cannot be changed from the app")
    save(cfg)
    return cfg


def cost_per_share(cfg: dict, price: float) -> float:
    """Round-trip cost estimate for one share: spread both ways plus slippage both ways."""
    return 2 * (cfg.get("sim_half_spread", 0.01) + price * cfg.get("sim_slippage_bps", 2.0) / 10_000)
