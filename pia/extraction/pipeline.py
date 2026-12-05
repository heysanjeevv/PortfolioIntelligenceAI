"""Extraction session: uploads in, reviewed holdings out.

Flow: add files -> extract -> enrich & cross-check -> de-duplicate ->
confirmation table (with questions) -> user edits -> confirmed Holdings.
No analysis that produces quantities may run before ``confirm``.
"""
from __future__ import annotations

import io

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from ..models import (CRITICAL_FIELDS, ExtractedField, ExtractedHolding, FieldStatus, Holding,
                      InstrumentType, Lot)
from .normalize import account_fingerprint, find_snapshot_date, parse_date, parse_number, redact
from .ocr import OCRResult, available_backends, classify_image, preprocess
from .parsers import (parse_csv_bytes, parse_excel_bytes, parse_structured_rows, parse_text_table,
                      pdf_to_ocr_result)
from .validate import detect_duplicates, enrich

STALE_DAYS = 3
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".heic", ".bmp", ".tif", ".tiff")


@dataclass
class SourceReport:
    file: str
    kind: str
    sha256: str
    engine: str = ""
    screen_type: str = ""
    rows_found: int = 0
    snapshot_date: Optional[str] = None
    account_hint: Optional[str] = None
    warnings: list[str] = field(default_factory=list)
    duplicate_file_of: Optional[str] = None
    preprocessing: dict = field(default_factory=dict)


