"""NSE index membership (Nifty 50 / 100 / 500) from NSE's official constituent files.

    https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv   (and nifty100, nifty500)

Columns: Company Name, Industry, Symbol, Series, ISIN Code. Refreshed weekly by the market sync.
"""
from __future__ import annotations

import csv
import io
from functools import lru_cache
from pathlib import Path
from typing import Optional

from ..research.data import MARKET_DIR

LISTS = {"nifty50": "ind_nifty50list.csv", "nifty100": "ind_nifty100list.csv", "nifty500": "ind_nifty500list.csv"}
URL = "https://nsearchives.nseindia.com/content/indices/{name}"
FIELDS = ["symbol", "name", "industry", "isin", "nifty50", "nifty100", "nifty500"]


def parse_list(raw: bytes) -> list[dict]:
    text = raw.decode("utf-8-sig", errors="replace")
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
        sym = r.get("symbol", "").upper()
        if sym:
            out.append({"symbol": sym, "name": r.get("company name", ""), "industry": r.get("industry", ""),
                        "isin": r.get("isin code", "").upper()})
    return out


def download(fetch, directory: Optional[Path] = None) -> dict:
    """Fetch all three lists and write index_members.csv. Returns counts; raises nothing if one list fails."""
    merged: dict[str, dict] = {}
    counts, errors = {}, []
    for key, name in LISTS.items():
        try:
            raw = fetch(URL.format(name=name))
        except Exception as e:  # noqa: BLE001 - reported to the caller
            errors.append(f"{key}: {e}")
            continue
        rows = parse_list(raw) if raw else []
        counts[key] = len(rows)
        for r in rows:
            m = merged.setdefault(r["symbol"], {**r, "nifty50": "", "nifty100": "", "nifty500": ""})
            m[key] = "1"
    if merged and counts.get("nifty500"):
        d = Path(directory or MARKET_DIR)
        d.mkdir(parents=True, exist_ok=True)
        with (d / "index_members.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(sorted(merged.values(), key=lambda r: r["symbol"]))
        members.cache_clear()
    return {"counts": counts, "errors": errors}


@lru_cache(maxsize=1)
def members() -> dict[str, dict]:
    p = MARKET_DIR / "index_members.csv"
    if not p.exists():
        return {}
    with p.open() as f:
        return {r["symbol"]: r for r in csv.DictReader(f)}


def universe(index: str = "nifty500") -> list[dict]:
    return [r for r in members().values() if r.get(index) == "1"]


def tier(symbol: str) -> Optional[str]:
    r = members().get(symbol.upper())
    if not r:
        return None
    return "Nifty 50" if r["nifty50"] else "Nifty 100" if r["nifty100"] else "Nifty 500"


def industry(symbol: str) -> Optional[str]:
    r = members().get(symbol.upper())
    return r["industry"] if r and r["industry"] else None
