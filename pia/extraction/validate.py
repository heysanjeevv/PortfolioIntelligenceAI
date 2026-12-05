"""Cross-checks, symbol resolution and duplicate detection for extracted holdings."""
from __future__ import annotations

import csv
import difflib
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

from ..models import ExtractedField, ExtractedHolding, FieldStatus, InstrumentType

REF_DIR = Path(__file__).resolve().parents[2] / "data" / "reference"
TOL = 0.015   # 1.5% tolerance for screen rounding


@lru_cache(maxsize=1)
def symbol_master() -> dict[str, dict]:
    """NSE equity master plus any extra *_symbols.csv (e.g. the fictional demo universe)."""
    out: dict[str, dict] = {}
    from ..research.data import MARKET_DIR as market
    paths = sorted(REF_DIR.glob("*symbols.csv")) + (sorted(market.glob("*symbols.csv")) if market.exists() else [])
    for path in paths:
        with path.open() as f:
            for r in csv.DictReader(f):
                out.setdefault(r["symbol"].upper(), r)
    return out


def _norm_name(s: str) -> str:
    s = s.lower()
    s = re.sub(r"\b(ltd|limited|the|inc|co|company|corp|corporation|india|of)\b\.?", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


@lru_cache(maxsize=1)
def _name_index() -> dict[str, str]:
    return {_norm_name(r["name"]): sym for sym, r in symbol_master().items()}


_OCR_CONFUSIONS = str.maketrans({"0": "O", "1": "I", "5": "S", "8": "B", "|": "I", "$": "S"})


def resolve_symbol(symbol: Optional[str], name: Optional[str]) -> dict:
    """Map extracted text to an NSE symbol. Returns symbol, method and confidence.

    A correction (fuzzy match) is never applied silently: method 'corrected'
    always asks the user to confirm.
    """
    master = symbol_master()
    cand = (symbol or "").strip().upper()
    nm = (name or "").strip()
    if cand in master:
        return {"symbol": cand, "method": "exact", "confidence": 0.99, "name": master[cand]["name"]}
    first = nm.split()[0].upper() if nm else ""
    if nm and nm.upper() in master:
        return {"symbol": nm.upper(), "method": "exact", "confidence": 0.98, "name": master[nm.upper()]["name"]}
    if first in master and len(nm.split()) == 1:
        return {"symbol": first, "method": "exact", "confidence": 0.97, "name": master[first]["name"]}
    key = _norm_name(nm) if nm else ""
    if key and key in _name_index():
        s = _name_index()[key]
        return {"symbol": s, "method": "name", "confidence": 0.93, "name": master[s]["name"]}
    # OCR confusion fix on ticker-like tokens
    for token in filter(None, [cand, first]):
        fixed = token.translate(_OCR_CONFUSIONS)
        if fixed in master and fixed != token:
            return {"symbol": fixed, "method": "corrected", "confidence": 0.6, "name": master[fixed]["name"],
                    "original": token}
    pool = list(master)
    for token in filter(None, [cand, first]):
        m = difflib.get_close_matches(token, pool, n=1, cutoff=0.84)
        if m:
            return {"symbol": m[0], "method": "corrected", "confidence": 0.55, "name": master[m[0]]["name"],
                    "original": token}
    if key:
        m = difflib.get_close_matches(key, list(_name_index()), n=1, cutoff=0.86)
        if m:
            s = _name_index()[m[0]]
            return {"symbol": s, "method": "corrected", "confidence": 0.55, "name": master[s]["name"], "original": nm}
    return {"symbol": cand or None, "method": "unresolved", "confidence": 0.0}


@lru_cache(maxsize=1)
def fund_master() -> dict[str, str]:
    """Normalised scheme name -> key for every fund disclosure on file (data/funds/*.json)."""
    import json
    out: dict[str, str] = {}
    d = REF_DIR.parent / "funds"
    for fp in sorted(d.glob("*.json")) if d.exists() else []:
        try:
            doc = json.loads(fp.read_text())
        except ValueError:
            continue
        out[_norm_fund(doc.get("name", fp.stem))] = fp.stem.upper()
        out[_norm_fund(fp.stem)] = fp.stem.upper()
    return out


def _norm_fund(s: str) -> str:
    s = s.lower()
    s = re.sub(r"\(.*?\)|\(.*$", " ", s)            # drop "(fictional)", "(G)" and cut-off brackets
    s = re.sub(r"\b(direct|regular|plan|growth|option|idcw|dividend|reinvestment|payout|fund|scheme|the)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def resolve_fund(name: str, symbol: str = "") -> Optional[str]:
    fm = fund_master()
    for cand in (symbol, name):
        if cand and _norm_fund(cand) in fm:
            return fm[_norm_fund(cand)]
    key = _norm_fund(name or "")
    m = difflib.get_close_matches(key, list(fm), n=1, cutoff=0.85) if key else []
    return fm[m[0]] if m else None


def classify_instrument(name: str, symbol: str = "", isin: str = "") -> InstrumentType:
    t = f"{name} {symbol}".lower()
    if isin and isin.upper().startswith("INF"):
        return InstrumentType.ETF if ("etf" in t or "bees" in t) else InstrumentType.MUTUAL_FUND
    if "etf" in t or "bees" in t or re.search(r"\b(gold|silver|liquid|nifty|sensex)\s?(bees|etf|iete)", t):
        return InstrumentType.ETF
    if any(k in t for k in ("fund", "direct plan", "regular plan", "growth", "idcw", "dividend option", "scheme")):
        return InstrumentType.MUTUAL_FUND
    if any(k in t for k in ("sgb", "sovereign gold")):
        return InstrumentType.GOLD
    if any(k in t for k in ("ncd", "bond", "debenture", "g-sec", "t-bill")):
        return InstrumentType.DEBT
    return InstrumentType.EQUITY


def _close(a: float, b: float, tol: float = TOL) -> bool:
    if a is None or b is None:
        return False
    if b == 0:
        return abs(a) < 1
    return abs(a - b) / abs(b) <= tol


def cross_check(h: ExtractedHolding) -> None:
    """Use arithmetic relationships to confirm, flag or derive values."""
    q, a, p = h.get("quantity"), h.get("avg_price"), h.get("ltp")
    inv, cur, pnl, pct = h.get("invested"), h.get("current_value"), h.get("pnl"), h.get("pnl_pct")

    def bump(name: str, by: float) -> None:
        f = h.fields.get(name)
        if f and f.value is not None:
            f.confidence = round(min(0.99, f.confidence + by), 3)

    def mark(name: str, msg: str) -> None:
        f = h.fields.get(name)
        if f:
            f.status = FieldStatus.CONFLICT
        h.flags.append(msg)

    if q is not None and q < 0:
        mark("quantity", "negative quantity (short position?) - not supported for holdings")
    if q is not None and a is not None and inv is not None:
        if _close(q * a, inv):
            for n in ("quantity", "avg_price", "invested"):
                bump(n, 0.15)
        else:
            mark("quantity", f"quantity x avg price ({q * a:,.2f}) does not match invested ({inv:,.2f})")
            mark("avg_price", "average price inconsistent with invested value")
    if q is not None and p is not None and cur is not None:
        if _close(q * p, cur):
            for n in ("quantity", "ltp", "current_value"):
                bump(n, 0.15)
        else:
            mark("quantity", f"quantity x price ({q * p:,.2f}) does not match current value ({cur:,.2f})")
    inv_eff = inv if inv is not None else (q * a if q is not None and a is not None else None)
    cur_eff = cur if cur is not None else (q * p if q is not None and p is not None else None)
    if inv_eff is not None and cur_eff is not None and pnl is not None:
        if not _close(cur_eff - inv_eff, pnl, 0.03) and abs((cur_eff - inv_eff) - pnl) > 2:
            # P&L sign is the most common OCR loss (red text read without '-')
            if _close(cur_eff - inv_eff, -pnl, 0.03):
                f = h.fields["pnl"]
                f.value = -pnl
                f.status = FieldStatus.DERIVED
                f.confidence = 0.8
                h.flags.append("P&L sign corrected from values (loss shown in red without a minus sign?)")
            else:
                mark("pnl", "P&L does not equal current value minus invested")

    # Derive missing fields only when two independent values agree; never invent.
    if q is None and a is not None and inv is not None and a > 0:
        dq = inv / a
        if abs(dq - round(dq)) < 0.02 * max(1, dq) and round(dq) > 0:
            _derive(h, "quantity", float(round(dq)), "invested / avg price", 0.7)
    if q is None and p is not None and cur is not None and p > 0 and "quantity" not in _derived(h):
        dq = cur / p
        if abs(dq - round(dq)) < 0.02 * max(1, dq) and round(dq) > 0:
            _derive(h, "quantity", float(round(dq)), "current value / price", 0.65)
    q = h.get("quantity")
    if a is None and q and inv is not None:
        _derive(h, "avg_price", round(inv / q, 2), "invested / quantity", 0.7)
    if p is None and q and cur is not None:
        _derive(h, "ltp", round(cur / q, 2), "current value / quantity", 0.75)
    if inv is None and q and h.get("avg_price") is not None:
        _derive(h, "invested", round(q * h.get("avg_price"), 2), "quantity x avg price", 0.9)
    if cur is None and q and h.get("ltp") is not None:
        _derive(h, "current_value", round(q * h.get("ltp"), 2), "quantity x price", 0.9)
    if q is not None and float(q) != int(q):
        inst = h.get("instrument_type")
        if inst not in (InstrumentType.MUTUAL_FUND.value, InstrumentType.MUTUAL_FUND):
            h.flags.append("fractional quantity on a non-fund holding - check the reading")
            h.fields["quantity"].status = FieldStatus.LOW_CONFIDENCE


def _derived(h: ExtractedHolding) -> set:
    return {k for k, f in h.fields.items() if f.status == FieldStatus.DERIVED}


def _derive(h: ExtractedHolding, name: str, value: float, how: str, conf: float) -> None:
    old = h.fields.get(name)
    h.fields[name] = ExtractedField(value=value, confidence=conf, source=(old.source if old else ""),
                                    location=f"derived: {how}", status=FieldStatus.DERIVED,
                                    raw=old.raw if old else "")
    if name in ("quantity", "avg_price"):
        h.flags.append(f"{name} was not readable; derived as {how} = {value:,.2f}. Please confirm.")


def enrich(h: ExtractedHolding) -> None:
    """Resolve the symbol, classify the instrument, run cross-checks."""
    name = h.get("name") or ""
    sym = h.get("symbol") or ""
    inst = classify_instrument(name, sym, h.get("isin") or "")
    h.fields["instrument_type"] = ExtractedField(inst.value, 0.85, location="classified from name",
                                                 status=FieldStatus.DERIVED)
    if inst == InstrumentType.EQUITY:
        res = resolve_symbol(sym, name)
        if res["symbol"]:
            conf = min(res["confidence"], (h.fields.get("name") or ExtractedField(confidence=0.9)).confidence + 0.1) \
                if res["method"] != "corrected" else res["confidence"]
            status = FieldStatus.OK if res["method"] in ("exact", "name") else FieldStatus.LOW_CONFIDENCE
            h.fields["symbol"] = ExtractedField(res["symbol"], round(conf, 3),
                                                source=(h.fields.get("name") or ExtractedField()).source,
                                                location=f"symbol {res['method']}", status=status,
                                                raw=res.get("original", sym))
            if res["method"] == "corrected":
                h.flags.append(f"ticker '{res['original']}' not found; closest match {res['symbol']} "
                               f"({res['name']}). Please confirm.")
            elif res["method"] != "exact" or not name:
                pass
            if res.get("name") and not h.get("name"):
                h.fields["name"] = ExtractedField(res["name"], 0.9, location="from symbol master",
                                                  status=FieldStatus.DERIVED)
        else:
            h.flags.append("could not match this name to an NSE symbol")
            h.fields.setdefault("symbol", ExtractedField(None, 0.0, status=FieldStatus.MISSING))
    else:
        key = resolve_fund(name, sym) if inst in (InstrumentType.MUTUAL_FUND, InstrumentType.ETF) else None
        if key:
            h.fields["symbol"] = ExtractedField(key, 0.9, location="matched to fund disclosure on file",
                                                status=FieldStatus.OK, raw=sym or name)
        elif not sym:
            h.fields["symbol"] = ExtractedField(re.sub(r"[^A-Z0-9]+", "", name.upper())[:20] or None, 0.6,
                                                location="from name (no fund disclosure on file)",
                                                status=FieldStatus.DERIVED)
    cross_check(h)


# ---------------------------------------------------------------- duplicates

_COMPARE = ("quantity", "avg_price", "ltp", "current_value", "invested")


def detect_duplicates(holdings: list[ExtractedHolding]) -> list[dict]:
    """Mark duplicates across uploads without merging accounts or snapshots blindly.

    - Same symbol, same (or unknown) account, all overlapping numbers equal:
      the second copy is a duplicate (overlapping screenshots).
    - Same symbol, different account fingerprints: two accounts; both kept.
    - Same symbol, numbers disagree, accounts not provably different:
      conflict; both kept and the user must decide.
    """
    events: list[dict] = []
    by_sym: dict[str, list[ExtractedHolding]] = {}
    for h in holdings:
        key = (h.get("symbol") or h.get("name") or "").upper()
        if key:
            by_sym.setdefault(key, []).append(h)
    for sym, group in by_sym.items():
        if len(group) < 2:
            continue
        kept: list[ExtractedHolding] = [group[0]]
        for other in group[1:]:
            placed = False
            for k in kept:
                if k.account_hint and other.account_hint and k.account_hint != other.account_hint:
                    continue          # provably different accounts: never merged
                diffs = [n for n in _COMPARE if k.get(n) is not None and other.get(n) is not None
                         and not _close(k.get(n), other.get(n), 0.002)]
                overlap = [n for n in _COMPARE if k.get(n) is not None and other.get(n) is not None]
                if not diffs and overlap:
                    other.duplicate_of = k.id
                    other.flags.append(f"duplicate of the same holding in {', '.join(k.source_files)} - not counted twice")
                    events.append({"type": "duplicate", "symbol": sym, "kept": k.id, "dropped": other.id})
                    for n, f in other.fields.items():   # fill gaps from cropped copies
                        if (n not in k.fields or k.fields[n].value is None) and f.value is not None:
                            k.fields[n] = f
                    if not k.account_hint and other.account_hint:
                        k.account_hint = other.account_hint
                else:
                    for n in diffs:
                        for h in (k, other):
                            h.fields[n].status = FieldStatus.CONFLICT
                    msg = ("same stock appears with different quantity - two accounts, or a changed position? "
                           "Keep both, keep one, or correct.") if "quantity" in diffs else \
                          ("same stock appears with different prices - screenshots probably taken at different "
                           "times. Confirm which is current.")
                    for h in (k, other):
                        h.flags.append(msg)
                    events.append({"type": "conflict", "symbol": sym, "ids": [k.id, other.id], "fields": diffs})
                    kept.append(other)
                placed = True
                break
            if not placed:
                events.append({"type": "separate_accounts", "symbol": sym, "ids": [kept[0].id, other.id]})
                other.flags.append("same stock in a different account - kept separately")
                kept.append(other)
    return events
