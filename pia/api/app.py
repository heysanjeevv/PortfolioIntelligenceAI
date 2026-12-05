"""HTTP API and static UI. Local-first: binds to 127.0.0.1 by default.

Users are identified by the X-PIA-User header (default "local"). This is a
single-machine app; put it behind real authentication before exposing it.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from dataclasses import fields as dc_fields
from datetime import date
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import __version__
from ..builder.build import build_portfolio
from ..doctor.run import DISCLAIMER, run_doctor
from ..extraction.ocr import backend_status
from ..extraction.pipeline import ExtractionSession
from ..journal.journal import Journal
from ..models import InvestorProfile
from ..research.data import DATA_DIR
from ..market.sync import MarketStore, MarketSync
from ..security.filestore import SecureFileStore, UploadRejected

WEB = Path(__file__).resolve().parents[2] / "web"

@asynccontextmanager
async def _lifespan(_app):
    _start_sync()
    yield


app = FastAPI(title="Portfolio Intelligence AI", version=__version__, lifespan=_lifespan)
_sessions: dict[tuple[str, str], ExtractionSession] = {}
_session_files: dict[tuple[str, str], list[str]] = {}
_store: Optional[SecureFileStore] = None
_journal: Optional[Journal] = None
_market: Optional[MarketSync] = None


def market() -> MarketSync:
    global _market
    if _market is None:
        _market = MarketSync()
    return _market


def _auto_sync_loop() -> None:
    """Keep end-of-day data current: sync on start, then check every 30 minutes."""
    import time
    while True:
        try:
            market().run()     # cheap when current: only missing sessions are requested
        except Exception:  # noqa: BLE001 - next attempt in 30 minutes; error kept in state
            pass
        time.sleep(1800)


def _start_sync() -> None:
    import threading
    from ..research.data import LocalEODProvider
    # load price history into memory once so the first quote/analysis is fast
    def warm():
        LocalEODProvider().history("NIFTY")
        from ..market import scan
        scan.scan()            # Nifty 500 scan, about 10 s, so the Stocks page and Build open fast
    threading.Thread(target=warm, daemon=True, name="eod-warmup").start()
    if os.getenv("PIA_AUTO_SYNC", "1") != "0":
        threading.Thread(target=_auto_sync_loop, daemon=True, name="market-sync").start()
        from ..agents import scheduler
        # agents run only after the user turns monitoring on and saves a portfolio
        threading.Thread(target=scheduler.loop, daemon=True, name="agent-team").start()


def store() -> SecureFileStore:
    global _store
    if _store is None:
        _store = SecureFileStore()
    return _store


def journal() -> Journal:
    global _journal
    if _journal is None:
        _journal = Journal()
    return _journal


def _user(x_pia_user: Optional[str]) -> str:
    u = x_pia_user or "local"
    if not u.replace("-", "").replace("_", "").isalnum() or len(u) > 64:
        raise HTTPException(400, "invalid user id")
    return u


def _session(user: str, sid: str) -> ExtractionSession:
    s = _sessions.get((user, sid))
    if s is None:
        raise HTTPException(404, "session not found")
    return s


class ProfileIn(BaseModel):
    age: Optional[int] = None
    horizon_years: Optional[float] = None
    risk_tolerance: str = "moderate"
    monthly_income: Optional[float] = None
    monthly_expenses: Optional[float] = None
    monthly_investment: float = 0.0
    emergency_fund_months: Optional[float] = None
    liabilities: float = 0.0
    dependents: int = 0
    liquidity_need_12m: float = 0.0
    tax_slab_pct: float = 30.0
    available_cash: float = 0.0
    max_position_pct: Optional[float] = None
    max_sector_pct: Optional[float] = None
    target_return_pct: Optional[float] = None
    goals: list[dict] = []
    preferences: dict = {}


def _profile(p: ProfileIn) -> InvestorProfile:
    names = {f.name for f in dc_fields(InvestorProfile)}
    return InvestorProfile(**{k: v for k, v in p.model_dump().items() if k in names})


class AnalyzeIn(BaseModel):
    profile: ProfileIn
    cash: float = 0.0
    other_assets: dict[str, float] = {}
    today: Optional[str] = None


class ManualIn(BaseModel):
    name: str
    quantity: float
    avg_price: Optional[float] = None
    symbol: str = ""
    ltp: Optional[float] = None
    buy_date: Optional[str] = None


class EditsIn(BaseModel):
    edits: list[dict[str, Any]]


class BuildIn(BaseModel):
    profile: ProfileIn
    initial: float
    monthly: float = 0.0
    session_id: Optional[str] = None
    today: Optional[str] = None


class DecisionIn(BaseModel):
    status: str
    note: str = ""


@app.get("/api/status")
def status():
    fdir = DATA_DIR / "fundamentals"
    return {"version": __version__, "disclaimer": DISCLAIMER, "ocr": backend_status(),
            "fundamentals_files": len(list(fdir.glob("*.json"))) if fdir.exists() else 0,
            "licensed_data_feeds": "none configured",
            "market_data": market().status(),
            "ai": __import__("pia.ai.claude_code", fromlist=["status"]).status(),
            "trading": "disabled: research and decision support only"}


@app.post("/api/doctor/sessions")
def new_session(x_pia_user: Optional[str] = Header(None)):
    u = _user(x_pia_user)
    s = ExtractionSession()
    _sessions[(u, s.id)] = s
    _session_files[(u, s.id)] = []
    return {"session_id": s.id}


@app.post("/api/doctor/sessions/{sid}/upload")
async def upload(sid: str, files: list[UploadFile] = File(...), cloud_ocr: bool = Form(False),
                 x_pia_user: Optional[str] = Header(None)):
    u = _user(x_pia_user)
    s = _session(u, sid)
    reports = []
    for f in files:
        data = await f.read()
        try:
            meta = store().put(u, f.filename or "upload", data)
        except UploadRejected as exc:
            reports.append({"file": f.filename, "error": str(exc)})
            continue
        _session_files[(u, sid)].append(meta["id"])
        rep = s.add_file(f.filename or meta["display_name"], data, cloud_ocr=cloud_ocr)
        reports.append(rep.__dict__)
    journal().log(u, "upload", {"session": sid, "files": len(files)})
    return {"reports": reports, **s.confirmation_table()}


@app.post("/api/doctor/sessions/{sid}/manual")
def add_manual(sid: str, body: ManualIn, x_pia_user: Optional[str] = Header(None)):
    s = _session(_user(x_pia_user), sid)
    s.add_manual(body.name, body.quantity, body.avg_price, body.symbol, body.ltp, body.buy_date)
    return s.confirmation_table()


@app.get("/api/doctor/sessions/{sid}")
def get_table(sid: str, x_pia_user: Optional[str] = Header(None)):
    return _session(_user(x_pia_user), sid).confirmation_table()


@app.post("/api/doctor/sessions/{sid}/edits")
def edits(sid: str, body: EditsIn, x_pia_user: Optional[str] = Header(None)):
    s = _session(_user(x_pia_user), sid)
    s.apply_edits(body.edits)
    return s.confirmation_table()


@app.post("/api/doctor/sessions/{sid}/analyze")
def analyze(sid: str, body: AnalyzeIn, x_pia_user: Optional[str] = Header(None)):
    u = _user(x_pia_user)
    s = _session(u, sid)
    try:
        holdings = s.confirm()
    except ValueError as exc:
        raise HTTPException(409, f"Please confirm the highlighted values first. {exc}")
    if not holdings:
        raise HTTPException(400, "no holdings to analyse")
    prof = _profile(body.profile)
    today = date.fromisoformat(body.today) if body.today else None
    report = run_doctor(holdings, prof, cash=body.cash or prof.available_cash, other_assets=body.other_assets,
                        today=today)
    report["report_id"] = journal().record_report(u, report)
    report["extraction_sources"] = [{k: v for k, v in src.__dict__.items() if k != "sha256"} for src in s.sources]
    return JSONResponse(report)


@app.delete("/api/doctor/sessions/{sid}")
def delete_session(sid: str, x_pia_user: Optional[str] = Header(None)):
    u = _user(x_pia_user)
    _session(u, sid)
    n = sum(store().delete(u, fid) for fid in _session_files.pop((u, sid), []))
    _sessions.pop((u, sid), None)
    journal().log(u, "session_deleted", {"session": sid, "files_deleted": n})
    return {"deleted_files": n}


@app.get("/api/uploads")
def list_uploads(x_pia_user: Optional[str] = Header(None)):
    return store().list(_user(x_pia_user))


@app.delete("/api/uploads")
def delete_uploads(x_pia_user: Optional[str] = Header(None)):
    u = _user(x_pia_user)
    return {"deleted": store().delete_all(u)}


@app.delete("/api/uploads/{fid}")
def delete_upload(fid: str, x_pia_user: Optional[str] = Header(None)):
    try:
        ok = store().delete(_user(x_pia_user), fid)
    except PermissionError as exc:
        raise HTTPException(400, str(exc))
    if not ok:
        raise HTTPException(404, "not found")
    return {"deleted": True}


@app.post("/api/build")
def build(body: BuildIn, x_pia_user: Optional[str] = Header(None)):
    u = _user(x_pia_user)
    existing = []
    if body.session_id:
        try:
            existing = _session(u, body.session_id).confirm()
        except ValueError as exc:
            raise HTTPException(409, str(exc))
    today = date.fromisoformat(body.today) if body.today else None
    rep = build_portfolio(_profile(body.profile), body.initial, body.monthly, existing=existing, today=today)
    rep["disclaimer"] = DISCLAIMER
    journal().log(u, "build", {"initial": body.initial})
    return rep


@app.get("/api/journal/proposals")
def proposals(report_id: Optional[str] = None, x_pia_user: Optional[str] = Header(None)):
    return journal().proposals(_user(x_pia_user), report_id)


@app.post("/api/journal/proposals/{pid}")
def decide(pid: str, body: DecisionIn, x_pia_user: Optional[str] = Header(None)):
    try:
        journal().decide(_user(x_pia_user), pid, body.status, body.note)
    except (ValueError, KeyError) as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "note": "Decision recorded. No order has been placed."}


@app.get("/api/market/status")
def market_status():
    return market().status()


@app.post("/api/market/sync")
def market_sync():
    import threading
    if market().progress.get("running"):
        return {"started": False, "reason": "sync already running", **market().status()}
    threading.Thread(target=market().run, daemon=True).start()
    return {"started": True}


@app.get("/api/market/overview")
def market_overview():
    st = MarketStore(market().store.dir)
    return {"status": market().status(), "indices": st.indices(), "movers": st.movers()}


@app.get("/api/market/quote/{symbol}")
def market_quote(symbol: str):
    from ..extraction.validate import symbol_master
    from ..market.events import events_for
    from ..research.data import LocalEODProvider, corporate_actions
    h = LocalEODProvider().history(symbol)
    if not h:
        raise HTTPException(404, "no market data for this symbol")
    closes = [c for _, c, _ in h]
    last_d, last, _ = h[-1]
    prev = closes[-2] if len(closes) > 1 else None
    yr = closes[-250:]
    meta = symbol_master().get(symbol.upper(), {})
    return {"symbol": symbol.upper(), "name": meta.get("name"), "isin": meta.get("isin"), "trade_date": last_d,
            "close": last, "change_pct": round((last / prev - 1) * 100, 2) if prev else None,
            "high_52w": max(yr), "low_52w": min(yr), "return_period": round(last / yr[0] - 1, 4),
            "period_sessions": len(yr), "spark": closes[-60:], "source": "NSE Bhavcopy (end of day, split/bonus adjusted)",
            "events": events_for(symbol, h, corporate_actions(symbol))}


@app.get("/api/market/search")
def market_search(q: str = ""):
    from ..extraction.validate import symbol_master
    q = q.strip().upper()
    if len(q) < 2:
        return []
    out = [{"symbol": k, "name": v.get("name")} for k, v in symbol_master().items()
           if k.startswith(q) or q in (v.get("name") or "").upper()]
    out.sort(key=lambda r: (not r["symbol"].startswith(q), len(r["symbol"])))
    return out[:12]


# ------------------------------------------------------------------ stocks (Nifty 500 scan)
@app.get("/api/stocks")
def stocks(index: str = "nifty500"):
    from ..market import scan
    if index not in ("nifty50", "nifty100", "nifty500"):
        raise HTTPException(400, "index must be nifty50, nifty100 or nifty500")
    d = scan.scan(index)
    rows = []
    for r in d["rows"]:
        p, rs = r["price"] or {}, r["research"]
        rows.append({"symbol": r["symbol"], "name": r["name"], "industry": r["industry"], "tier": r["tier"],
                     "close": p.get("close"), "ret_1y": p.get("ret_1y"), "ret_3m": p.get("ret_3m"),
                     "volatility": p.get("volatility"), "beta": p.get("beta"), "max_drawdown": p.get("max_drawdown"),
                     "from_high": p.get("from_high"), "above_200dma": p.get("above_200dma"),
                     "adv_cr": p.get("avg_daily_value_cr"), "status": rs["status"], "verdict": rs.get("verdict"),
                     "label": rs.get("label"), "checked": rs.get("checked_by_user"), "stale": rs.get("stale"),
                     "scores": rs.get("scores")})
    return {"index": index, "as_of": d["as_of"], "count": d["count"], "coverage": d["coverage"], "rows": rows,
            "note": "Price facts describe the past year; they are not buy or sell signals."}


@app.get("/api/stocks/{symbol}/report")
def stock_report(symbol: str):
    """Plain-language research report, rebuilt from the latest data on every request."""
    from ..research.report import build_report
    if not symbol.replace("&", "").replace("-", "").isalnum() or len(symbol) > 20:
        raise HTTPException(400, "invalid symbol")
    return build_report(symbol)


@app.get("/api/stocks/{symbol}")
def stock(symbol: str):
    from ..research.explain import stock_profile
    if not symbol.replace("&", "").replace("-", "").isalnum() or len(symbol) > 20:
        raise HTTPException(400, "invalid symbol")
    return stock_profile(symbol)


# ------------------------------------------------------------------ fund portfolio disclosures
@app.get("/api/funds")
def funds_list():
    from ..research.data import FundHoldingsStore
    return FundHoldingsStore().list()


@app.post("/api/funds/import")
async def funds_import(file: UploadFile = File(...), key: str = Form("")):
    from ..market.disclosure import import_file
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(413, "file too large (15 MB max)")
    if key and not key.replace("_", "").isalnum():
        raise HTTPException(400, "key: letters and digits only")
    try:
        return {"imported": import_file(file.filename or "upload.xlsx", data, key or None)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.delete("/api/funds/{key}")
def funds_delete(key: str):
    if not key.replace("_", "").isalnum():
        raise HTTPException(400, "invalid key")
    p = DATA_DIR / "funds" / f"{key.upper()}.json"
    if not p.exists():
        raise HTTPException(404, "not found")
    p.unlink()
    return {"deleted": True}


# ------------------------------------------------------------------ monitoring (agent team)
class MonitorSaveIn(BaseModel):
    session_id: str
    profile: ProfileIn
    cash: float = 0.0
    other_assets: dict[str, float] = {}


class SettingsIn(BaseModel):
    enabled: Optional[bool] = None
    language: Optional[str] = None
    coverage_per_day: Optional[int] = None
    agents: Optional[dict[str, bool]] = None


def _portfolio_summary() -> Optional[dict]:
    from ..agents import store as mstore
    pf = mstore.load_portfolio()
    if not pf:
        return None
    return {"saved": pf["saved"], "holdings": len(pf["holdings"]),
            "symbols": [h["symbol"] for h in pf["holdings"]], "cash": pf.get("cash", 0)}


@app.post("/api/monitor/portfolio")
def monitor_save(body: MonitorSaveIn, x_pia_user: Optional[str] = Header(None)):
    import threading
    from ..agents import store as mstore
    u = _user(x_pia_user)
    try:
        holdings = _session(u, body.session_id).confirm()
    except ValueError as exc:
        raise HTTPException(409, f"Please confirm the highlighted values first. {exc}")
    if not holdings:
        raise HTTPException(400, "no holdings to save")
    pf = mstore.save_portfolio([mstore.holding_to_dict(h) for h in holdings], body.profile.model_dump(),
                               body.cash, body.other_assets)
    threading.Thread(target=mstore.reanalyse, args=(pf,), daemon=True).start()
    journal().log(u, "monitor_saved", {"holdings": len(holdings)})
    return {"saved": True, "portfolio": _portfolio_summary(),
            "note": "Saved encrypted on this computer. Turn on monitoring on the Monitor page to let the agents run."}


@app.delete("/api/monitor/portfolio")
def monitor_delete():
    from ..agents import store as mstore
    return {"deleted": mstore.delete_portfolio()}


@app.get("/api/monitor")
def monitor_overview():
    from ..agents import scheduler, store as mstore
    from ..ai import claude_code
    briefs = mstore.insights(agent="chief", limit=1)
    rep = mstore.latest_report()
    return {"settings": mstore.settings(), "agents": scheduler.agent_status(), "ai": claude_code.status(),
            "portfolio": _portfolio_summary(), "brief": briefs[0] if briefs else None,
            "report": {"generated_on": rep.get("generated_on"), "summary": rep.get("summary"),
                       "actions": rep.get("actions", [])} if rep else None,
            "fundamentals_queue": mstore.get_state("fundamentals_queue", [])}


@app.post("/api/monitor/settings")
def monitor_settings(body: SettingsIn):
    from ..agents import store as mstore
    return mstore.update_settings({k: v for k, v in body.model_dump().items() if v is not None})


@app.post("/api/monitor/agents/{key}/run")
def monitor_run(key: str):
    from ..agents import scheduler, store as mstore
    from ..agents.team import AGENTS
    if key not in AGENTS:
        raise HTTPException(404, "unknown agent")
    if AGENTS[key].get("needs_portfolio", True) and key != "market" and not mstore.load_portfolio():
        raise HTTPException(409, "Save a portfolio for monitoring first (Doctor → Save for monitoring).")
    return scheduler.run_async(key)


@app.get("/api/monitor/insights")
def monitor_insights(since: float = 0, symbol: Optional[str] = None, agent: Optional[str] = None, limit: int = 200):
    from ..agents import store as mstore
    return mstore.insights(since=since, limit=min(limit, 500), symbol=symbol, agent=agent)


@app.get("/api/reports/latest")
def latest_report():
    from ..agents import store as mstore
    rep = mstore.latest_report()
    if not rep:
        raise HTTPException(404, "no saved report yet")
    return rep


# ------------------------------------------------------------------ AI (Claude Code, no API key)
class ResearchIn(BaseModel):
    symbols: list[str]


class AskIn(BaseModel):
    question: str
    context: dict = {}


class ShortlistIn(BaseModel):
    bucket: str
    candidates: list[dict]


def _ai_ready():
    from ..ai import claude_code
    if not claude_code.find_cli():
        raise HTTPException(503, "Claude Code was not found on this computer. Install Claude Code and sign in "
                                 "with your Claude account, or set PIA_CLAUDE_BIN.")


def _compact_report(rep: dict) -> dict:
    keep = ("summary", "action_summary", "actions", "concentration", "expectation_check", "risk_profile", "limits",
            "restructuring", "lookthrough", "new_allocation", "monthly_plan", "plan_sections", "stock_selection",
            "allocation", "profile", "warnings", "data_sources")
    out = {k: rep[k] for k in keep if k in rep}
    if "positions" in rep:
        out["positions"] = [{k: p.get(k) for k in ("symbol", "name", "asset_class", "quantity", "price", "invested", "value", "weight", "pnl", "sector",
                                    "research", "events")}
                            for p in rep["positions"]]
    if "plan_sections" in out:
        out["plan_sections"] = [{k: v for k, v in s.items() if k != "candidates"} for s in out["plan_sections"]]
    return out or rep


@app.get("/api/ai/status")
def ai_status():
    from ..ai import claude_code, jobs
    return {**claude_code.status(), "jobs": jobs.recent(10)}


@app.post("/api/ai/research")
def ai_research(body: ResearchIn):
    from ..ai import jobs
    from ..ai.research import research_company
    from ..extraction.validate import symbol_master
    from ..research.data import LocalEODProvider
    _ai_ready()
    master, eod, out = symbol_master(), LocalEODProvider(), []
    for raw in body.symbols[:10]:
        sym = raw.strip().upper()
        if not sym.replace("&", "").replace("-", "").isalnum():
            continue
        h = eod.history(sym)
        out.append({"symbol": sym, "job": jobs.submit("research", f"Research {sym}", research_company, sym,
                                                       master.get(sym, {}).get("name", ""), h[-1][1] if h else None)})
    return {"jobs": out, "note": "Each company takes 1-3 minutes and uses your Claude plan's limits."}


@app.get("/api/ai/jobs")
def ai_jobs():
    from ..ai import jobs
    return jobs.recent(30)


@app.get("/api/ai/jobs/{jid}")
def ai_job(jid: str):
    from ..ai import jobs
    j = jobs.get(jid)
    if not j:
        raise HTTPException(404, "job not found")
    return j


@app.get("/api/ai/fundamentals")
def ai_fundamentals():
    import json as _json
    out = []
    for f in sorted((DATA_DIR / "fundamentals").glob("*.json")):
        try:
            d = _json.loads(f.read_text())
        except ValueError:
            continue
        prov = d.get("provenance") or {}
        out.append({"symbol": d.get("symbol", f.stem), "name": d.get("name"), "sector": d.get("sector"),
                    "as_of": d.get("as_of"), "years": len(d.get("annual", [])), "is_demo": bool(d.get("is_demo")),
                    "source": "demo (fictional)" if d.get("is_demo") else prov.get("method", "file"),
                    "user_verified": prov.get("user_verified"), "issues": prov.get("issues", []),
                    "notes": prov.get("notes", ""), "sources": d.get("sources", [])[:12],
                    "annual": d.get("annual", [])})
    return out


@app.post("/api/fundamentals/import-screener")
async def fundamentals_import_screener(file: UploadFile = File(...), symbol: str = Form(...)):
    from ..market import scan
    from ..research.screener_import import import_screener
    sym = symbol.strip().upper()
    if not sym.replace("&", "").replace("-", "").isalnum() or len(sym) > 20:
        raise HTTPException(400, "invalid symbol")
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "file too large (10 MB max)")
    try:
        out = import_screener(sym, data)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    scan.clear()
    return out


# ------------------------------------------------------------------ pick journal
class JournalIn(BaseModel):
    picks: list[dict]
    source: str = "Build"


@app.get("/api/journal")
def journal_list():
    from ..research import journal
    return journal.review()


@app.post("/api/journal")
def journal_add(body: JournalIn):
    from ..research import journal
    if not body.picks or len(body.picks) > 30:
        raise HTTPException(400, "send 1 to 30 picks")
    added = journal.add(body.picks, source=body.source[:30])
    if not added:
        raise HTTPException(400, "none of these companies has researched data and an NSE price")
    return {"added": len(added), "symbols": [e["symbol"] for e in added]}


@app.post("/api/journal/{entry_id}/close")
def journal_close(entry_id: str):
    from ..research import journal
    e = journal.close(entry_id)
    if not e:
        raise HTTPException(404, "entry not found or already closed")
    return e


@app.delete("/api/journal/{entry_id}")
def journal_delete(entry_id: str):
    from ..research import journal
    if not journal.delete(entry_id):
        raise HTTPException(404, "entry not found")
    return {"deleted": True}


@app.post("/api/ai/fundamentals/{symbol}/verify")
def ai_verify(symbol: str):
    from ..ai.research import mark_verified
    if not mark_verified(symbol):
        raise HTTPException(404, "no fundamentals file for this symbol")
    return {"verified": True}


@app.post("/api/ai/ask")
def ai_ask(body: AskIn):
    from ..ai.research import ask
    _ai_ready()
    q = body.question.strip()
    if not q or len(q) > 2000:
        raise HTTPException(400, "ask a question of up to 2000 characters")
    return {"answer": ask(q, _compact_report(body.context))}


@app.post("/api/ai/shortlist")
def ai_shortlist(body: ShortlistIn):
    from ..ai import jobs
    from ..ai.research import shortlist_funds
    _ai_ready()
    return {"job": jobs.submit("shortlist", f"Shortlist: {body.bucket[:40]}", shortlist_funds, body.bucket[:120],
                               body.candidates[:60])}


@app.get("/api/sample/{name}")
def sample(name: str):
    p = (Path(__file__).resolve().parents[2] / "samples" / name).resolve()
    if p.parent != (Path(__file__).resolve().parents[2] / "samples").resolve() or not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


if WEB.exists():
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")


def main():
    import uvicorn
    uvicorn.run(app, host=os.getenv("PIA_HOST", "127.0.0.1"), port=int(os.getenv("PIA_PORT", "8765")))


if __name__ == "__main__":
    main()
