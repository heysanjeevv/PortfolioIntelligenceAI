"""Text normalisation shared by every extractor: numbers, headers, redaction."""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from typing import Optional

# ---------------------------------------------------------------- numbers

_NUM_RE = re.compile(
    r"""^\(?                       # optional opening paren (negative)
        [+\-−–]?\s*                # sign (incl. unicode minus / en dash)
        (?:₹|rs\.?|inr)?\s*        # currency
        [+\-−–]?\s*
        (\d{1,3}(?:,\d{2,3})+|\d+)?   # integer part with Indian or western grouping
        (?:\.(\d+))?               # decimals
        \s*(cr|crore|l|lakh|lac|k)?   # unit
        \s*%?\)?$""",
    re.I | re.X,
)

UNIT_MULT = {"cr": 1e7, "crore": 1e7, "l": 1e5, "lakh": 1e5, "lac": 1e5, "k": 1e3}


def parse_number(text: Optional[str]) -> Optional[float]:
    """Parse '₹1,23,456.70', '(1,200)', '-3.4%', '1.2 Cr', '−₹530'. None if not a number."""
    if text is None:
        return None
    s = str(text).strip().replace(" ", " ").replace("’", "")
    if s in ("", "-", "--", "—", "n/a", "NA", "N/A"):
        return None
    m = _NUM_RE.match(s)
    if not m or (m.group(1) is None and m.group(2) is None):
        return None
    neg = s.startswith("(") and s.endswith(")") or bool(re.match(r"^\(?\s*(?:₹|rs\.?|inr)?\s*[\-−–]", s, re.I))
    whole = (m.group(1) or "0").replace(",", "")
    val = float(f"{whole}.{m.group(2)}" if m.group(2) else whole)
    if m.group(3):
        val *= UNIT_MULT[m.group(3).lower()]
    return -val if neg else val


NUMERIC_TOKEN = re.compile(r"\(?[+\-−–]?\s?(?:₹|Rs\.?\s?)?[+\-−–]?\d[\d,]*(?:\.\d+)?\s?%?\)?")


# ---------------------------------------------------------------- headers

HEADER_SYNONYMS: dict[str, list[str]] = {
    "name": ["instrument", "stock", "scrip", "security", "company", "name", "symbol / name", "stock name",
             "scheme", "scheme name", "fund", "security name", "particulars", "holding", "share"],
    "symbol": ["symbol", "trading symbol", "ticker", "nse symbol", "scrip code", "tradingsymbol"],
    "isin": ["isin"],
    "exchange": ["exchange", "exch"],
    "quantity": ["qty", "qty.", "quantity", "shares", "units", "no. of shares", "holding qty", "balance",
                 "available qty", "total qty", "free qty", "net qty", "quantity available"],
    "avg_price": ["avg. cost", "avg cost", "average cost", "avg price", "avg. price", "average price", "buy avg",
                  "buy price", "avg buy price", "cost price", "avg", "average buy price", "purchase price",
                  "avg. buy price", "avg nav", "average nav", "purchase nav"],
    "ltp": ["ltp", "cmp", "current price", "market price", "last price", "close", "closing price", "nav",
            "current nav", "price", "mkt price", "last traded price"],
    "invested": ["invested", "invested value", "investment", "buy value", "cost value", "amount invested",
                 "invested amt", "total cost", "purchase value", "invested amount"],
    "current_value": ["cur. val", "cur val", "current value", "market value", "present value", "value",
                      "mkt value", "current amt", "valuation", "holding value", "market val"],
    "pnl": ["p&l", "pnl", "p & l", "profit/loss", "unrealised p&l", "unrealized p&l", "gain/loss", "returns",
            "overall gain", "unrealised gain", "total returns", "net p&l", "p/l"],
    "pnl_pct": ["p&l %", "net chg.", "net chg", "% change", "returns %", "gain %", "p&l%", "chg %", "% p&l",
                "return %", "overall %", "pnl %"],
    "day_change": ["day chg.", "day chg", "day change", "1d", "today's change", "day's p&l"],
    "weight_pct": ["allocation", "weight", "% of portfolio", "portfolio %", "alloc %", "% holding"],
    "buy_date": ["buy date", "purchase date", "trade date", "date of purchase", "acquisition date"],
    "sector": ["sector", "industry"],
}


