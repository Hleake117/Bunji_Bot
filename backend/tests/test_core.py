import datetime as dt

import pytest

from bunji import clock, risk, strategy
from bunji.data import Bar
from bunji.paper import Paper, stats

NY = clock.NY
DAY = dt.date(2026, 11, 24)  # a normal Tuesday
CFG = {"budget": 5000, "cash_buffer_pct": 10, "max_position_pct": 75, "max_order_usd": 4000,
       "min_order_usd": 5, "max_loss_per_trade_usd": 50, "max_daily_loss_usd": 150, "max_trades_per_day": 3,
       "min_reward_risk": 2.0, "require_stop": True, "no_entries_before": "09:45", "no_entries_after": "15:30",
       "flat_by": "15:55", "target_r": 2.0, "sim_half_spread": 0.01, "sim_slippage_bps": 0.0,
       "sim_commission": 0.0, "blocked": []}


def t(h, m):
    return dt.datetime.combine(DAY, dt.time(h, m), NY)


def bar(h, m, o, hi, lo, c, v=1000):
    return Bar(t(h, m), o, hi, lo, c, v)


# ---------- ORB rule ----------
OR_BARS = [bar(9, 30, 100, 101, 99, 100.5), bar(9, 35, 100.5, 101.5, 100, 101), bar(9, 40, 101, 102, 100.5, 101.5)]


def test_orb_waits_inside_range():
    bars = OR_BARS + [bar(9, 45, 101.5, 101.9, 101, 101.8)]
    r = strategy.orb(bars, t(9, 52), CFG)
    assert r["status"] == "waiting" and r["or_high"] == 102 and r["or_low"] == 99


def test_orb_triggers_on_close_not_wick():
    bars = OR_BARS + [bar(9, 45, 101.5, 102.5, 101, 101.9),   # wick above, close below: no
                      bar(9, 50, 101.9, 102.6, 101.8, 102.4)]  # closes above: trigger at 9:55
    r = strategy.orb(bars, t(9, 56), CFG)
    assert r["status"] == "triggered"
    assert r["trigger"]["time"] == "09:55" and r["trigger"]["price"] == 102.4
    p = r["plan"]
    assert p["stop"] == 100.5          # midpoint (102 + 99) / 2
    assert p["risk_per_share"] == 1.9 and p["target"] == 106.2


def test_orb_ignores_unfinished_bar():
    bars = OR_BARS + [bar(9, 45, 101.5, 103, 101, 102.8)]
    assert strategy.orb(bars, t(9, 49), CFG)["status"] == "waiting"


def test_orb_expires_after_cutoff():
    bars = OR_BARS + [bar(9, 45, 101, 101.5, 100.8, 101)]
    assert strategy.orb(bars, t(15, 31), CFG)["status"] == "expired"


# ---------- sizing / risk ----------
def test_size_binds_on_max_loss():
    s = risk.size(CFG, 364.18, 358.32)
    assert s["shares"] == 8 and s["binding"] == "max loss"


def test_size_binds_on_position_cap():
    s = risk.size(CFG, 131.30, 130.51)
    assert s["shares"] == 28 and s["binding"] == "position cap"


def test_risk_blocks_low_reward_and_window():
    chk = risk.check(CFG, entry=100, stop=99, target=101, shares=10, cash=5000, today_entries=0,
                     today_risk=0, now=t(9, 40), open_symbols=set(), symbol="X")
    assert not chk["ok"]
    assert any("reward:risk" in r for r in chk["reasons"])
    assert any("before 09:45" in r for r in chk["reasons"])


def test_early_close_moves_flat_by():
    r = clock.session_rules(dt.date(2026, 11, 27), CFG)
    assert r["early_close"] and r["flat_by"] == "12:55" and r["no_entries_after"] == "12:30"


# ---------- paper engine ----------
class Feed:
    def __init__(self):
        self.now = t(10, 0)
        self.price = 100.0
        self.bars: list[Bar] = []

    def add(self, h, m, o, hi, lo, c):
        self.bars.append(Bar(t(h, m), o, hi, lo, c, 1000))


@pytest.fixture
def feed_paper(tmp_path):
    f = Feed()
    p = Paper(tmp_path / "p.db", price_fn=lambda s: f.price, bars_fn=lambda s: f.bars,
              now_fn=lambda: f.now, cfg_fn=lambda: dict(CFG))
    return f, p


