"""HTTP API for the Bunji app. Run: uvicorn bunji.api:app --port 8000 (from backend/)."""
from __future__ import annotations

import asyncio
import csv
import datetime as dt
import io
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ask as ask_mod, clock, config, data, scanner as scanner_mod, service
from .paper import Paper
from .practice import Practice
from .scanner import scanner

paper = Paper()
practice = Practice()


@asynccontextmanager
async def lifespan(_: FastAPI):
    stop = asyncio.Event()
    task = asyncio.create_task(service.background_loop(paper, stop))
    yield
    stop.set()
    await task


app = FastAPI(title="Bunji", lifespan=lifespan)


# ---------- phone access ----------
# This PC (localhost) always gets in. Anything else on the network needs the phone key that
# start.ps1 -Phone puts in BUNJI_PHONE_KEY; without a key set, other devices are refused outright.
PHONE_KEY = os.environ.get("BUNJI_PHONE_KEY", "")
LOCAL = {"127.0.0.1", "::1", "localhost", "testclient"}


@app.middleware("http")
async def phone_gate(request: Request, call_next):
    host = request.client.host if request.client else ""
    if host in LOCAL:
        return await call_next(request)
    given = request.query_params.get("key") or request.cookies.get("bunji_key") or ""
    if not PHONE_KEY or not secrets.compare_digest(given.encode(), PHONE_KEY.encode()):
        return PlainTextResponse("Bunji: open the phone link that start.ps1 -Phone printed on the PC.",
                                 status_code=401)
    resp = await call_next(request)
    if request.query_params.get("key"):
        resp.set_cookie("bunji_key", PHONE_KEY, max_age=365 * 86400, httponly=True, samesite="strict")
    return resp


@app.exception_handler(data.DataError)
async def _data_error(_, exc: data.DataError):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=502, content={"detail": f"market data: {exc}"})


@app.get("/api/status")
def status():
    cfg = config.load()
    now = clock.now()
    return {"market": clock.market_status(now), "session": clock.session_rules(now.date(), cfg),
            "last_scan": scanner.result.get("as_of"), "scanning": scanner.running,
            "paper_mode": True, "auto": bool(paper.account()["auto_enabled"])}


@app.get("/api/market")
def market():
    return scanner_mod.market_overview()


@app.get("/api/signals")
def signals():
    return scanner.result


@app.post("/api/scan")
async def scan():
    res = await asyncio.to_thread(scanner.scan)
    await asyncio.to_thread(service.after_scan, paper)
    return res


@app.get("/api/feed")
def feed(after: int = 0, limit: int = 100):
    """Live trade feed, newest first: signals, paper entries, exits, skips."""
    return {"items": paper.feed(after, limit)}


@app.get("/api/universe")
def get_universe():
    return {"symbols": scanner_mod.universe()}


class UniverseIn(BaseModel):
    symbols: list[str]


@app.put("/api/universe")
def put_universe(body: UniverseIn):
    return {"symbols": scanner_mod.save_universe(body.symbols)}


@app.get("/api/symbol/{symbol}")
def symbol(symbol: str):
    return service.symbol_view(symbol)


@app.get("/api/symbol/{symbol}/chart")
def symbol_chart(symbol: str, range: str = "1d"):  # noqa: A002 - query name the UI uses
    try:
        return service.chart_bars(symbol, range)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/symbol/{symbol}/activity")
async def symbol_activity(symbol: str):
    await asyncio.to_thread(paper.tick)
    return await asyncio.to_thread(service.activity, paper, symbol)


# ---------- practice replay ----------
@app.get("/api/practice/days/{symbol}")
async def practice_days(symbol: str):
    return {"symbol": symbol.upper(), "days": await asyncio.to_thread(practice.days, symbol)}


@app.get("/api/practice/random")
async def practice_random():
    try:
        return await asyncio.to_thread(practice.random_pick, scanner_mod.universe())
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/practice/session/{symbol}/{day}")
async def practice_session(symbol: str, day: str):
    try:
        return await asyncio.to_thread(practice.session, symbol, day)
    except ValueError as e:
        raise HTTPException(400, str(e))


class PracticeIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=10)
    date: str
    bar_index: int = Field(ge=0)
    stop: float = Field(gt=0)
    target: float | None = Field(default=None, gt=0)
    target_r: float | None = Field(default=None, gt=0, le=10)
    preview: bool = False


@app.post("/api/practice/trade")
async def practice_trade(body: PracticeIn):
    try:
        return await asyncio.to_thread(practice.trade, body.symbol, body.date, body.bar_index, body.stop,
                                       body.target, not body.preview, body.target_r)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/practice/history")
def practice_history():
    return practice.history()


@app.post("/api/practice/clear")
def practice_clear():
    practice.clear()
    return {"ok": True}


# ---------- Ask Bunji ----------
class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    history: list[dict] = Field(default_factory=list, max_length=20)
    symbol: str | None = Field(default=None, max_length=10)


@app.get("/api/ask/status")
def ask_status():
    return {"ready": ask_mod.credentials_ok(), "model": ask_mod.MODEL}


