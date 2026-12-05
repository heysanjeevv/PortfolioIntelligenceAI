"""Daily scan of the Nifty 500: price facts for every company, plus research status where fundamentals exist.

Everything is computed in Python from NSE end-of-day files (split/bonus adjusted). Price facts describe what
happened; they are not buy or sell signals. A company is only called "passes all checks" when its
fundamentals, quality, governance and valuation checks pass (the same bar Build uses for stock picks).
"""
from __future__ import annotations

import csv
import json
import math
import threading
from datetime import date
from typing import Optional

from ..research.data import MARKET_DIR, FundamentalsStore, LocalEODProvider, PriceChain
from . import members

_cache: dict = {}
_lock = threading.Lock()


def clear() -> None:
    _cache.clear()


def _index_closes(name: str = "Nifty 50") -> dict[str, float]:
    p = MARKET_DIR / "nse_indices.csv"
    if not p.exists():
        return {}
    out = {}
    with p.open() as f:
        for r in csv.DictReader(f):
            if r["index"] == name and r["close"]:
                out[r["trade_date"]] = float(r["close"])
    return out


def _rets(xs: list[float]) -> list[float]:
    return [b / a - 1 for a, b in zip(xs, xs[1:]) if a]


def price_facts(hist: list, nifty: dict[str, float]) -> Optional[dict]:
    if len(hist) < 30:
        return None
    dates = [d.isoformat() for d, _, _ in hist]
    px = [c for _, c, _ in hist]
    last = px[-1]
    r = _rets(px)
    vol = (sum((x - sum(r) / len(r)) ** 2 for x in r) / (len(r) - 1)) ** 0.5 * math.sqrt(252) if len(r) > 2 else None
    peak, mdd = px[0], 0.0
    for x in px:
        peak = max(peak, x)
        mdd = min(mdd, x / peak - 1)
    beta = None
    common = [i for i, d in enumerate(dates) if d in nifty]
    if len(common) > 60:
        a = [px[i] for i in common]
        b = [nifty[dates[i]] for i in common]
        ra, rb = _rets(a), _rets(b)
        mb = sum(rb) / len(rb)
        var = sum((y - mb) ** 2 for y in rb)
        if var:
            ma = sum(ra) / len(ra)
            beta = sum((x - ma) * (y - mb) for x, y in zip(ra, rb)) / var
    ret = lambda n: (last / px[-n - 1] - 1) if len(px) > n else None  # noqa: E731
    dma200 = sum(px[-200:]) / 200 if len(px) >= 200 else None
    adv = sum(t for _, _, t in hist[-20:]) / min(20, len(hist)) / 1e7
    return {"close": last, "date": dates[-1], "ret_1m": ret(21), "ret_3m": ret(63), "ret_1y": last / px[0] - 1,
            "sessions": len(px), "volatility": vol, "max_drawdown": mdd, "beta": beta,
            "from_high": last / max(px) - 1, "above_200dma": (last > dma200) if dma200 else None,
            "avg_daily_value_cr": round(adv, 2)}


def stock_verdict(res) -> tuple[str, str]:
    """The Build bar for a direct-stock pick. Returns (code, plain-language reason)."""
    fq, fu, va = res.score("business_quality"), res.score("fundamental"), res.score("valuation")
    if None in (fq, fu, va):
        return "insufficient", "not enough data to judge"
    if res.illiquid:
        return "illiquid", "trades too thinly"
    if res.thesis_health != "intact":
        return "thesis", f"business trend is {res.thesis_health}"
    gv = res.opinions.get("governance")
    if gv and gv.score is not None and gv.score < 60:
        return "governance", "governance concerns"
    fz = res.opinions.get("forensic")
    if fz and fz.score is not None and fz.score < 50:
        reds = [s.split(":", 1)[1] for s in fz.signals if s.startswith("red:")]
        return "forensic", "accounting red flags: " + (", ".join(reds[:3]).lower() if reds else f"score {fz.score:.0f}/100")
    kc = (res.deep or {}).get("kill_criteria") or {}
    if kc.get("status") == "broken":
        return "thesis", f"{kc['breached']} of its kill criteria are breached"
    already = [c["text"] for c in kc.get("criteria", []) if c["status"] == "breached"]
    if already:                                   # a new idea must not start with its exit condition already met
        return "weak", "already fails a kill criterion: " + already[0].lower()
    rd = (res.deep or {}).get("reverse_dcf") or {}
    if rd.get("implied") is not None and rd.get("actual") is not None and rd["implied"] - rd["actual"] > 0.10 and va < 55:
        return "expensive", (f"price assumes {rd['implied']:.0%} growth a year against {rd['actual']:.0%} delivered")
    cfs = (res.deep or {}).get("cash_flow_score")
    if rd.get("unexplained") and cfs is not None and cfs < 25 and va < 65:
        return "expensive", "no realistic growth rate explains today's price (cash-flow check)"
    if va < 45:
        return "expensive", f"good business but priced high now (valuation {va:.0f}/100)" if fq >= 65 else \
            f"priced high now (valuation {va:.0f}/100)"
    if fq < 65 or fu < 60:
        return "weak", f"quality {fq:.0f} / fundamentals {fu:.0f} below the bar"
    se = res.opinions.get("sector")
    if se and se.score is not None and se.score < 50:
        return "weak", f"below the norms for its sector (sector score {se.score:.0f}/100)"
    return "passes", f"quality {fq:.0f}, fundamentals {fu:.0f}, valuation {va:.0f}"


