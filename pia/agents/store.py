"""Persistent state for monitoring: the saved portfolio (encrypted), agent findings, agent runs, settings."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from datetime import date
from pathlib import Path
from typing import Any, Optional

from cryptography.fernet import Fernet

from ..research.data import DATA_DIR

MON_DIR = Path(os.getenv("PIA_MONITOR_DIR", DATA_DIR / "monitor"))
_lock = threading.Lock()


def _dir() -> Path:
    MON_DIR.mkdir(parents=True, exist_ok=True)
    return MON_DIR


def _fernet() -> Fernet:
    env = os.getenv("PIA_SECRET_KEY")
    if env:
        return Fernet(env.encode())
    kf = _dir() / ".key"
    if not kf.exists():
        kf.write_bytes(Fernet.generate_key())
        os.chmod(kf, 0o600)
    return Fernet(kf.read_bytes())


def _db() -> sqlite3.Connection:
    c = sqlite3.connect(_dir() / "monitor.db", check_same_thread=False)
    c.execute("""CREATE TABLE IF NOT EXISTS insights(id TEXT PRIMARY KEY, created REAL, agent TEXT, symbol TEXT,
                 severity TEXT, title TEXT, body TEXT, url TEXT, data TEXT, dedupe TEXT UNIQUE, read INTEGER DEFAULT 0)""")
    c.execute("""CREATE TABLE IF NOT EXISTS runs(agent TEXT PRIMARY KEY, last_start REAL, last_end REAL, status TEXT,
                 error TEXT, summary TEXT)""")
    c.execute("CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT)")
    return c


# ------------------------------------------------------------------ portfolio
def save_portfolio(holdings: list[dict], profile: dict, cash: float = 0.0, other_assets: Optional[dict] = None) -> dict:
    doc = {"saved": time.time(), "holdings": holdings, "profile": profile, "cash": cash, "other_assets": other_assets or {}}
    (_dir() / "portfolio.enc").write_bytes(_fernet().encrypt(json.dumps(doc, default=str).encode()))
    return doc


def load_portfolio() -> Optional[dict]:
    p = _dir() / "portfolio.enc"
    if not p.exists():
        return None
    return json.loads(_fernet().decrypt(p.read_bytes()))


def delete_portfolio() -> bool:
    removed = False
    for name in ("portfolio.enc", "latest_report.enc"):
        p = _dir() / name
        if p.exists():
            p.unlink()
            removed = True
    return removed


def holdings_from_portfolio(pf: dict):
    from ..models import Holding, InstrumentType, Lot
    out = []
    for h in pf["holdings"]:
        lots = [Lot(int(l["quantity"]), float(l["price"]), date.fromisoformat(l["buy_date"]) if l.get("buy_date") else None)
                for l in h.get("lots", [])]
        out.append(Holding(symbol=h["symbol"], name=h.get("name") or h["symbol"], quantity=float(h["quantity"]),
                           avg_price=h.get("avg_price"), instrument_type=InstrumentType(h.get("instrument_type", "EQUITY")),
                           ltp=h.get("ltp"), lots=lots, verified=True, account=h.get("account", "primary"),
                           isin=h.get("isin"), sector=h.get("sector")))
    return out


def holding_to_dict(h) -> dict:
    return {"symbol": h.symbol, "name": h.name, "quantity": h.quantity, "avg_price": h.avg_price,
            "instrument_type": h.instrument_type.value, "ltp": h.ltp, "account": h.account, "isin": h.isin,
            "sector": h.sector, "lots": [{"quantity": l.quantity, "price": l.price,
                                          "buy_date": l.buy_date.isoformat() if l.buy_date else None} for l in h.lots]}


def reanalyse(pf: dict) -> dict:
    """Re-run the deterministic analysis on the saved portfolio and record what changed."""
    from ..doctor.run import run_doctor
    from ..journal.journal import monitor
    from ..models import InvestorProfile
    names = set(InvestorProfile.__dataclass_fields__)
    prof = InvestorProfile(**{k: v for k, v in (pf.get("profile") or {}).items() if k in names})
    rep = run_doctor(holdings_from_portfolio(pf), prof, cash=pf.get("cash", 0), other_assets=pf.get("other_assets"))
    prev = latest_report()
    changes = monitor(prev, rep) if prev else []
    for ch in changes:
        sev = "alert" if ch["type"] in ("action", "thesis") else "watch"
        label = {"action": "Proposal changed", "thesis": "Thesis health changed"}.get(ch["type"], ch["type"].replace("_", " ").capitalize() + " changed")
        add_insight("market", ch.get("symbol", ""), sev, f"{label}: {ch.get('from')} \u2192 {ch.get('to')}", "", "", ch,
                    dedupe_key=f"chg:{ch.get('symbol')}:{ch['type']}:{json.dumps(ch, sort_keys=True, default=str)[:120]}")
    for p in rep.get("positions", []):
        for e in p.get("events", []):
            if e["severity"] in ("watch", "alert"):
                add_insight("market", p["symbol"], e["severity"], e["text"], "", "", e,
                            dedupe_key=f"ev:{p['symbol']}:{e['type']}:{e['date']}")
    (_dir() / "latest_report.enc").write_bytes(_fernet().encrypt(json.dumps(rep, default=str).encode()))
    return {"changes": len(changes), "generated_on": rep.get("generated_on")}


def latest_report() -> Optional[dict]:
    p = _dir() / "latest_report.enc"
    if not p.exists():
        return None
    try:
        return json.loads(_fernet().decrypt(p.read_bytes()))
    except Exception:  # noqa: BLE001 - key rotated or file damaged: treat as absent
        return None


def store_report(rep: dict) -> None:
    (_dir() / "latest_report.enc").write_bytes(_fernet().encrypt(json.dumps(rep, default=str).encode()))


# ------------------------------------------------------------------ insights
def add_insight(agent: str, symbol: str, severity: str, title: str, body: str = "", url: str = "",
                data: Any = None, dedupe_key: Optional[str] = None) -> int:
    with _lock, _db() as c:
        try:
            c.execute("INSERT INTO insights(id,created,agent,symbol,severity,title,body,url,data,dedupe) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (uuid.uuid4().hex[:12], time.time(), agent, symbol or "", severity, title[:300], body or "",
                       url or "", json.dumps(data, default=str) if data is not None else None, dedupe_key))
            return 1
        except sqlite3.IntegrityError:
            return 0


def insights(since: float = 0, limit: int = 200, symbol: Optional[str] = None, agent: Optional[str] = None) -> list[dict]:
    q, args = "SELECT id,created,agent,symbol,severity,title,body,url,data,read FROM insights WHERE created>=?", [since]
    if symbol:
        q += " AND symbol=?"
        args.append(symbol)
    if agent:
        q += " AND agent=?"
        args.append(agent)
    q += " ORDER BY created DESC LIMIT ?"
    args.append(limit)
    with _db() as c:
        rows = c.execute(q, args).fetchall()
    keys = ["id", "created", "agent", "symbol", "severity", "title", "body", "url", "data", "read"]
    out = []
    for r in rows:
        d = dict(zip(keys, r))
        d["data"] = json.loads(d["data"]) if d["data"] else None
        out.append(d)
    return out


# ------------------------------------------------------------------ runs, state, settings
def record_run(agent: str, status: str, start: float, error: str = "", summary: Any = None) -> None:
    with _lock, _db() as c:
        c.execute("INSERT OR REPLACE INTO runs VALUES(?,?,?,?,?,?)",
                  (agent, start, time.time() if status != "running" else None, status, error,
                   json.dumps(summary, default=str)[:4000] if summary is not None else None))


def runs() -> dict:
    with _db() as c:
        rows = c.execute("SELECT agent,last_start,last_end,status,error,summary FROM runs").fetchall()
    return {r[0]: {"last_start": r[1], "last_end": r[2], "status": r[3], "error": r[4],
                   "summary": json.loads(r[5]) if r[5] else None} for r in rows}


def get_state(k: str, default=None):
    with _db() as c:
        r = c.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
    return json.loads(r[0]) if r else default


def set_state(k: str, v) -> None:
    with _lock, _db() as c:
        c.execute("INSERT OR REPLACE INTO kv VALUES(?,?)", (k, json.dumps(v, default=str)))


DEFAULT_SETTINGS = {"enabled": False, "language": "English", "coverage_per_day": 10,
                    "agents": {"market": True, "news": True, "results": True, "annual_report": True, "funds": True,
                               "fundamentals": True, "coverage": True, "thesis": True, "chief": True}}


def settings() -> dict:
    s = get_state("settings", None) or {}
    return {**DEFAULT_SETTINGS, **s, "agents": {**DEFAULT_SETTINGS["agents"], **(s.get("agents") or {})}}


def update_settings(patch: dict) -> dict:
    s = settings()
    if "agents" in patch:
        s["agents"].update({k: bool(v) for k, v in patch["agents"].items() if k in s["agents"]})
    if "coverage_per_day" in patch:
        s["coverage_per_day"] = max(0, min(50, int(patch["coverage_per_day"])))
    for k in ("enabled", "language"):
        if k in patch:
            s[k] = patch[k]
    set_state("settings", s)
    return s


def request_fundamentals(symbols: list[str], reason: str = "") -> None:
    q = get_state("fundamentals_queue", [])
    for s in symbols:
        if s not in q:
            q.append(s)
    set_state("fundamentals_queue", q)
