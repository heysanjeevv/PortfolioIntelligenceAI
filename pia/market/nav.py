"""Mutual fund NAV lookup from the AMFI daily file, matched by ISIN or scheme name.

Name matching is conservative: scheme name, plan (direct/regular) and option
(growth/IDCW) must all agree. If more than one scheme still fits, no NAV is
returned, so a wrong fund's price is never used silently.
"""
from __future__ import annotations

import csv
import difflib
import re
from datetime import date
from functools import lru_cache
from typing import Optional

from ..models import PriceQuote
from .sync import MARKET_DIR

_STOP = {"fund", "plan", "option", "scheme", "the", "mutual", "mf", "-", "of"}


def _plan(text: str) -> str:
    t = text.lower()
    return "direct" if "direct" in t else ("regular" if "regular" in t else "")


def _option(text: str) -> str:
    t = text.lower()
    if re.search(r"idcw|dividend|payout|reinvest", t):
        return "idcw"
    return "growth" if "growth" in t else ""


def _norm(text: str) -> str:
    t = re.sub(r"[^a-z0-9 ]", " ", text.lower())
    t = re.sub(r"\b(direct|regular|growth|idcw|dividend|payout|reinvestment|reinvest|option|plan)\b", " ", t)
    return " ".join(w for w in t.split() if w not in _STOP)


@lru_cache(maxsize=1)
def nav_index(path: str = "") -> dict:
    p = MARKET_DIR / "amfi_nav.csv" if not path else __import__("pathlib").Path(path)
    by_isin, rows = {}, []
    if p.exists():
        with p.open() as f:
            for r in csv.DictReader(f):
                full = " ".join(x for x in (r["scheme"], r.get("plan", ""), r.get("option", "")) if x)
                r = {**r, "nav": float(r["nav"]), "_norm": _norm(r["scheme"]), "_plan": _plan(full),
                     "_opt": _option(full)}
                rows.append(r)
                for k in ("isin_growth", "isin_reinvest"):
                    if r.get(k):
                        by_isin[r[k].upper()] = r
    return {"by_isin": by_isin, "rows": rows, "names": sorted({r["_norm"] for r in rows})}


def match_fund(name: str = "", isin: str = "", path: str = "") -> Optional[dict]:
    idx = nav_index(path)
    if isin and isin.upper() in idx["by_isin"]:
        return {**idx["by_isin"][isin.upper()], "match": "isin"}
    if not name:
        return None
    key = _norm(name)
    hits = difflib.get_close_matches(key, idx["names"], n=3, cutoff=0.88)
    if not hits:
        return None
    best = hits[0]
    if len(hits) > 1 and difflib.SequenceMatcher(None, key, hits[1]).ratio() > \
            difflib.SequenceMatcher(None, key, best).ratio() - 0.02:
        return None                    # two schemes fit about equally: refuse to guess
    plan, opt = _plan(name), _option(name)
    cands = [r for r in idx["rows"] if r["_norm"] == best
             and (not plan or r["_plan"] == plan) and (not opt or r["_opt"] == opt)]
    if len(cands) != 1:
        return None
    return {**cands[0], "match": "name"}


class AMFINavProvider:
    """PriceChain provider for funds. `lookup` maps holding symbol -> (name, isin)."""
    name = "amfi-nav"

    def __init__(self, lookup: dict[str, tuple[str, str]], today: Optional[date] = None, path: str = ""):
        self.lookup = {k.upper(): v for k, v in lookup.items()}
        self.today = today or date.today()
        self.path = path

    def quote(self, symbol: str) -> Optional[PriceQuote]:
        name, isin = self.lookup.get(symbol.upper(), ("", ""))
        if not (name or isin):
            return None
        m = match_fund(name, isin or "", self.path)
        if not m:
            return None
        d = date.fromisoformat(m["nav_date"])
        return PriceQuote(symbol, m["nav"], d, f"AMFI NAV ({m['scheme'][:40]})",
                          stale=(self.today - d).days > 5)
