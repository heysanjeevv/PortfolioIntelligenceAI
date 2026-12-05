"""Turn files and recognised text into ExtractedHolding records.

Layout-agnostic: no parser is tied to one broker. Tables are recognised from
header synonyms; card layouts (mobile apps) from labelled values. Each field
records the exact raw text, the source, the location and a confidence.
"""
from __future__ import annotations

import io
import re
from typing import Iterable, Optional

from ..models import ExtractedField, ExtractedHolding, FieldStatus
from .normalize import NUMERIC_TOKEN, map_header, map_headers, parse_date, parse_number
from .ocr import OCRLine, OCRResult, OCRToken

NUMERIC_FIELDS = ("quantity", "avg_price", "ltp", "invested", "current_value", "pnl", "pnl_pct",
                  "weight_pct", "day_change")
TEXT_FIELDS = ("name", "symbol", "isin", "exchange", "sector")

_SKIP_NAMES = re.compile(r"(?i)^(total|grand total|overall|portfolio|summary|net|cash|funds|margin|"
                         r"holdings?\s*\(\d+\)|invested|current|day'?s?|p&l)\b")


def _set(h: ExtractedHolding, name: str, raw: str, value, conf: float, source: str, loc: str) -> None:
    f = ExtractedField(value=value, confidence=round(conf, 3), source=source, location=loc, raw=str(raw),
                       status=FieldStatus.OK if value is not None else FieldStatus.MISSING)
    if value is None and raw not in ("", None):
        f.status = FieldStatus.LOW_CONFIDENCE  # something was there but would not parse
        f.confidence = min(f.confidence, 0.3)
    h.fields[name] = f


# ---------------------------------------------------------------- spreadsheets / CSV

def _find_header_row(rows: list[list[str]]) -> int:
    best, best_i = 0, -1
    for i, r in enumerate(rows[:40]):
        n = len(map_headers([str(c) for c in r]))
        if n > best:
            best, best_i = n, i
    return best_i if best >= 2 else -1


def parse_table_rows(rows: list[list], source: str, location_prefix: str = "row") -> tuple[list[ExtractedHolding], list[str]]:
    warnings: list[str] = []
    rows = [[("" if c is None else str(c)).strip() for c in r] for r in rows]
    hi = _find_header_row(rows)
    if hi < 0:
        return [], ["No recognisable holdings header (need at least two of: name/symbol, quantity, average price, price, value)."]
    colmap = map_headers(rows[hi])
    if "quantity" not in colmap.values():
        warnings.append("No quantity column found; quantities must be entered manually.")
    out = []
    for ri, r in enumerate(rows[hi + 1:], start=hi + 2):
        if not any(r):
            continue
        h = ExtractedHolding(source_files=[source])
        for ci, fname in colmap.items():
            raw = r[ci] if ci < len(r) else ""
            loc = f"{location_prefix} {ri}, column '{rows[hi][ci]}'"
            if fname in NUMERIC_FIELDS:
                _set(h, fname, raw, parse_number(raw), 0.99, source, loc)
            elif fname == "buy_date":
                _set(h, fname, raw, parse_date(raw), 0.99, source, loc)
            else:
                _set(h, fname, raw, raw or None, 0.99, source, loc)
        label = h.get("name") or h.get("symbol") or ""
        if not label or _SKIP_NAMES.match(label):
            continue
        out.append(h)
    return out, warnings


def parse_csv_bytes(data: bytes, source: str) -> tuple[list[ExtractedHolding], list[str]]:
    import csv

    text = data.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    return parse_table_rows(rows, source)


def parse_excel_bytes(data: bytes, source: str) -> tuple[list[ExtractedHolding], list[str]]:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    all_h, warns = [], []
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        h, w = parse_table_rows(rows, source, location_prefix=f"sheet '{ws.title}' row")
        all_h += h
        warns += [f"[{ws.title}] {x}" for x in w] if not h else []
    if not all_h and not warns:
        warns.append("Workbook contained no holdings table.")
    return all_h, warns


# ---------------------------------------------------------------- text tables (OCR / PDF)

def _merge_number_tokens(tokens: list[OCRToken]) -> list[OCRToken]:
    """Join tokens split by OCR: '₹' '1,234' -> '₹1,234'; '1,23' ',456' -> '1,23,456'; '(12.5' '%)'."""
    out: list[OCRToken] = []
    for t in tokens:
        if out:
            prev = out[-1]
            if prev.text in ("₹", "Rs", "Rs.", "+", "-", "−", "+₹", "-₹", "(") or \
               (t.text in ("%", "%)") ) or (t.text.startswith(",") and prev.text[-1:].isdigit()):
                out[-1] = OCRToken(prev.text + t.text, min(prev.confidence, t.confidence), prev.bbox)
                continue
        out.append(t)
    return out


