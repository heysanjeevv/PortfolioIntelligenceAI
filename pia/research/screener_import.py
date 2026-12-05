"""Import a company's financials from a Screener.in "Export to Excel" file (the "Data Sheet" tab).

Screener's export holds up to 10 years of consolidated or standalone figures taken from exchange filings: profit
and loss, balance sheet and cash flow. That fills the balance-sheet detail the forensic checks need (receivables,
inventory, cash, net block, depreciation, other income, reserves). The file is the user's own download; it is
parsed by row labels, never executed, and every value is checked by the same validator as AI research.

Derived fields (labelled as such in the provenance notes):
- ebit  = profit before tax + interest (Screener's PBT includes other income)
- cogs  = raw material cost + power and fuel + other manufacturing expenses - change in inventory
- capex = change in net block + change in capital work in progress + depreciation (from the 2nd year)
- current assets / liabilities = Screener's "Other Assets" / "Other Liabilities" (close, not exact)
"""
from __future__ import annotations

import io
import json
from datetime import date, datetime
from pathlib import Path
from typing import Optional

from .data import DATA_DIR

_SECTIONS = {"profit & loss": "pl", "quarters": "q", "balance sheet": "bs", "cash flow": "cf", "price": "price",
             "derived": "derived", "meta": "meta"}


def _num(v) -> Optional[float]:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return None


def _fy(d) -> Optional[str]:
    if isinstance(d, datetime):
        d = d.date()
    if isinstance(d, str):
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%b-%y", "%b %Y", "%Y-%m-%d %H:%M:%S"):
            try:
                d = datetime.strptime(d.strip(), fmt).date()
                break
            except ValueError:
                continue
        else:
            return None
    if not isinstance(d, date):
        return None
    return f"FY{d.year if d.month <= 6 else d.year + 1}"


def parse_rows(rows: list[list]) -> dict:
    """rows: the Data Sheet as a list of rows. Returns {name, market_cap_cr, price, years:{fy:{field:value}}}."""
    sec, dates, data, meta, totals = None, {}, {"pl": {}, "bs": {}, "cf": {}, "derived": {}}, {}, 0
    for row in rows:
        if not row:
            continue
        label = str(row[0]).strip() if row[0] is not None else ""
        low = label.lower().rstrip(":").strip()
        if low in _SECTIONS:
            sec = _SECTIONS[low]
            totals = 0
            if sec == "meta":
                continue
            continue
        if sec == "meta":
            if label:
                meta[low] = row[1] if len(row) > 1 else None
            continue
        if sec not in data:
            continue
        if low == "report date":
            dates[sec] = [_fy(v) for v in row[1:]]
            continue
        if not label or sec not in dates:
            continue
        if low == "total":
            totals += 1
            low = "total liabilities" if totals == 1 else "total assets"
        vals = [_num(v) for v in row[1:1 + len(dates[sec])]]
        data[sec][low] = {fy: v for fy, v in zip(dates[sec], vals) if fy}
    if not dates.get("pl"):
        raise ValueError("not a Screener export: no 'Report Date' row under PROFIT & LOSS in the Data Sheet")
    years: dict[str, dict] = {}

    def put(fy, k, v):
        if v is not None:
            years.setdefault(fy, {"fy": fy})[k] = round(v, 2)

    pl, bs, cf, dv = data["pl"], data["bs"], data["cf"], data["derived"]
    g = lambda d, k, fy: (d.get(k) or {}).get(fy)  # noqa: E731
    fys = sorted({fy for fy in dates["pl"] if fy})
    for fy in fys:
        rev, pbt, intr = g(pl, "sales", fy), g(pl, "profit before tax", fy), g(pl, "interest", fy)
        put(fy, "revenue", rev)
        put(fy, "pat", g(pl, "net profit", fy))
        put(fy, "interest", intr)
        put(fy, "depreciation", g(pl, "depreciation", fy))
        put(fy, "other_income", g(pl, "other income", fy))
        if pbt is not None:
            put(fy, "ebit", pbt + (intr or 0))
        parts = [g(pl, k, fy) for k in ("raw material cost", "power and fuel", "other mfr. exp")]
        if parts[0] is not None:
            put(fy, "cogs", sum(x or 0 for x in parts) - (g(pl, "change in inventory", fy) or 0))
        sc, rs = g(bs, "equity share capital", fy), g(bs, "reserves", fy)
        put(fy, "share_capital", sc)
        put(fy, "reserves", rs)
        if sc is not None and rs is not None:
            put(fy, "equity", sc + rs)
        put(fy, "debt", g(bs, "borrowings", fy))
        put(fy, "current_liabilities", g(bs, "other liabilities", fy))
        put(fy, "total_assets", g(bs, "total assets", fy) or g(bs, "total liabilities", fy))
        put(fy, "net_fixed_assets", g(bs, "net block", fy))
        put(fy, "current_assets", g(bs, "other assets", fy))
        put(fy, "receivables", g(bs, "receivables", fy))
        put(fy, "inventory", g(bs, "inventory", fy))
        put(fy, "cash", g(bs, "cash & bank", fy))
        sh = g(dv, "adjusted equity shares in cr", fy)
        if sh is None and g(bs, "no. of equity shares", fy):
            sh = g(bs, "no. of equity shares", fy) / 1e7
        put(fy, "shares", sh)
        put(fy, "cfo", g(cf, "cash from operating activity", fy))
    for a, b in zip(fys, fys[1:]):
        nb0, nb1 = g(bs, "net block", a), g(bs, "net block", b)
        cw0, cw1 = g(bs, "capital work in progress", a) or 0, g(bs, "capital work in progress", b) or 0
        dep = g(pl, "depreciation", b)
        if None not in (nb0, nb1, dep):
            put(b, "capex", max(0.0, nb1 - nb0 + cw1 - cw0 + dep))
    mc = _num(meta.get("market capitalization"))
    return {"name": str(meta.get("company name") or "").strip(), "market_cap_cr": mc,
            "price": _num(meta.get("current price")),
            "annual": [years[fy] for fy in fys if fy in years and years[fy].get("revenue") is not None]}