def _clean_header(h: str) -> str:
    return re.sub(r"\s+", " ", str(h).strip().lower().replace("_", " "))


def map_header(h: str) -> Optional[str]:
    c = _clean_header(h)
    if not c:
        return None
    for field_name, syns in HEADER_SYNONYMS.items():
        if c in syns:
            return field_name
    # containment fallback, longest synonym first
    best: tuple[int, Optional[str]] = (0, None)
    for field_name, syns in HEADER_SYNONYMS.items():
        for s in syns:
            if len(s) >= 3 and s in c and len(s) > best[0]:
                best = (len(s), field_name)
    return best[1]


def map_headers(headers: list[str]) -> dict[int, str]:
    out: dict[int, str] = {}
    used: set[str] = set()
    for i, h in enumerate(headers):
        f = map_header(h)
        if f and f not in used:
            out[i] = f
            used.add(f)
    return out


# ---------------------------------------------------------------- redaction

_REDACTIONS = [
    (re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[PAN]"),
    (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"), "[EMAIL]"),
    (re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)"), "[PHONE]"),
    (re.compile(r"\b(?:IN\d{6}|\d{8})\d{8}\b"), "[DEMAT-ID]"),       # NSDL IN+14 / CDSL 16 digits
    (re.compile(r"(?i)\b(client\s*id|ucc|user\s*id|account\s*(?:no\.?|number|id)|a/c\s*no\.?|dp\s*id|bo\s*id)"
                r"\s*[:#-]?\s*[A-Z0-9]{4,20}\b"), r"\1 [ACCOUNT]"),
]

_ACCOUNT_RE = re.compile(r"(?i)\b(?:client\s*id|ucc|user\s*id|account\s*(?:no\.?|number|id)|a/c\s*no\.?)"
                         r"\s*[:#-]?\s*([A-Z0-9]{4,20})\b")


def redact(text: str) -> str:
    for pat, rep in _REDACTIONS:
        text = pat.sub(rep, text)
    return text


def account_fingerprint(text: str) -> Optional[str]:
    """Short irreversible fingerprint of an account id seen in the text, for grouping only."""
    m = _ACCOUNT_RE.search(text or "")
    if not m:
        return None
    return "acct-" + hashlib.sha256(m.group(1).upper().encode()).hexdigest()[:8]


# ---------------------------------------------------------------- dates

_DATE_PATTERNS = [
    (re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b"), "dmy"),
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), "ymd"),
    (re.compile(r"\b(\d{1,2})[\s-]([A-Za-z]{3,9})[\s,-]+(\d{4})\b"), "dMy"),
    (re.compile(r"\b([A-Za-z]{3,9})\s(\d{1,2}),?\s(\d{4})\b"), "Mdy"),
]


def parse_date(text: str) -> Optional[date]:
    for pat, kind in _DATE_PATTERNS:
        m = pat.search(text or "")
        if not m:
            continue
        try:
            if kind == "dmy":
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            if kind == "ymd":
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if kind == "dMy":
                return datetime.strptime(f"{m.group(1)} {m.group(2)[:3]} {m.group(3)}", "%d %b %Y").date()
            if kind == "Mdy":
                return datetime.strptime(f"{m.group(2)} {m.group(1)[:3]} {m.group(3)}", "%d %b %Y").date()
        except ValueError:
            continue
    return None


_SNAPSHOT_RE = re.compile(r"(?i)(?:as\s+(?:on|of)|statement\s+date|holdings?\s+as\s+on|date)\s*[:\-]?\s*(.{6,25})")


def find_snapshot_date(text: str) -> Optional[date]:
    m = _SNAPSHOT_RE.search(text or "")
    if m:
        d = parse_date(m.group(1))
        if d:
            return d
    return None