def _is_num(tok: str) -> bool:
    return parse_number(tok) is not None and bool(re.search(r"\d", tok))


def _numish(tok: str) -> bool:
    """A value slot: parses as a number, or is a garbled number ('5?', '1,2O0') that must keep its column."""
    return _is_num(tok) or (bool(re.search(r"\d", tok)) and not re.search(r"[A-Za-z]{2,}", tok))


def _header_line(lines: list[OCRLine]) -> tuple[int, list[str]]:
    """Find the header line and return the ordered list of fields it names."""
    best_i, best_fields = -1, []
    for i, ln in enumerate(lines[:60]):
        text = ln.text.lower()
        # greedy longest-synonym scan through the line
        found: list[tuple[int, str]] = []
        from .normalize import HEADER_SYNONYMS
        taken = [False] * len(text)
        for fname, syns in HEADER_SYNONYMS.items():
            for s in sorted(syns, key=len, reverse=True):
                for m in re.finditer(r"(?<![a-z])" + re.escape(s) + r"(?![a-z])", text):
                    if not any(taken[m.start():m.end()]):
                        found.append((m.start(), fname))
                        for k in range(m.start(), m.end()):
                            taken[k] = True
        found.sort()
        fields = []
        for _, f in found:
            if f not in fields:
                fields.append(f)
        numeric = [f for f in fields if f in NUMERIC_FIELDS]
        if len(numeric) >= 2 and len(fields) > len(best_fields):
            best_i, best_fields = i, fields
    return best_i, best_fields


def parse_text_table(ocr: OCRResult, source: str) -> tuple[list[ExtractedHolding], list[str]]:
    warnings: list[str] = []
    lines = ocr.lines
    hi, fields = _header_line(lines)
    if hi < 0:
        cards = parse_cards(ocr, source)
        if cards:
            return cards, ["No table header found; read as card layout (mobile app style)."]
        return [], ["Could not find a holdings table in this image/page."]
    num_cols = [f for f in fields if f in NUMERIC_FIELDS]
    out: list[ExtractedHolding] = []
    pending_name: Optional[tuple[str, float, int]] = None
    for li in range(hi + 1, len(lines)):
        toks = _merge_number_tokens(lines[li].tokens)
        if not toks:
            continue
        # Values are the trailing run of numeric tokens; everything before is the label.
        # Taking values from the right keeps names like "Nifty 50 ETF" intact.
        toks = [t for t in toks if t.text.upper() not in ("NSE", "BSE", "EQ")]
        k = len(toks)
        while k > 1 and _numish(toks[k - 1].text):
            k -= 1
        label_toks, num_toks = toks[:k], toks[k:]
        if len(toks) == 1 and _is_num(toks[0].text):
            label_toks, num_toks = [], toks
        if len(num_toks) > len(num_cols) and label_toks:
            extra = len(num_toks) - len(num_cols)
            label_toks, num_toks = label_toks + num_toks[:extra], num_toks[extra:]
        label = " ".join(t.text for t in label_toks).strip(" :|")
        if not num_toks:
            # a name on its own line (two-line rows in some apps)
            if label and not _SKIP_NAMES.match(label):
                pending_name = (label, min((t.confidence for t in label_toks), default=0.0), li)
            continue
        if not label and pending_name:
            label, lconf, _ = pending_name
        else:
            lconf = min((t.confidence for t in label_toks), default=0.0)
        pending_name = None
        if not label or _SKIP_NAMES.match(label):
            continue
        h = ExtractedHolding(source_files=[source])
        loc = f"line {li + 1}"
        _set(h, "name", label, label, lconf, source, loc)
        sym = re.findall(r"\b[A-Z][A-Z0-9&\-]{1,19}\b", label)
        if sym and " " not in label.strip():
            _set(h, "symbol", sym[0], sym[0], lconf, source, loc)
        if len(num_toks) == len(num_cols):
            mapping = list(zip(num_cols, num_toks))
            align_conf = 1.0
        elif len(num_toks) > len(num_cols):
            mapping = list(zip(num_cols, num_toks[-len(num_cols):]))
            align_conf = 0.75
            h.flags.append(f"{len(num_toks) - len(num_cols)} extra number(s) on the row were ignored")
        else:
            # fewer numbers than columns: a cropped screenshot or a blank cell.
            mapping = list(zip(num_cols, num_toks))
            align_conf = 0.55
            h.flags.append("row has fewer values than the header; column alignment uncertain (cropped or blank cell?)")
        for fname, tok in mapping:
            _set(h, fname, tok.text, parse_number(tok.text), tok.confidence * align_conf,
                 source, f"{loc}, column '{fname}'")
        for fname in num_cols:
            if fname not in h.fields:
                _set(h, fname, "", None, 0.0, source, f"{loc}, column '{fname}'")
        out.append(h)
    if not out:
        warnings.append("Header found but no holding rows could be read.")
    return out, warnings