@app.post("/api/ask")
def ask(body: AskIn):
    if not ask_mod.credentials_ok():
        raise HTTPException(503, "Ask Bunji needs a Claude API key on this PC (see Settings).")
    return StreamingResponse(ask_mod.stream_answer(paper, body.history, body.question, body.symbol),
                             media_type="text/plain; charset=utf-8", headers={"Cache-Control": "no-cache"})


@app.get("/api/symbol/{symbol}/odds")
async def symbol_odds(symbol: str, entry: float | None = None, stop: float | None = None,
                      target: float | None = None, seed: int = 19):
    """Odds for the symbol's ORB plan, or for your own entry/stop/target taken at the latest bar."""
    view = await asyncio.to_thread(service.symbol_view, symbol)
    day = dt.date.fromisoformat(view["date"])
    if entry and stop and target:
        if not stop < entry < target:
            raise HTTPException(400, "need stop < entry < target")
        now = clock.now()
        if day != now.date():
            raise HTTPException(400, "custom odds need today's session")
        plan, bar = {"entry": entry, "stop": stop, "target": target}, service.entry_bar_for(now)
    elif view.get("plan"):
        plan, bar = view["plan"], view["trigger"]["bar_index"]
    else:
        raise HTTPException(400, "no ORB trigger yet: give entry, stop and target")
    try:
        res = await asyncio.to_thread(service.plan_odds, symbol.upper(), plan, bar, day, seed)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"plan": plan, "entry_bar": bar, **res}


@app.get("/api/config")
def get_config():
    return config.load()


@app.put("/api/config")
def put_config(changes: dict):
    try:
        return config.update(changes)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------- paper trading ----------
class OrderIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=10)
    stop: float = Field(gt=0)
    target: float | None = Field(default=None, gt=0)
    target_r: float | None = Field(default=None, gt=0, le=10)  # target = this many R above the fill
    type: str = Field(default="market", pattern="^(market|limit)$")
    limit_price: float | None = Field(default=None, gt=0)
    qty: int | None = Field(default=None, gt=0)
    setup: str | None = None
    with_odds: bool = True


def _check_order(o: OrderIn) -> None:
    if o.type == "limit" and not o.limit_price:
        raise HTTPException(400, "a limit order needs a limit price")
    if not o.target and not o.target_r:
        raise HTTPException(400, "give a target price or a target in R")


def _odds_for(o: OrderIn, target: float) -> dict | None:
    if not o.with_odds:
        return None
    try:
        now = clock.now()
        entry = o.limit_price if o.type == "limit" else paper.price_fn(o.symbol.upper())
        return service.plan_odds(o.symbol.upper(), {"entry": entry, "stop": o.stop, "target": target},
                                 service.entry_bar_for(now))
    except Exception:
        return None


@app.post("/api/paper/preview")
def paper_preview(o: OrderIn):
    _check_order(o)
    return paper.preview(o.symbol, o.stop, o.target, o.type, o.limit_price, o.qty, o.target_r)


@app.post("/api/paper/orders")
async def paper_order(o: OrderIn):
    _check_order(o)
    pv = await asyncio.to_thread(paper.preview, o.symbol, o.stop, o.target, o.type, o.limit_price, o.qty, o.target_r)
    od = await asyncio.to_thread(_odds_for, o, pv["target"]) if pv["risk"]["ok"] else None
    return paper.place(o.symbol, o.stop, o.target, o.type, o.limit_price, o.qty, "manual",
                       o.setup or "manual", od, target_r=o.target_r)


@app.post("/api/paper/orders/{order_id}/cancel")
def paper_cancel(order_id: int):
    if not paper.cancel(order_id):
        raise HTTPException(404, "no pending order with that id")
    return {"ok": True}


@app.post("/api/paper/trades/{trade_id}/close")
def paper_close(trade_id: int):
    if not paper.close_trade(trade_id):
        raise HTTPException(404, "no open trade with that id")
    return {"ok": True}


@app.get("/api/paper")
async def paper_state():
    await asyncio.to_thread(paper.tick)
    return await asyncio.to_thread(paper.snapshot)


class AutoIn(BaseModel):
    enabled: bool
    require_edge: bool = True


@app.put("/api/paper/auto")
def paper_auto(body: AutoIn):
    return paper.set_auto(body.enabled, body.require_edge)


class ResetIn(BaseModel):
    starting_cash: float | None = Field(default=None, gt=0)


@app.post("/api/paper/reset")
def paper_reset(body: ResetIn):
    paper.reset(body.starting_cash)
    return {"ok": True}


@app.get("/api/paper/export.csv", response_class=PlainTextResponse)
def paper_export():
    snap = paper.snapshot()
    buf = io.StringIO()
    cols = ["id", "symbol", "source", "setup", "qty", "entry_time", "entry_price", "stop", "target",
            "risk_per_share", "exit_time", "exit_price", "exit_reason", "pnl", "r_multiple"]
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for row in sorted(snap["closed"], key=lambda r: r["exit_time"]):
        w.writerow(row)
    return buf.getvalue()


# ---------- the built UI (npm run build) ----------
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = DIST / path
        if path and f.is_file():
            return FileResponse(f)
        # index.html names the hashed bundles, so it must never be cached or an update won't show
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