@dataclass
class ExtractionSession:
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    holdings: list[ExtractedHolding] = field(default_factory=list)
    sources: list[SourceReport] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    redacted_text: dict[str, str] = field(default_factory=dict)
    today: date = field(default_factory=date.today)

    # ------------------------------------------------------------ ingest
    def add_file(self, filename: str, data: bytes, ocr_backend=None, cloud_ocr: bool = False) -> SourceReport:
        sha = hashlib.sha256(data).hexdigest()
        low = filename.lower()
        kind = ("csv" if low.endswith((".csv", ".tsv", ".txt")) else
                "excel" if low.endswith((".xlsx", ".xlsm")) else
                "pdf" if low.endswith(".pdf") else
                "image" if low.endswith(IMAGE_EXT) else "unknown")
        rep = SourceReport(file=filename, kind=kind, sha256=sha)
        prior = next((s for s in self.sources if s.sha256 == sha), None)
        self.sources.append(rep)
        if prior:
            rep.duplicate_file_of = prior.file
            rep.warnings.append(f"identical to {prior.file}; ignored so holdings are not counted twice")
            self.events.append({"type": "duplicate_file", "file": filename, "same_as": prior.file})
            return rep
        try:
            new, text = self._extract(kind, filename, data, rep, ocr_backend, cloud_ocr)
        except Exception as exc:  # noqa: BLE001 - surface any parser failure to the user
            rep.warnings.append(f"could not read file: {exc}")
            return rep
        safe = redact(text or "")
        self.redacted_text[filename] = safe
        snap = find_snapshot_date(text or "")
        if snap:
            rep.snapshot_date = snap.isoformat()
            if (self.today - snap).days > STALE_DAYS:
                rep.warnings.append(f"data is as of {snap.isoformat()}, {(self.today - snap).days} days old: "
                                    "prices in it are stale and will be replaced by current prices where available")
        rep.account_hint = account_fingerprint(text or "")
        for h in new:
            h.account_hint = rep.account_hint
            h.snapshot_hint = rep.snapshot_date
            enrich(h)
        rep.rows_found = len(new)
        self.holdings.extend(new)
        self.events = [e for e in self.events if e["type"] == "duplicate_file"]
        for h in self.holdings:
            h.duplicate_of = None
            h.flags = [f for f in h.flags if "duplicate of the same holding" not in f
                       and "same stock appears" not in f and "different account" not in f]
        self.events += detect_duplicates(self.holdings)
        return rep

    def _extract(self, kind, filename, data, rep, ocr_backend, cloud_ocr):
        if kind == "csv":
            rep.engine = "csv"
            h, w = parse_csv_bytes(data, filename)
            rep.warnings += w
            return h, data.decode("utf-8-sig", errors="replace")
        if kind == "excel":
            rep.engine = "excel"
            h, w = parse_excel_bytes(data, filename)
            rep.warnings += w
            return h, _excel_text(data)
        if kind == "pdf":
            ocr, pages = pdf_to_ocr_result(data)
            rep.engine = f"pdf-text ({pages} pages)"
            if not ocr.lines:
                # scanned PDF: render each page and run OCR on it
                images = render_pdf_pages(data)
                if not images:
                    rep.warnings.append("PDF has no text layer and could not be rendered. Upload page screenshots instead.")
                    return [], ""
                allh, texts = [], []
                for i, img in enumerate(images, 1):
                    h, t = self._extract("image", f"{filename} p{i}", img, rep, ocr_backend, cloud_ocr)
                    allh += h
                    texts.append(t)
                rep.engine = f"scanned pdf ({len(images)} pages) via {rep.engine}"
                rep.warnings.append("scanned PDF read with OCR: check every highlighted value")
                return allh, "\n".join(texts)
            h, w = parse_text_table(ocr, filename)
            rep.warnings += w
            return h, ocr.text
        if kind == "image":
            backend = ocr_backend
            if backend is None:
                backs = available_backends(cloud_opt_in=cloud_ocr)
                if not backs:
                    rep.warnings.append("No OCR engine available: run `pip install rapidocr_onnxruntime` (free, "
                                        "local), or allow cloud OCR. You can also add holdings manually.")
                    return [], ""
                backend = backs[0]
            try:
                processed, info = preprocess(data) if data else (data, {})
            except Exception:  # noqa: BLE001 - tests pass empty bytes with a static backend
                processed, info = data, {}
            rep.preprocessing = info
            if info.get("low_resolution"):
                rep.warnings.append("low-resolution image: readings have lower confidence; check numbers carefully")
            ocr: OCRResult = backend.recognise(processed if backend.name in ("tesseract", "rapidocr") else data)
            rep.engine = ocr.engine
            rep.warnings += ocr.warnings
            rep.screen_type = classify_image(ocr.text)
            if rep.screen_type == "positions":
                rep.warnings.append("this looks like an intraday/F&O positions screen, not long-term holdings")
            if ocr.structured_rows is not None:
                h = parse_structured_rows(ocr.structured_rows, filename, ocr.engine)
            else:
                h, w = parse_text_table(ocr, filename)
                rep.warnings += w
            if info.get("low_resolution"):
                for x in h:
                    for f in x.fields.values():
                        f.confidence = round(f.confidence * 0.85, 3)
            return h, ocr.text
        rep.warnings.append("unsupported file type")
        return [], ""

    # ------------------------------------------------------------ manual entry
    def add_manual(self, name: str, quantity: float, avg_price: Optional[float], symbol: str = "",
                   ltp: Optional[float] = None, buy_date: Optional[str] = None) -> ExtractedHolding:
        h = ExtractedHolding(source_files=["manual entry"])
        for k, v in (("name", name), ("symbol", symbol or None), ("quantity", quantity),
                     ("avg_price", avg_price), ("ltp", ltp)):
            h.fields[k] = ExtractedField(v, 1.0 if v is not None else 0.0, "manual entry", "typed by user",
                                         FieldStatus.USER_CONFIRMED if v is not None else FieldStatus.MISSING)
        if buy_date:
            h.fields["buy_date"] = ExtractedField(parse_date(buy_date), 1.0, "manual entry", "typed by user",
                                                  FieldStatus.USER_CONFIRMED, buy_date)
        enrich(h)
        for k in ("quantity", "avg_price"):
            if h.fields[k].value is not None:
                h.fields[k].status = FieldStatus.USER_CONFIRMED
        self.holdings.append(h)
        return h

    # ------------------------------------------------------------ review
    def active(self) -> list[ExtractedHolding]:
        return [h for h in self.holdings if not h.duplicate_of]

    def questions(self) -> list[dict]:
        """Only the questions this upload makes necessary."""
        qs = [{"id": "complete", "text": "Is this your complete portfolio, or only one account/broker? "
                                         "Add other holdings so the analysis sees your whole position."},
              {"id": "cash", "text": "Do you have cash available to invest? It changes whether adding is possible."}]
        if any(h.critical_unresolved() for h in self.active()):
            qs.append({"id": "critical", "text": "Some quantities or average prices could not be read with "
                                                 "confidence. Please confirm the highlighted cells."})
        if any("avg_price" in h.critical_unresolved() and h.get("avg_price") is None for h in self.active()):
            qs.append({"id": "avg_missing", "text": "Average purchase price is missing for some holdings. "
                                                    "It is needed for gains and tax, not for judging the business."})
        if not any(h.get("buy_date") for h in self.active()):
            qs.append({"id": "dates", "text": "Purchase dates are not visible. Upload a tax P&L or tradebook to "
                                              "estimate short- vs long-term tax; otherwise tax is shown as a range."})
        if any(e["type"] in ("conflict", "separate_accounts") for e in self.events):
            qs.append({"id": "accounts", "text": "The same stock appears more than once with different values. "
                                                 "Are these different accounts?"})
        if len({s.account_hint for s in self.sources if s.account_hint}) > 1:
            qs.append({"id": "multi_account", "text": "Uploads seem to come from more than one account. "
                                                      "They are kept separate and combined only for the overview."})
        if any(s.screen_type == "positions" for s in self.sources):
            qs.append({"id": "positions", "text": "One screenshot looks like trading positions. Are there open "
                                                  "orders or pending settlements we should know about?"})
        return qs

    def confirmation_table(self) -> dict:
        return {
            "session_id": self.id,
            "holdings": [h.to_dict() for h in self.holdings],
            "sources": [s.__dict__ for s in self.sources],
            "events": self.events,
            "questions": self.questions(),
            "ready_to_confirm": not any(h.critical_unresolved() for h in self.active()),
        }

    def apply_edits(self, edits: list[dict]) -> None:
        """edits: [{id, field, value}] or [{id, action: remove|keep|confirm}]"""
        idx = {h.id: h for h in self.holdings}
        for e in edits:
            h = idx.get(e.get("id"))
            if h is None:
                continue
            act = e.get("action")
            if act == "remove":
                self.holdings.remove(h)
                idx.pop(h.id)
                continue
            if act == "keep":            # user says: not a duplicate, a separate holding
                h.duplicate_of = None
                continue
            if act == "confirm":
                for f in h.fields.values():
                    if f.value is not None:
                        f.status = FieldStatus.USER_CONFIRMED
                continue
            name, val = e.get("field"), e.get("value")
            if name:
                if name in ("quantity", "avg_price", "ltp", "invested", "current_value", "pnl"):
                    val = parse_number(str(val)) if not isinstance(val, (int, float)) else float(val)
                if name == "buy_date" and isinstance(val, str):
                    val = parse_date(val)
                old = h.fields.get(name)
                h.fields[name] = ExtractedField(val, 1.0, "user", f"edited (was {old.raw if old else ''!s})",
                                                FieldStatus.USER_EDITED, str(val))

    def confirm(self) -> list[Holding]:
        """Return verified Holdings. Raises if any critical field is still unresolved."""
        bad = {h.get("name") or h.id: h.critical_unresolved() for h in self.active() if h.critical_unresolved()}
        if bad:
            raise ValueError(f"unconfirmed critical fields: {bad}")
        out = []
        for h in self.active():
            inst = InstrumentType(h.get("instrument_type") or "EQUITY")
            lots = []
            if h.get("buy_date"):
                lots = [Lot(int(h.get("quantity")), h.get("avg_price"), h.get("buy_date"))]
            out.append(Holding(
                symbol=(h.get("symbol") or h.get("name") or "").upper(), name=h.get("name") or h.get("symbol"),
                quantity=float(h.get("quantity")), avg_price=h.get("avg_price"), instrument_type=inst,
                ltp=h.get("ltp"), lots=lots, verified=True, account=h.account_hint or "primary",
                isin=h.get("isin"),
                price_date=date.fromisoformat(h.snapshot_hint) if h.snapshot_hint else None,
            ))
        return out


def _excel_text(data: bytes) -> str:
    """All cell text, used only for account fingerprinting and snapshot dates (then redacted)."""
    import io
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    return "\n".join(" ".join(str(c) for c in r if c is not None) for ws in wb.worksheets
                     for r in ws.iter_rows(values_only=True))


def render_pdf_pages(data: bytes, scale: float = 2.0, max_pages: int = 20) -> list[bytes]:
    """Render PDF pages to PNG bytes (for scanned statements). Empty list if the renderer is unavailable."""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return []
    out = []
    doc = pdfium.PdfDocument(data)
    try:
        for i in range(min(len(doc), max_pages)):
            pil = doc[i].render(scale=scale).to_pil()
            buf = io.BytesIO()
            pil.save(buf, format="PNG")
            out.append(buf.getvalue())
    finally:
        doc.close()
    return out


def mark_all_confirmed(session: ExtractionSession) -> None:
    """Helper for scripted flows: the user ticked 'all values are correct'."""
    for h in session.active():
        for n in CRITICAL_FIELDS:
            f = h.fields.get(n)
            if f is not None and f.value is not None and f.status != FieldStatus.CONFLICT:
                f.status = FieldStatus.USER_CONFIRMED
