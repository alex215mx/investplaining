"""Dashboard: holdings, picks, cross-reference and backtest results.

Auth is a single shared password (DASHBOARD_PASSWORD) gating a signed
session cookie -- this is a personal single-user tool, not a multi-user
app, so that's the whole access model. Don't deploy this without setting
DASHBOARD_PASSWORD and SESSION_SECRET, or anyone with the URL sees your
real brokerage holdings and paid research content.

Assembly syncs on a schedule (APScheduler, in-process) since its login is
plain email/password. Robinhood stays manual-trigger only -- its 2FA is
an in-app device-approval tap, which needs you there when it runs; see
README.md for why that can't be scripted unattended.
"""

import json
import os
import threading
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

from .. import advisor, assembly, backtest, config, db, prices, robinhood
from . import charts

BASE_DIR = Path(__file__).resolve().parent
DASHBOARD_PASSWORD = os.environ.get("DASHBOARD_PASSWORD", "")
SESSION_SECRET = os.environ.get("SESSION_SECRET", "dev-only-insecure-secret-change-me")

# Guards against concurrent syncs stepping on each other / the UI racing itself.
_sync_lock = threading.Lock()
_last_sync_status = {"assembly": None, "robinhood": None}
_last_advisor_error = None


def _run_assembly_sync():
    # Deliberately does NOT touch prices/Robinhood: this runs unattended
    # (on boot and every 24h), and Robinhood's 2FA needs a human there to
    # tap approve. Price history is synced as part of the manual Robinhood
    # trigger below instead.
    with _sync_lock:
        try:
            count = assembly.sync_recaps()
            _last_sync_status["assembly"] = f"OK: {count} picks ingested"
        except Exception as e:
            _last_sync_status["assembly"] = f"FAILED: {e}"


def _run_robinhood_sync():
    # One login for both positions and price history -- each login() call
    # triggers its own 2FA device-approval prompt, so this avoids making
    # you tap approve twice for a single button click.
    with _sync_lock:
        try:
            robinhood.login()
            try:
                rows = robinhood.fetch_positions()
                if rows:
                    db.insert_positions(rows)
                cash = robinhood.fetch_cash()
                db.insert_cash(cash)
                price_counts = prices.sync_all_pick_symbols(manage_session=False)
            finally:
                robinhood.logout()
            synced = sum(1 for n in price_counts.values() if n > 0)
            _last_sync_status["robinhood"] = f"OK: {len(rows)} positions, cash {'unavailable' if cash is None else 'read'}, prices for {synced}/{len(price_counts)} symbols"
        except Exception as e:
            _last_sync_status["robinhood"] = f"FAILED: {e}"


scheduler = BackgroundScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    if config.ASSEMBLY_EMAIL and config.ASSEMBLY_PASSWORD:
        scheduler.add_job(_run_assembly_sync, "interval", hours=24, next_run_time=None)
        scheduler.start()
        threading.Thread(target=_run_assembly_sync, daemon=True).start()  # prime on boot
    yield
    scheduler.shutdown(wait=False)


app = FastAPI(lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def _require_auth(request: Request):
    if not DASHBOARD_PASSWORD:
        return None  # no password configured (e.g. local dev) -- open access
    if not request.session.get("authed"):
        return RedirectResponse("/login", status_code=303)
    return None


@app.get("/login")
async def login_form(request: Request):
    return templates.TemplateResponse(request, "login.html", {"error": None})


@app.post("/login")
async def login_submit(request: Request, password: str = Form(...)):
    if DASHBOARD_PASSWORD and password == DASHBOARD_PASSWORD:
        request.session["authed"] = True
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"error": "Wrong password."})


@app.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@app.get("/")
async def index(request: Request):
    if (redirect := _require_auth(request)) is not None:
        return redirect
    positions = db.latest_positions()
    picks = db.all_picks()
    total_value = sum(p["market_value"] for p in positions)
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "total_value": total_value,
            "cash": db.latest_cash(),
            "num_positions": len(positions),
            "num_picks": len(picks),
            "sync_status": _last_sync_status,
            "has_robinhood_creds": bool(config.ROBINHOOD_USERNAME),
        },
    )


@app.get("/holdings")
async def holdings(request: Request):
    if (redirect := _require_auth(request)) is not None:
        return redirect
    positions = db.latest_positions()
    chart = charts.categorical_bar_chart([(p["symbol"], p["market_value"]) for p in positions])
    return templates.TemplateResponse(request, "holdings.html", {"positions": positions, "chart": chart})


@app.get("/picks")
async def picks_page(request: Request, source: str | None = None, analyst: str | None = None, symbol: str | None = None):
    if (redirect := _require_auth(request)) is not None:
        return redirect
    all_picks = db.all_picks()
    sources = sorted({p["source"] for p in all_picks})
    analysts = sorted({p["analyst"] for p in all_picks if p["analyst"]})

    filtered = all_picks
    if source:
        filtered = [p for p in filtered if p["source"] == source]
    if analyst:
        filtered = [p for p in filtered if p["analyst"] == analyst]
    if symbol:
        filtered = [p for p in filtered if p["symbol"] == symbol.upper()]

    return templates.TemplateResponse(
        request,
        "picks.html",
        {
            "picks": filtered,
            "sources": sources,
            "analysts": analysts,
            "selected_source": source or "",
            "selected_analyst": analyst or "",
            "selected_symbol": symbol or "",
        },
    )