def research_status(symbol: str, store: FundamentalsStore, eod, chain, today: date) -> dict:
    from ..research.analysts import research_stock
    from ..research.data import sector_for
    f = store.get(symbol)
    if f is None:
        return {"status": "pending", "label": "Fundamentals not collected yet"}
    if f.is_demo:
        return {"status": "demo", "label": "Fictional demo"}
    res = research_stock(symbol, f.name, f, chain.resolve(symbol).quote, eod, today, sector_for(symbol, f))
    code, why = stock_verdict(res)
    s = res.scores if isinstance(getattr(res, "scores", None), dict) else {k: res.score(k) for k in
        ("fundamental", "business_quality", "governance", "valuation", "risk", "data_confidence", "forensic", "sector")}
    s["cash_flow"] = (res.deep or {}).get("cash_flow_score")
    stale = bool(f.as_of and (today - f.as_of).days > 120)
    return {"status": "researched", "verdict": code, "why": why, "scores": s, "as_of": f.as_of.isoformat() if f.as_of else None,
            "checked_by_user": not f.ai_unverified, "stale": stale, "thesis": res.thesis_health,
            "label": ("Passes all checks" if code == "passes" else why.capitalize())}


def scan(index: str = "nifty500", today: Optional[date] = None, force: bool = False) -> dict:
    """Scan every member of the index. Cached in memory until the next market sync."""
    key = (index, today)
    with _lock:
        if not force and key in _cache:
            return _cache[key]
        today = today or date.today()
        eod, store = LocalEODProvider(today=today), FundamentalsStore()
        chain, nifty = PriceChain([eod]), _index_closes()
        rows, counts = [], {"pending": 0, "researched": 0, "passes": 0}
        for m in members.universe(index):
            sym = m["symbol"]
            pf = price_facts(eod.history(sym), nifty)
            rs = research_status(sym, store, eod, chain, today)
            counts["researched" if rs["status"] == "researched" else "pending"] += rs["status"] in ("researched", "pending")
            counts["passes"] += rs.get("verdict") == "passes"
            rows.append({"symbol": sym, "name": m["name"], "industry": m["industry"], "tier": members.tier(sym),
                         "price": pf, "research": rs})
        out = {"index": index, "as_of": max((r["price"]["date"] for r in rows if r["price"]), default=None),
               "count": len(rows), "coverage": counts, "rows": rows}
        _cache[key] = out
        try:
            (MARKET_DIR / f"scan_{index}.json").write_text(json.dumps(out, default=str))
        except OSError:
            pass
        return out


def priority_queue(index: str = "nifty500", today: Optional[date] = None) -> list[str]:
    """Companies to research next: missing first (Nifty 50, then 100, then 500), then stale, then thin files."""
    today = today or date.today()
    store = FundamentalsStore()
    order = {"Nifty 50": 0, "Nifty 100": 1, "Nifty 500": 2}
    missing, thin, stale = [], [], []
    for m in members.universe(index):
        f = store.get(m["symbol"])
        t = order.get(members.tier(m["symbol"]) or "", 3)
        if f is None:
            missing.append((t, m["symbol"]))
        elif f.is_demo:
            continue
        elif f.as_of and (today - f.as_of).days > 120:
            stale.append(((today - f.as_of).days * -1, m["symbol"]))
        elif f.ai_unverified and f.template not in ("bank", "nbfc") and f.annual and \
                f.annual[-1].get("receivables") is None:
            thin.append((t, m["symbol"]))          # collected before balance-sheet detail was requested
    return [s for _, s in sorted(missing)] + [s for _, s in sorted(stale)] + [s for _, s in sorted(thin)]
