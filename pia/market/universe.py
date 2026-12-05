"""Real investable instruments for plan sections: AMFI schemes and NSE ETFs / SGBs.

Deterministic facts only: name, latest NAV or close, and for exchange-traded
products the average daily traded value (liquidity). Mutual funds are not
ranked here (no cost/performance feed is configured); the AI fund-shortlist
agent can rank them with cited sources.
"""
from __future__ import annotations

import csv
import re
from datetime import date, timedelta
from functools import lru_cache
from typing import Optional

from ..research.data import MARKET_DIR, LocalEODProvider

ETF_KINDS = [  # (kind, regex on "SYMBOL NAME"), first match wins
    ("liquid", r"LIQUID|CASHIETF|OVERNIGHT|MONEY ?MARKET|MMF"),
    ("gold", r"GOLD"),
    ("silver", r"SILVER|SILV"),
    ("gilt_bond", r"GSEC|GILT|\bSDL|BOND|BBETF|EBBETF|BHARAT|10GS|5GSEC|CPSEBOND"),
    ("nifty_next50", r"NEXT ?50|JUNIOR|NN50|NV20"),
    ("midcap", r"MID"),
    ("bank", r"BANK|PSB|PVBK|FIN"),
    ("nifty50", r"NIFTY ?50|NIFTYBEES|NIFTYIETF|NIFTYBETF|BSLNIFTY|NIF ETF|SENSEX|NIFTY ETF|NIF100|NIFTY 100|BSE500|NIFTY500|ICICI500"),
]


def _etf_kind(symbol: str, name: str) -> str:
    t = f"{symbol} {name}".upper()
    for kind, rx in ETF_KINDS:
        if re.search(rx, t):
            return kind
    return "other"


@lru_cache(maxsize=1)
def exchange_traded() -> list[dict]:
    p = MARKET_DIR / "nse_bhav_symbols.csv"
    if not p.exists():
        return []
    eod = LocalEODProvider()
    out = []
    with p.open() as f:
        for r in csv.DictReader(f):
            sym, name = r["symbol"], r["name"]
            is_etf = "ETF" in name.upper() or sym.endswith(("BEES", "IETF", "ETF", "ADD"))
            is_sgb = r.get("series") == "GB"
            if not (is_etf or is_sgb):
                continue
            h = eod.history(sym)[-20:]
            if not h:
                continue
            turnover = sum(t for _, _, t in h) / len(h)
            out.append({"id": f"NSE:{sym}", "symbol": sym, "name": name, "type": "SGB" if is_sgb else "ETF",
                        "kind": "gold" if is_sgb else _etf_kind(sym, name), "price": h[-1][1],
                        "price_date": h[-1][0].isoformat(), "avg_daily_value_cr": round(turnover / 1e7, 2)})
    return sorted(out, key=lambda x: -x["avg_daily_value_cr"])


@lru_cache(maxsize=1)
def _amfi_rows() -> list[dict]:
    p = MARKET_DIR / "amfi_nav.csv"
    if not p.exists():
        return []
    with p.open() as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return []
    latest = max(r["nav_date"] for r in rows)
    cutoff = (date.fromisoformat(latest) - timedelta(days=7)).isoformat()
    out = []
    for r in rows:
        full = f"{r['scheme']} {r['plan']} {r['option']}".lower()
        if r["nav_date"] < cutoff or "direct" not in full or "growth" not in full or "idcw" in full:
            continue
        out.append(r)
    return out


def mutual_funds(category: str, name_pattern: Optional[str] = None, exclude: Optional[str] = None,
                 limit: int = 40) -> list[dict]:
    """Open-ended, Direct, Growth schemes with a NAV in the last week, filtered by AMFI category text."""
    out = []
    for r in _amfi_rows():
        if category.lower() not in r["category"].lower():
            continue
        if name_pattern and not re.search(name_pattern, r["scheme"], re.I):
            continue
        if exclude and re.search(exclude, r["scheme"], re.I):
            continue
        out.append({"id": f"AMFI:{r['scheme_code']}", "name": r["scheme"], "type": "Mutual fund", "amc": r["amc"],
                    "category": r["category"], "nav": float(r["nav"]), "nav_date": r["nav_date"]})
    return sorted(out, key=lambda x: x["name"])[:limit]


def etfs(kinds: tuple[str, ...], min_value_cr: float = 0.5, limit: int = 8, types: tuple[str, ...] = ("ETF",)) -> list[dict]:
    return [e for e in exchange_traded() if e["kind"] in kinds and e["type"] in types
            and e["avg_daily_value_cr"] >= min_value_cr][:limit]


def clear_cache() -> None:
    exchange_traded.cache_clear()
    _amfi_rows.cache_clear()