def test_market_order_fills_with_spread_and_hits_target(feed_paper):
    f, p = feed_paper
    r = p.place("ABC", stop=99.0, target=103.0)
    assert r["ok"], r
    tr = p.snapshot()["open"][0]
    assert tr["entry_price"] == pytest.approx(100.01) and tr["qty"] == 37  # loss 49, cap 37, order 39, cash 44
    f.add(10, 1, 100.2, 101, 100, 100.8)
    f.add(10, 2, 100.8, 103.2, 100.7, 103)
    f.now = t(10, 4)
    p.tick()
    c = p.snapshot()["closed"][0]
    assert c["exit_reason"] == "target" and c["exit_price"] == 103.0
    assert c["r_multiple"] == pytest.approx((103 - 100.01) / 1.01, abs=1e-3)


def test_target_r_is_measured_from_the_fill(feed_paper):
    f, p = feed_paper
    assert not p.place("ABC", stop=99.0, target=102.0)["ok"]        # 2R from 100, but fill 100.01: 1.97R
    r = p.place("ABC", stop=99.0, target=None, target_r=2.0)
    assert r["ok"] and r["preview"]["target"] == 102.03
    assert p.snapshot()["open"][0]["target"] == 102.03
    f.price = 321.99                                               # 2R lands between cents: round up, still passes
    pv = p.preview("XYZ", stop=314.91, target=None, target_r=2.0)
    assert pv["reward_risk"] >= 2.0 and not any("reward:risk" in x for x in pv["risk"]["reasons"])


def test_bar_touching_stop_and_target_counts_as_stop(feed_paper):
    f, p = feed_paper
    p.place("ABC", stop=99.0, target=103.0)
    f.add(10, 1, 100, 104, 98.5, 101)
    f.now = t(10, 3)
    p.tick()
    c = p.snapshot()["closed"][0]
    assert c["exit_reason"] == "stop" and c["exit_price"] == pytest.approx(98.99)


def test_gap_through_stop_fills_at_open(feed_paper):
    f, p = feed_paper
    p.place("ABC", stop=99.0, target=103.0)
    f.add(10, 1, 97.5, 98, 97, 97.8)
    f.now = t(10, 3)
    p.tick()
    c = p.snapshot()["closed"][0]
    assert c["exit_reason"] == "stop (gap)" and c["exit_price"] == pytest.approx(97.49)


def test_limit_order_fills_on_pullback_only(feed_paper):
    f, p = feed_paper
    r = p.place("ABC", stop=98.0, target=104.0, order_type="limit", limit_price=99.5)
    assert r["ok"], r
    f.add(10, 1, 100, 100.5, 99.7, 100.2)
    f.now = t(10, 2)
    p.tick()
    assert p.snapshot()["pending"]
    f.add(10, 2, 99.6, 99.8, 99.3, 99.4)
    f.now = t(10, 3)
    p.tick()
    s = p.snapshot()
    assert not s["pending"] and s["open"][0]["entry_price"] == 99.5


def test_flat_by_close(feed_paper):
    f, p = feed_paper
    p.place("ABC", stop=99.0, target=103.0)
    f.add(10, 1, 100, 100.5, 99.5, 100.2)
    f.add(15, 54, 101, 101.2, 100.9, 101.1)
    f.add(15, 56, 102.9, 103.5, 102.8, 103.2)  # after flat-by: must not count
    f.now = t(16, 5)
    p.tick()
    c = p.snapshot()["closed"][0]
    assert c["exit_reason"] == "flat by close" and c["exit_price"] == pytest.approx(101.09)


def test_daily_trade_limit_blocks_fourth(feed_paper):
    f, p = feed_paper
    for s in ("A", "B", "C"):
        assert p.place(s, stop=99.5, target=101.5, qty=5)["ok"]
    r = p.place("D", stop=99.5, target=101.5, qty=5)
    assert not r["ok"] and any("trades today" in x for x in r["preview"]["risk"]["reasons"])


def test_feed_records_entry_and_exit(feed_paper):
    f, p = feed_paper
    p.place("ABC", stop=99.0, target=103.0)
    f.add(10, 1, 100.2, 103.5, 100, 103)
    f.now = t(10, 3)
    p.tick()
    items = p.feed()
    assert [i["kind"] for i in items] == ["exit", "entry"]          # newest first
    ex, en = items
    assert en["symbol"] == "ABC" and en["qty"] == 37 and en["risk_usd"] == pytest.approx(37 * 1.01)
    assert ex["reason"] == "target" and ex["r"] > 2.9 and ex["at"].startswith("2026-11-24T10:02")
    assert p.feed(after=en["id"])[0]["id"] == ex["id"] and len(p.feed(after=ex["id"])) == 0
    p.feed_add("signal", "OLD", {}, t(9, 55))                      # recorded late, happened first
    assert p.feed()[-1]["symbol"] == "OLD"


