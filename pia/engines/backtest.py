"""How a portfolio mix would have behaved over the stored price history (about one year of NSE sessions).

Buy-and-hold from the first session: each holding's starting rupee value is converted to units at that day's
(split/bonus adjusted) close and held. Instruments without NSE history use a disclosed proxy:
- equity mutual funds: the fund's disclosed stock basket when it covers at least half the fund, else Nifty BeES
- debt: GILT5YBEES (5-year government bond ETF); gold: GOLDBEES; cash: grows at an assumed 6.5% a year

This is a look-back, not a forecast. A proposed portfolio is chosen with today's information, so its past
result is not proof that it is better. One year is a short window; results are shown with that warning.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Optional

from ..research.data import FundHoldingsStore, LocalEODProvider

PROXY = {"equity": "NIFTYBEES", "debt": "GILT5YBEES", "gold": "GOLDBEES"}
CASH_RATE = 0.065
BENCH = "NIFTYBEES"


def _series(eod: LocalEODProvider, sym: str) -> dict[str, float]:
    return {d.isoformat(): c for d, c, _ in eod.history(sym)}


class _Resolver:
    def __init__(self, eod: LocalEODProvider):
        self.eod, self.funds, self.cache, self.notes = eod, FundHoldingsStore(), {}, []

    def series(self, sym: str) -> dict[str, float]:
        if sym not in self.cache:
            self.cache[sym] = _series(self.eod, sym)
        return self.cache[sym]

    def legs(self, item: dict) -> list[tuple[str, float]]:
        """[(nse_symbol, share)] for one holding; ('CASH', 1.0) for cash."""
        kind, sym = item.get("kind"), (item.get("symbol") or "").upper()
        if kind == "cash":
            return [("CASH", 1.0)]
        if kind in ("stock", "etf") and len(self.series(sym)) > 20:
            return [(sym, 1.0)]
        if kind == "fund":
            fm = self.funds.get(sym, name=item.get("name"), isin=item.get("isin"))
            if fm and not fm.get("is_demo"):
                hs = [(h["symbol"], h["weight"]) for h in fm.get("holdings", []) if len(self.series(h["symbol"])) > 20]
                cov = sum(w for _, w in hs)
                if cov >= 0.5:
                    self.notes.append(f"{item.get('name') or sym}: replayed from its disclosed stock basket "
                                      f"({cov:.0%} of the fund, as of {fm.get('as_of')}).")
                    return [(s, w / cov) for s, w in hs]
        ac = item.get("asset_class", "equity")
        proxy = PROXY.get(ac, PROXY["equity"])
        if kind != "proxy":
            self.notes.append(f"{item.get('name') or sym or ac}: no price history of its own, replayed with {proxy}.")
        return [(proxy, 1.0)]


def run(portfolios: dict[str, list[dict]], today: Optional[date] = None, window: int = 63, step: int = 21) -> dict:
    """portfolios: {label: [{kind: stock|etf|fund|proxy|cash, symbol?, name?, isin?, asset_class?, value}]}"""
    eod = LocalEODProvider(today=today)
    rv = _Resolver(eod)
    dates = sorted(rv.series(BENCH))
    if len(dates) < 60:
        return {"available": False, "reason": "not enough market history stored yet"}
    d0 = dates[0]
    paths: dict[str, list[float]] = {}
    for label, items in portfolios.items():
        total = sum(max(0.0, i.get("value") or 0) for i in items)
        if total <= 0:
            continue
        units: list[tuple[str, float]] = []
        for it in items:
            v = max(0.0, it.get("value") or 0)
            for sym, share in rv.legs(it):
                if sym == "CASH":
                    units.append(("CASH", v * share))
                    continue
                s = rv.series(sym)
                p0 = s.get(d0) or next((s[d] for d in dates if d in s), None)
                if not p0:
                    units.append(("CASH", v * share))
                    continue
                units.append((sym, v * share / p0))
        path, last = [], {}
        for i, d in enumerate(dates):
            tot = 0.0
            for sym, u in units:
                if sym == "CASH":
                    tot += u * (1 + CASH_RATE) ** (i / 252)
                else:
                    px = rv.series(sym).get(d, last.get(sym))
                    if px is None:
                        px = rv.series(sym).get(d0) or 0
                    last[sym] = px
                    tot += u * px
            path.append(tot)
        paths[label] = [100 * x / path[0] for x in path] if path[0] else path
    paths["Nifty 50 (NIFTYBEES)"] = [100 * rv.series(BENCH)[d] / rv.series(BENCH)[d0] for d in dates]

    def metrics(p: list[float]) -> dict:
        r = [b / a - 1 for a, b in zip(p, p[1:]) if a]
        mu = sum(r) / len(r)
        vol = math.sqrt(sum((x - mu) ** 2 for x in r) / (len(r) - 1)) * math.sqrt(252)
        peak, mdd = p[0], 0.0
        for x in p:
            peak = max(peak, x)
            mdd = min(mdd, x / peak - 1)
        return {"total_return": p[-1] / p[0] - 1, "volatility": vol, "max_drawdown": mdd,
                "return_per_risk": (p[-1] / p[0] - 1) / vol if vol else None}

    out = {k: metrics(v) for k, v in paths.items()}
    labels = [k for k in paths if not k.startswith("Nifty 50")]
    rolling = {}
    if len(labels) >= 2:
        a, b = labels[0], labels[1]
        wins = n = 0
        for s in range(0, len(dates) - window, step):
            ra = paths[a][s + window] / paths[a][s]
            rb = paths[b][s + window] / paths[b][s]
            n += 1
            wins += rb > ra
        rolling = {"window_sessions": window, "windows": n, "second_beat_first": wins,
                   "text": f"In {wins} of {n} overlapping 3-month windows, '{b}' did better than '{a}'."}
    return {"available": True, "start": d0, "end": dates[-1], "sessions": len(dates), "dates": dates,
            "series": {k: [round(x, 2) for x in v] for k, v in paths.items()}, "metrics": out, "rolling": rolling,
            "notes": sorted(set(rv.notes)) + [
                f"Cash grows at an assumed {CASH_RATE:.1%} a year; debt uses GILT5YBEES, gold GOLDBEES.",
                "Look-back only: the proposal uses today's information, so a good past result is not proof it is better.",
                f"Window is {len(dates)} sessions (about one year), too short to judge a strategy."]}


# ------------------------------------------------------------------ adapters
def _kind(instrument: str) -> str:
    return {"EQUITY": "stock", "ETF": "etf", "MUTUAL_FUND": "fund"}.get(instrument, "proxy")


def doctor_backtest(report: dict, today: Optional[date] = None) -> dict:
    pos = {p["symbol"]: p for p in report.get("positions", [])}
    rs = report.get("restructuring") or {}
    cur, prop = [], []
    for p in report.get("positions", []):
        cur.append({"kind": _kind(p["instrument"]), "symbol": p["symbol"], "name": p["name"],
                    "asset_class": p.get("asset_class"), "value": p.get("value")})
    for r in rs.get("positions", []):
        p = pos.get(r["symbol"], {})
        prop.append({"kind": _kind(p.get("instrument", "")), "symbol": r["symbol"], "name": r.get("name"),
                     "asset_class": p.get("asset_class"), "value": r.get("proposed_value")})
    for g in rs.get("missing_or_underweight_assets", []):
        prop.append({"kind": "cash" if g["asset_class"] == "cash" else "proxy", "asset_class": g["asset_class"],
                     "name": f"new {g['asset_class']}", "value": g.get("amount_to_add")})
    cash = rs.get("cash") or {}
    added = sum(g.get("amount_to_add") or 0 for g in rs.get("missing_or_underweight_assets", []))
    cur.append({"kind": "cash", "value": cash.get("before", 0)})
    prop.append({"kind": "cash", "value": max(0.0, (cash.get("after") or 0) - added)})
    out = run({"Current portfolio": cur, "Proposed portfolio": prop}, today)
    if any((p.get("research") or {}).get("is_demo") for p in report.get("positions", [])):
        out.setdefault("notes", []).insert(0, "Demo portfolio: the fictional companies use made-up price history, so these "
                                              "numbers only show how the chart works.")
    return out


def build_backtest(new_alloc: dict, stocks: dict, alternatives: list[dict], total: float,
                   today: Optional[date] = None) -> dict:
    plan = [{"kind": "stock", "symbol": p["symbol"], "value": p["amount"]} for p in stocks.get("picks", [])]
    plan.append({"kind": "proxy", "asset_class": "equity", "value": max(0.0, new_alloc.get("equity", 0) - stocks.get("spent", 0))})
    for k in ("debt", "gold"):
        plan.append({"kind": "proxy", "asset_class": k, "value": new_alloc.get(k, 0)})
    plan.append({"kind": "cash", "value": new_alloc.get("cash", 0)})
    ports = {"Your plan": plan}
    for a in alternatives:
        ports[f"{a['name']} mix"] = [{"kind": "cash" if k == "cash" else "proxy", "asset_class": k, "value": v * total}
                                     for k, v in a["allocation"].items()]
    return run(ports, today)