_CARD_PATTERNS = {
    "quantity": re.compile(r"(?i)(?:qty\.?|quantity|shares|units)\s*[:\-]?\s*([\d,]+(?:\.\d+)?)|([\d,]+(?:\.\d+)?)\s*(?:shares|qty|units)\b"),
    "avg_price": re.compile(r"(?i)(?:avg\.?(?:\s*(?:cost|price|buy))?|average(?:\s*price)?|buy\s*avg)\s*[:\-]?\s*(₹?\s?[\d,]+(?:\.\d+)?)"),
    "ltp": re.compile(r"(?i)(?:ltp|cmp|mkt\s*price|current\s*price|market\s*price)\s*[:\-]?\s*(₹?\s?[\d,]+(?:\.\d+)?)"),
    "invested": re.compile(r"(?i)invested\s*(?:value|amt\.?)?\s*[:\-]?\s*(₹?\s?[\d,]+(?:\.\d+)?)"),
    "current_value": re.compile(r"(?i)(?:current|cur\.?|market)\s*(?:value|val\.?)\s*[:\-]?\s*(₹?\s?[\d,]+(?:\.\d+)?)"),
    "pnl": re.compile(r"(?i)(?:p&l|returns?|gain/loss)\s*[:\-]?\s*([+\-−]?\s?₹?\s?[\d,]+(?:\.\d+)?)"),
}


def parse_cards(ocr: OCRResult, source: str) -> list[ExtractedHolding]:
    """Mobile 'card' layouts: a name line followed by labelled values."""
    out: list[ExtractedHolding] = []
    cur: Optional[ExtractedHolding] = None
    for li, ln in enumerate(ocr.lines):
        text = ln.text.strip()
        conf = min((t.confidence for t in ln.tokens), default=0.0)
        hits = {}
        for fname, pat in _CARD_PATTERNS.items():
            m = pat.search(text)
            if m:
                hits[fname] = next(g for g in m.groups() if g)
        if not hits:
            if re.search(r"[A-Za-z]{3,}", text) and not _SKIP_NAMES.match(text) and not NUMERIC_TOKEN.fullmatch(text):
                cur = ExtractedHolding(source_files=[source])
                _set(cur, "name", text, text, conf, source, f"line {li + 1}")
                if re.fullmatch(r"[A-Z][A-Z0-9&\-]{1,19}", text):
                    _set(cur, "symbol", text, text, conf, source, f"line {li + 1}")
                out.append(cur)
            continue
        if cur is None:
            continue
        for fname, raw in hits.items():
            if fname not in cur.fields or cur.fields[fname].value is None:
                _set(cur, fname, raw, parse_number(raw), conf * 0.9, source, f"line {li + 1}")
    return [h for h in out if any(h.get(f) is not None for f in NUMERIC_FIELDS)]


def parse_structured_rows(rows: list[dict], source: str, engine: str) -> list[ExtractedHolding]:
    """Rows already transcribed by a vision model. Unclear fields get low confidence."""
    out = []
    for i, r in enumerate(rows):
        h = ExtractedHolding(source_files=[source])
        unclear = set(r.get("unclear_fields") or [])
        base = 0.88  # a model transcription is never treated as certain
        if r.get("row_partially_cut_off"):
            h.flags.append("row partially cut off at the image edge")
            base = 0.6
        for fname in ("name", "symbol") + tuple(f for f in NUMERIC_FIELDS if f in r):
            raw = (r.get(fname) or "").strip()
            conf = 0.35 if fname in unclear else base
            val = parse_number(raw) if fname in NUMERIC_FIELDS else (raw or None)
            _set(h, fname, raw, val, conf if raw else 0.0, source, f"{engine} row {i + 1}")
        if h.get("name") or h.get("symbol"):
            out.append(h)
    return out


# ---------------------------------------------------------------- PDF

def pdf_to_ocr_result(data: bytes) -> tuple[OCRResult, int]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception as exc:  # noqa: BLE001
            raise ValueError("PDF is password-protected; export an unprotected copy") from exc
    lines: list[OCRLine] = []
    for pi, page in enumerate(reader.pages):
        text = page.extract_text(extraction_mode="layout") or page.extract_text() or ""
        for ln in text.splitlines():
            if ln.strip():
                # text-layer PDFs are exact: confidence 0.99
                lines.append(OCRLine([OCRToken(w, 0.99) for w in re.split(r"\s{1,}", ln.strip())], y=pi * 10000 + len(lines)))
    return OCRResult(lines, engine="pdf-text"), len(reader.pages)