def test_record_signals_once_per_symbol_per_day(feed_paper, monkeypatch):
    from bunji import service
    from bunji.scanner import scanner
    f, p = feed_paper
    row = {"symbol": "XYZ", "status": "triggered", "trigger": {"time": "09:55", "price": 102.4, "bar_index": 4},
           "plan": {"entry": 102.4, "stop": 100.5, "target": 106.2, "risk_per_share": 1.9, "target_r": 2.0}}
    monkeypatch.setattr(scanner, "result", {"as_of": t(10, 0).isoformat(), "rows": [row]})
    monkeypatch.setattr(clock, "now", lambda tz=None: t(10, 0))
    assert service.record_signals(p) == 1
    assert service.record_signals(p) == 0
    sig = p.feed()[0]
    assert sig["kind"] == "signal" and sig["at"].startswith("2026-11-24T09:55") and sig["plan"]["stop"] == 100.5


def test_phone_gate_lets_this_pc_in_and_blocks_others(monkeypatch):
    from fastapi.testclient import TestClient
    from bunji import api
    monkeypatch.setattr(api, "PHONE_KEY", "s3cret")
    local = TestClient(api.app)
    assert local.get("/api/config").status_code == 200
    phone = TestClient(api.app, client=("192.168.1.50", 5000))
    assert phone.get("/api/config").status_code == 401
    assert phone.get("/api/config?key=wrong").status_code == 401
    r = phone.get("/api/config?key=s3cret")
    assert r.status_code == 200 and "bunji_key" in r.cookies
    assert phone.get("/api/config").status_code == 200              # cookie remembered
    monkeypatch.setattr(api, "PHONE_KEY", "")
    assert TestClient(api.app, client=("192.168.1.50", 5000)).get("/api/config?key=").status_code == 401


# ---------- practice replay ----------
def practice_day(after):
    """OR 99-102, trigger bar 9:45 closes 102.4 (bar 3), then `after` bars from 9:50 on."""
    bs = OR_BARS + [bar(9, 45, 101.5, 102.6, 101.4, 102.4)]
    m = 50
    for o, h, l, c in after:
        bs.append(bar(9 + m // 60, m % 60, o, h, l, c))
        m += 5
    return bs


@pytest.fixture
def practice_with(tmp_path):
    from bunji.practice import Practice

    def make(after):
        bs = practice_day(after)
        return Practice(tmp_path / "pr.db", bars_fn=lambda s: bs, cfg_fn=lambda: dict(CFG))
    return make


def test_practice_target_from_fill_and_hit(practice_with):
    pr = practice_with([(102.4, 103, 102, 102.9), (102.9, 106.5, 102.8, 106.3)])
    r = pr.trade("ABC", DAY.isoformat(), 3, stop=100.5, target_r=2.0)
    assert r["ok"], r["risk"]
    assert r["entry"] == 102.41 and r["target"] == 106.23           # 2R from the fill, not the trigger
    assert r["reason"] == "target" and r["exit_bar"] == 5 and r["exit_time"] == "10:00"
    assert r["on_signal"] and r["r"] == pytest.approx(2.0, abs=0.01)
    assert pr.history()["summary"]["trades"] == 1


def test_practice_plan_target_blocked_by_slippage(practice_with):
    pr = practice_with([(102.4, 103, 102, 102.9)])
    r = pr.trade("ABC", DAY.isoformat(), 3, stop=100.5, target=106.2)
    assert not r["ok"] and any("reward:risk" in x for x in r["risk"]["reasons"])
    assert pr.history()["summary"]["trades"] == 0


def test_practice_stop_first_and_flat(practice_with):
    pr = practice_with([(102, 107, 100, 101)])                     # touches both: stop wins
    r = pr.trade("ABC", DAY.isoformat(), 3, stop=100.5, target_r=2.0)
    assert r["reason"] == "stop" and r["exit"] == 100.49
    pr2 = practice_with([(102.4, 102.8, 102.0, 102.6)])            # day ends: out at the last close
    r2 = pr2.trade("ABC", DAY.isoformat(), 3, stop=100.5, target_r=2.0, record=False)
    assert r2["reason"] == "flat by close" and r2["exit_bar"] == 4


def test_practice_refuses_entry_before_window(practice_with):
    pr = practice_with([(102.4, 103, 102, 102.9)])
    r = pr.trade("ABC", DAY.isoformat(), 1, stop=99.5, target_r=2.0)   # 9:40 close
    assert not r["ok"] and any("before 09:45" in x for x in r["risk"]["reasons"])


def test_stats():
    closed = [{"r_multiple": 2.0, "pnl": 40, "exit_time": "a", "exit_reason": "target", "odds": None},
              {"r_multiple": -1.0, "pnl": -20, "exit_time": "b", "exit_reason": "stop", "odds": None}]
    s = stats(closed, 1000)
    assert s["win_rate"] == 50.0 and s["expectancy_r"] == 0.5 and s["profit_factor"] == 2.0
    assert s["max_drawdown"] == 20