def read_file(data: bytes) -> list[list]:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    name = next((n for n in wb.sheetnames if n.strip().lower() == "data sheet"), None)
    if not name:
        raise ValueError("this file has no 'Data Sheet' tab: use Screener.in's 'Export to Excel' file")
    return [list(r) for r in wb[name].iter_rows(values_only=True)]


def import_screener(symbol: str, data: bytes, store_dir: Optional[Path] = None, today: Optional[date] = None,
                    template: Optional[str] = None) -> dict:
    """Parse, validate and save. Governance, thesis, valuation references and sector KPIs from an earlier AI research
    file are kept (Screener's export does not contain them)."""
    from ..ai.research import _short_sector, validate_fundamentals
    today = today or date.today()
    sym = symbol.upper()
    parsed = parse_rows(read_file(data))
    out_dir = Path(store_dir or DATA_DIR / "fundamentals")
    prev = json.loads((out_dir / f"{sym}.json").read_text()) if (out_dir / f"{sym}.json").exists() else {}
    if prev.get("is_demo"):
        raise ValueError("demo companies cannot be overwritten")
    doc = {"found": True, "name": parsed["name"] or prev.get("name") or sym, "annual": parsed["annual"][-10:],
           "template": template or prev.get("template", "industrial"), "market_cap_cr": parsed["market_cap_cr"],
           "sources": [{"name": f"Screener.in export uploaded {today.isoformat()}", "url": f"https://www.screener.in/company/{sym}/"}]}
    ok, issues = validate_fundamentals(doc, parsed["price"])
    if not ok:
        raise ValueError("; ".join(issues))
    from .data import sector_for
    rec = {"symbol": sym, "name": doc["name"], "sector": prev.get("sector") or _short_sector(sector_for(sym, None)),
           "template": doc["template"], "market_cap_cr": doc["market_cap_cr"], "as_of": today.isoformat(),
           "annual": doc["annual"], "governance": prev.get("governance", {}), "valuation": prev.get("valuation", {}),
           "thesis": prev.get("thesis", {}), "sector_kpis": prev.get("sector_kpis", {}),
           "sources": doc["sources"] + [s for s in prev.get("sources", []) if isinstance(s, dict)][:6], "is_demo": False,
           "provenance": {"method": "Screener.in Excel export (file you uploaded)", "retrieved": today.isoformat(),
                          "user_verified": False, "issues": issues,
                          "notes": "EBIT = PBT + interest; COGS, capex and current assets/liabilities are derived from "
                                   "Screener's lines (see the importer). Governance, thesis and sector KPIs come from the "
                                   "earlier AI research where present."}}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{sym}.json").write_text(json.dumps(rec, indent=1))
    return {"symbol": sym, "saved": True, "years": len(rec["annual"]), "issues": issues, "name": rec["name"]}
