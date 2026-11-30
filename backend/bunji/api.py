"""HTTP API for the Bunji app. Run: uvicorn bunji.api:app --port 8000 (from backend/)."""
from __future__ import annotations

import asyncio
import csv
import datetime as dt
import io
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import clock, config, data, scanner as scanner_mod, service
from .paper import Paper
from .scanner import scanner

paper = Paper()


@asynccontextmanager
async def lifespan(_: FastAPI):
    stop = asyncio.Event()
    task = asyncio.create_task(service.background_loop(paper, stop))
    yield
    stop.set()
    await task


app = FastAPI(title="Bunji", lifespan=lifespan)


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
    await asyncio.to_thread(service.auto_trade, paper)
    return res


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
    target: float = Field(gt=0)
    type: str = Field(default="market", pattern="^(market|limit)$")
    limit_price: float | None = Field(default=None, gt=0)
    qty: int | None = Field(default=None, gt=0)
    setup: str | None = None
    with_odds: bool = True


def _odds_for(o: OrderIn) -> dict | None:
    if not o.with_odds:
        return None
    try:
        now = clock.now()
        entry = o.limit_price if o.type == "limit" else paper.price_fn(o.symbol.upper())
        return service.plan_odds(o.symbol.upper(), {"entry": entry, "stop": o.stop, "target": o.target},
                                 service.entry_bar_for(now))
    except Exception:
        return None


@app.post("/api/paper/preview")
def paper_preview(o: OrderIn):
    if o.type == "limit" and not o.limit_price:
        raise HTTPException(400, "a limit order needs a limit price")
    return paper.preview(o.symbol, o.stop, o.target, o.type, o.limit_price, o.qty)


@app.post("/api/paper/orders")
async def paper_order(o: OrderIn):
    if o.type == "limit" and not o.limit_price:
        raise HTTPException(400, "a limit order needs a limit price")
    od = await asyncio.to_thread(_odds_for, o)
    return paper.place(o.symbol, o.stop, o.target, o.type, o.limit_price, o.qty, "manual",
                       o.setup or "manual", od)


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
        return FileResponse(f if path and f.is_file() else DIST / "index.html")
