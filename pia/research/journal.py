"""Pick journal: a written record of every stock idea, so the process can be judged on results.

When you add a pick, the journal freezes what was known that day: price, scores, verdict, bear/base/bull values
and the kill criteria. Later it shows, computed from NSE end-of-day files:
- return since the pick vs Nifty 50 over the same days (the fair comparison);
- whether the kill criteria still hold on the latest fundamentals;
- a hit rate: share of picks older than 90 days that beat Nifty 50.

Nothing here places an order. Entries are ideas you recorded, whether or not you bought them.
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import date
from pathlib import Path
from typing import Optional

from .data import DATA_DIR

_lock = threading.Lock()
JUDGE_AFTER_DAYS = 90


def _path() -> Path:
    d = Path(os.getenv("PIA_JOURNAL_DIR", DATA_DIR / "journal"))
    d.mkdir(parents=True, exist_ok=True)
    return d / "picks.json"


def _load() -> list[dict]:
    p = _path()
    return json.loads(p.read_text()) if p.exists() else []


def _save(rows: list[dict]) -> None:
    _path().write_text(json.dumps(rows, indent=1, default=str))


def _research(sym: str, today: date):
    from . import deep as dp
    from .analysts import compute_metrics, research_stock
    from .data import FundamentalsStore, LocalEODProvider, PriceChain, sector_for
    f = FundamentalsStore().get(sym)
    if f is None or f.is_demo:
        return None, None, None
    eod = LocalEODProvider(today=today)
    res = research_stock(sym, f.name, f, PriceChain([eod]).resolve(sym).quote, eod, today, sector_for(sym, f))
    m = compute_metrics(f)
    fz = dp.forensic(f)
    return res, dp.kill_criteria(f, m, fz), dp.current_values(f, m, fz)


def add(picks: list[dict], today: Optional[date] = None, source: str = "Build") -> list[dict]:
    """picks: [{symbol, price?, quantity?, strategy?, risk?, why?}]. Returns the stored entries."""
    from ..market.scan import stock_verdict
    today = today or date.today()
    out = []
    with _lock:
        rows = _load()
        for p in picks:
            sym = str(p.get("symbol", "")).upper()
            if not sym or not sym.replace("&", "").replace("-", "").isalnum():
                continue
            res, crit, _ = _research(sym, today)
            if res is None:
                continue
            if res.price is None:
                continue
            code, why = stock_verdict(res)
            sc = (res.deep or {}).get("scenarios") or {}
            e = {"id": uuid.uuid4().hex[:10], "symbol": sym, "name": res.name, "added": today.isoformat(),
                 "price": res.price, "price_date": res.price_date, "quantity": p.get("quantity"),
                 "strategy": p.get("strategy"), "risk": p.get("risk"), "source": source,
                 "why": str(p.get("why") or why)[:300], "verdict": code,
                 "scores": {k: (None if v.score is None else round(v.score, 1)) for k, v in res.opinions.items()},
                 "bear": (sc.get("bear") or {}).get("value"), "base": (sc.get("base") or {}).get("value"),
                 "bull": (sc.get("bull") or {}).get("value"), "kill_criteria": crit, "last_status": "intact",
                 "checked_by_user": not _unverified(sym), "closed": None}
            rows.append(e)
            out.append(e)
        _save(rows)
    return out


def _unverified(sym: str) -> bool:
    from .data import FundamentalsStore
    f = FundamentalsStore().get(sym)
    return bool(f and f.ai_unverified)


def _close_on(series: dict[str, float], day: str) -> Optional[float]:
    keys = [d for d in series if d <= day]
    return series[max(keys)] if keys else None


def review(today: Optional[date] = None) -> dict:
    """Every entry with performance vs Nifty 50 and its kill-criteria status, plus the hit rate."""
    from ..market.scan import _index_closes
    from .data import LocalEODProvider
    from .deep import evaluate_kill
    today = today or date.today()
    eod = LocalEODProvider(today=today)
    nifty = _index_closes()
    last_day = max(nifty) if nifty else None
    rows, judged = [], []
    for e in _load():
        hist = eod.history(e["symbol"])
        now = hist[-1][1] if hist else None
        end = e["closed"]["price"] if e.get("closed") else now
        end_day = e["closed"]["date"] if e.get("closed") else last_day
        n0 = _close_on(nifty, e["price_date"] or e["added"]) if nifty else None
        n1 = _close_on(nifty, end_day) if nifty and end_day else None
        ret = None if end is None else end / e["price"] - 1
        nret = None if not (n0 and n1) else n1 / n0 - 1
        exc = None if ret is None or nret is None else ret - nret
        days = (date.fromisoformat(end_day) - date.fromisoformat(e["added"])).days if end_day else 0
        _, _, vals = _research(e["symbol"], today)
        kc = evaluate_kill(e.get("kill_criteria") or [], vals) if vals else {"status": "unknown", "criteria": [], "breached": 0}
        flags = []
        if now is not None and e.get("bear") and now < e["bear"]:
            flags.append("price is below the bear-case value set at the pick")
        if kc["status"] in ("weakening", "broken"):
            flags.append(f"{kc['breached']} kill criterion/criteria breached")
        r = {**e, "now": now, "return": ret, "nifty_return": nret, "excess": exc, "days": days,
             "thesis": kc, "flags": flags, "judged": days >= JUDGE_AFTER_DAYS and exc is not None}
        rows.append(r)
        if r["judged"]:
            judged.append(exc)
    beat = sum(1 for x in judged if x > 0)
    summary = {"entries": len(rows), "open": sum(1 for r in rows if not r.get("closed")), "judged": len(judged),
               "beat_nifty": beat, "hit_rate": (beat / len(judged)) if judged else None,
               "avg_excess": (sum(judged) / len(judged)) if judged else None,
               "note": (f"A pick is judged after {JUDGE_AFTER_DAYS} days. " +
                        ("No pick is old enough to judge yet." if not judged else
                         f"{beat} of {len(judged)} judged picks beat Nifty 50.") +
                        " Twenty or more judged picks are needed before the hit rate means much.")}
    return {"summary": summary, "entries": sorted(rows, key=lambda r: r["added"], reverse=True)}


def close(entry_id: str, today: Optional[date] = None) -> Optional[dict]:
    from .data import LocalEODProvider
    today = today or date.today()
    with _lock:
        rows = _load()
        for e in rows:
            if e["id"] == entry_id and not e.get("closed"):
                hist = LocalEODProvider(today=today).history(e["symbol"])
                if not hist:
                    return None
                e["closed"] = {"date": hist[-1][0].isoformat(), "price": hist[-1][1]}
                _save(rows)
                return e
    return None


def delete(entry_id: str) -> bool:
    with _lock:
        rows = _load()
        keep = [e for e in rows if e["id"] != entry_id]
        _save(keep)
        return len(keep) != len(rows)


def update_status(entry_id: str, status: str) -> None:
    with _lock:
        rows = _load()
        for e in rows:
            if e["id"] == entry_id:
                e["last_status"] = status
        _save(rows)