@app.get("/crossref")
async def crossref(request: Request):
    if (redirect := _require_auth(request)) is not None:
        return redirect
    positions = {row["symbol"]: row for row in db.latest_positions()}
    all_picks = db.all_picks()

    picks_by_symbol = defaultdict(list)
    for p in all_picks:
        picks_by_symbol[p["symbol"]].append(p)

    held = set(positions)
    picked = set(picks_by_symbol)

    overlap = [
        {"symbol": s, "value": positions[s]["market_value"], "calls": len(picks_by_symbol[s]),
         "sources": sorted({c["source"] for c in picks_by_symbol[s]})}
        for s in sorted(held & picked)
    ]
    not_held = [
        {"symbol": s, "calls": len(picks_by_symbol[s]), "sources": sorted({c["source"] for c in picks_by_symbol[s]})}
        for s in sorted(picked - held)
    ]
    no_signal = [{"symbol": s, "value": positions[s]["market_value"]} for s in sorted(held - picked)]

    return templates.TemplateResponse(
        request, "crossref.html", {"overlap": overlap, "not_held": not_held, "no_signal": no_signal}
    )


@app.get("/backtest")
async def backtest_page(request: Request):
    if (redirect := _require_auth(request)) is not None:
        return redirect
    result = backtest.run_backtest()
    trades = result.closed_trades
    wins = [t for t in trades if t.pnl_pct > 0]
    total_pnl = sum(t.pnl_dollars for t in trades)

    by_analyst = defaultdict(list)
    for t in trades:
        by_analyst[t.analyst or "?"].append(t)
    analyst_pnl = [(name, sum(t.pnl_dollars for t in ts)) for name, ts in by_analyst.items()]
    chart = charts.diverging_bar_chart(analyst_pnl) if analyst_pnl else None

    open_positions = backtest.mark_to_market(result)

    return templates.TemplateResponse(
        request,
        "backtest.html",
        {
            "trades": sorted(trades, key=lambda t: t.exit_date, reverse=True),
            "win_count": len(wins),
            "trade_count": len(trades),
            "total_pnl": total_pnl,
            "chart": chart,
            "open_positions": open_positions,
            "skipped_count": len(result.skipped),
        },
    )


@app.post("/sync/assembly")
async def trigger_assembly_sync(request: Request):
    if (redirect := _require_auth(request)) is not None:
        return redirect
    threading.Thread(target=_run_assembly_sync, daemon=True).start()
    return RedirectResponse("/?synced=assembly", status_code=303)


@app.post("/sync/robinhood")
async def trigger_robinhood_sync(request: Request):
    if (redirect := _require_auth(request)) is not None:
        return redirect
    # Runs synchronously: Robinhood's device-approval 2FA needs you to tap
    # "approve" on your phone while this request is in flight.
    _run_robinhood_sync()
    return RedirectResponse("/?synced=robinhood", status_code=303)


@app.get("/advisor")
async def advisor_page(request: Request):
    if (redirect := _require_auth(request)) is not None:
        return redirect
    row = db.latest_recommendation()
    recommendation = None
    if row:
        recommendation = {
            "created_at": row["created_at"],
            "narrative": row["narrative"],
            "trades": json.loads(row["trades_json"]),
            "model": row["model"],
        }
    return templates.TemplateResponse(
        request,
        "advisor.html",
        {
            "recommendation": recommendation,
            "portfolio": advisor.portfolio_snapshot(),
            "market": prices.market_trend(),
            "profile": db.investor_profile(),
            "notes": db.memory_notes(),
            "has_anthropic_creds": bool(config.ANTHROPIC_API_KEY),
            "error": _last_advisor_error,
        },
    )


@app.post("/advisor/generate")
def advisor_generate(request: Request):
    global _last_advisor_error
    if (redirect := _require_auth(request)) is not None:
        return redirect
    with _sync_lock:
        try:
            advisor.generate_recommendation()
            _last_advisor_error = None
        except Exception as e:
            _last_advisor_error = str(e)
    return RedirectResponse("/advisor", status_code=303)


@app.get("/advisor/prompt")
def advisor_prompt(request: Request):
    if (redirect := _require_auth(request)) is not None:
        return redirect
    prompt, error = "", None
    with _sync_lock:  # also keeps two builds from tripping the news rate limit
        try:
            prompt = advisor.build_chat_prompt()
        except Exception as e:
            error = str(e)
    return templates.TemplateResponse(request, "prompt.html", {"prompt": prompt, "error": error})


@app.post("/advisor/profile")
def save_profile(request: Request, content: str = Form("")):
    if (redirect := _require_auth(request)) is not None:
        return redirect
    db.add_memory("profile", content.strip())
    return RedirectResponse("/advisor", status_code=303)


@app.post("/advisor/notes")
def save_note(request: Request, content: str = Form("")):
    if (redirect := _require_auth(request)) is not None:
        return redirect
    if content.strip():
        db.add_memory("note", content.strip())
    return RedirectResponse("/advisor", status_code=303)


@app.post("/advisor/notes/{note_id}/delete")
def remove_note(request: Request, note_id: int):
    if (redirect := _require_auth(request)) is not None:
        return redirect
    db.delete_note(note_id)
    return RedirectResponse("/advisor", status_code=303)
