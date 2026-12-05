"""Import mutual fund monthly portfolio disclosures (the Excel/CSV every AMC publishes).

Layouts differ between AMCs, so the parser looks for a header row that has an ISIN column and a
"% to net assets" column, then reads rows until the table ends. Each sheet is one scheme. Equity rows are
mapped to NSE symbols by ISIN (exact match only). Everything else (bonds, T-bills, cash, REITs, foreign
stocks) is kept as an "other" share so look-through never over-states stock exposure.

Uploaded files are untrusted: only cell values are read (no formulas evaluated, no macros), and text from them
is stored as data.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from ..research.data import DATA_DIR

ISIN_RX = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")


def isin_kind(isin: str) -> str:
    """Indian ISINs carry the security type in characters 8-9: 01 = equity share. IN0... = government paper."""
    if not isin.startswith("IN"):
        return "foreign_equity"          # overseas shares in Indian funds (bonds abroad are rare in retail schemes)
    if isin.startswith("IN0") or isin.startswith("IN1") or isin.startswith("IN2") or isin.startswith("IN3"):
        return "debt"                    # central / state government securities, T-bills
    if isin[2] == "F":
        return "fund"                    # units of other mutual funds / ETFs
    return "equity" if isin[7:9] == "01" else "debt"
PCT_RX = re.compile(r"%|net\s*asset|to\s*nav|of\s*nav|percent", re.I)
NAME_RX = re.compile(r"name\s*of\s*(the\s*)?(instrument|security|issuer)|instrument|security|company|issuer", re.I)
IND_RX = re.compile(r"industry|sector|rating", re.I)
DATE_RX = re.compile(r"(\d{1,2})[\s./-]*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\s.,/-]*(\d{4})"
                     r"|(\d{1,2})[./-](\d{1,2})[./-](\d{4})", re.I)
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def _num(v) -> Optional[float]:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v).replace(",", "").replace("%", "").strip()
    try:
        return float(t)
    except ValueError:
        return None


def _date(text: str) -> Optional[str]:
    m = DATE_RX.search(text or "")
    if not m:
        return None
    try:
        if m.group(1):
            return date(int(m.group(3)), MONTHS[m.group(2).lower()[:3]], int(m.group(1))).isoformat()
        return date(int(m.group(6)), int(m.group(5)), int(m.group(4))).isoformat()
    except ValueError:
        return None


def _sheets(filename: str, data: bytes) -> list[tuple[str, list[list]]]:
    low = filename.lower()
    if low.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        out = []
        for ws in wb.worksheets[:80]:
            rows = [list(r) for r in ws.iter_rows(values_only=True, max_row=3000)]
            out.append((ws.title, rows))
        return out
    if low.endswith((".csv", ".txt")):
        text = data.decode("utf-8-sig", errors="replace")
        return [(Path(filename).stem, [r for r in csv.reader(io.StringIO(text))])]
    raise ValueError("upload an AMC portfolio disclosure as .xlsx or .csv")


def parse_sheet(title: str, rows: list[list]) -> Optional[dict]:
    hdr_i, cols = None, {}
    for i, r in enumerate(rows[:60]):
        cells = [str(c or "").strip() for c in r]
        isin = next((j for j, c in enumerate(cells) if re.fullmatch(r"isin(\s*(code|no\.?))?", c, re.I)), None)
        pct = next((j for j, c in enumerate(cells) if PCT_RX.search(c) and not re.search(r"yield|ytm|coupon", c, re.I)), None)
        if isin is not None and pct is not None:
            hdr_i = i
            cols = {"isin": isin, "pct": pct,
                    "name": next((j for j, c in enumerate(cells) if NAME_RX.search(c)), None),
                    "industry": next((j for j, c in enumerate(cells) if IND_RX.search(c)), None)}
            break
    if hdr_i is None:
        return None
    top = " ".join(str(c) for r in rows[:hdr_i] for c in r if c)
    scheme = next((str(c).strip() for r in rows[:hdr_i] for c in r
                   if c and re.search(r"fund|scheme|etf", str(c), re.I) and len(str(c)) < 160), title)
    scheme = re.sub(r"^(scheme\s*name|name\s*of\s*(the\s*)?scheme)\s*[:\-]\s*", "", scheme, flags=re.I).strip()
    items = []
    for r in rows[hdr_i + 1:]:
        if not r or cols["isin"] >= len(r):
            continue
        isin = str(r[cols["isin"]] or "").strip().upper()
        w = _num(r[cols["pct"]]) if cols["pct"] < len(r) else None
        if not ISIN_RX.match(isin) or w is None:
            continue
        name = str(r[cols["name"]] or "").strip() if cols["name"] is not None and cols["name"] < len(r) else ""
        ind = str(r[cols["industry"]] or "").strip() if cols["industry"] is not None and cols["industry"] < len(r) else ""
        items.append({"isin": isin, "name": name[:120], "industry": ind[:60], "w": w})
    if not items:
        return None
    total = sum(x["w"] for x in items)
    scale = 100.0 if total > 1.5 else 1.0         # percentages vs fractions
    for x in items:
        x["w"] = x["w"] / scale
    return {"scheme": scheme[:150], "as_of": _date(top), "items": items, "sheet": title}


def to_disclosure(parsed: dict, key: str, source: str) -> dict:
    from ..extraction.validate import symbol_master
    by_isin = {r.get("isin", "").upper(): sym for sym, r in symbol_master().items() if r.get("isin")}
    holdings, unmatched_eq = {}, []
    mix = {"listed_equity": 0.0, "unlisted_or_unmatched_equity": 0.0, "foreign_equity": 0.0, "debt": 0.0, "fund_units": 0.0}
    for x in parsed["items"]:
        kind, w = isin_kind(x["isin"]), max(0.0, x["w"])
        sym = by_isin.get(x["isin"]) if kind == "equity" else None
        if sym:
            h = holdings.setdefault(sym, {"symbol": sym, "weight": 0.0, "sector": x["industry"] or None})
            h["weight"] += w
            mix["listed_equity"] += w
        elif kind == "equity":
            mix["unlisted_or_unmatched_equity"] += w
            if w > 0.005:
                unmatched_eq.append(x["name"] or x["isin"])
        else:
            mix[{"foreign_equity": "foreign_equity", "debt": "debt", "fund": "fund_units"}[kind]] += w
    total = sum(mix.values()) or 1
    eq_share = (mix["listed_equity"] + mix["unlisted_or_unmatched_equity"] + mix["foreign_equity"]) / total
    asset_class = "equity" if eq_share >= 0.65 else "debt" if eq_share < 0.35 else "hybrid"
    return {"key": key.upper(), "name": parsed["scheme"], "asset_class": "equity" if asset_class == "hybrid" else asset_class,
            "fund_type": asset_class, "equity_share": round(eq_share, 4),
            "mix": {k: round(v, 4) for k, v in mix.items()}, "as_of": parsed["as_of"],
            "source": source, "is_demo": False, "aliases": [parsed["scheme"]],
            "holdings": sorted(({**h, "weight": round(h["weight"], 5)} for h in holdings.values()), key=lambda h: -h["weight"]),
            "unmatched": unmatched_eq[:30], "imported": datetime.now().isoformat(timespec="seconds")}


def _key_for(scheme: str) -> str:
    from .nav import match_fund
    m = match_fund(scheme + " direct growth") or match_fund(scheme)
    if m:
        return f"AMFI{m['scheme_code']}"
    return re.sub(r"[^A-Z0-9]", "", scheme.upper())[:24] or "FUND"


def import_file(filename: str, data: bytes, key: Optional[str] = None, save: bool = True,
                directory: Optional[Path] = None) -> list[dict]:
    out = []
    for title, rows in _sheets(filename, data):
        parsed = parse_sheet(title, rows)
        if not parsed:
            continue
        k = (key if key and len(out) == 0 else None) or _key_for(parsed["scheme"])
        d = to_disclosure(parsed, k, f"AMC portfolio disclosure: {Path(filename).name} · sheet {title}")
        if save:
            dd = Path(directory or DATA_DIR / "funds")
            dd.mkdir(parents=True, exist_ok=True)
            (dd / f"{d['key']}.json").write_text(json.dumps(d, indent=1))
        out.append({k2: d[k2] for k2 in ("key", "name", "as_of", "asset_class", "fund_type", "equity_share", "mix", "unmatched")} |
                   {"stocks": len(d["holdings"]), "top": d["holdings"][:5]})
    if not out:
        raise ValueError("no portfolio table found: expected columns for ISIN and % to net assets")
    return out
