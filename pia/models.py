"""Core data models shared by every workflow.

Design rules
- A value that was not observed is ``None``; it is never silently zero.
- Every extracted value carries its provenance and a confidence score.
- A holding is only "verified" when the user confirmed its critical fields.
"""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import date
from enum import Enum
from typing import Any, Optional


class InstrumentType(str, Enum):
    EQUITY = "EQUITY"
    ETF = "ETF"
    MUTUAL_FUND = "MUTUAL_FUND"
    DEBT = "DEBT"
    CASH = "CASH"
    GOLD = "GOLD"
    OTHER = "OTHER"
    UNKNOWN = "UNKNOWN"


class FieldStatus(str, Enum):
    OK = "ok"                 # read clearly and passed cross-checks
    LOW_CONFIDENCE = "low_confidence"
    CONFLICT = "conflict"     # two sources disagree
    MISSING = "missing"       # not visible in the source
    DERIVED = "derived"       # computed from other extracted fields
    USER_CONFIRMED = "user_confirmed"
    USER_EDITED = "user_edited"


CRITICAL_FIELDS = ("quantity", "avg_price")
CONFIDENCE_THRESHOLD = 0.80


@dataclass
class ExtractedField:
    value: Any = None
    confidence: float = 0.0
    source: str = ""              # file name / upload id
    location: str = ""            # "row 3", "page 2 line 14", "bbox x,y,w,h"
    status: FieldStatus = FieldStatus.MISSING
    raw: str = ""                 # exact text as read, before parsing

    def needs_review(self) -> bool:
        if self.status in (FieldStatus.USER_CONFIRMED, FieldStatus.USER_EDITED):
            return False
        if self.status in (FieldStatus.CONFLICT, FieldStatus.MISSING, FieldStatus.LOW_CONFIDENCE):
            return True
        return self.confidence < CONFIDENCE_THRESHOLD

    def to_dict(self) -> dict:
        d = asdict(self)
        d["status"] = self.status.value
        d["needs_review"] = self.needs_review()
        return d


EXTRACTED_FIELD_NAMES = (
    "name", "symbol", "exchange", "instrument_type", "quantity", "avg_price",
    "ltp", "invested", "current_value", "pnl", "pnl_pct", "weight_pct", "isin",
)


@dataclass
class ExtractedHolding:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    fields: dict[str, ExtractedField] = field(default_factory=dict)
    source_files: list[str] = field(default_factory=list)
    account_hint: Optional[str] = None     # redacted account fingerprint, never the raw id
    snapshot_hint: Optional[str] = None    # date/time text seen on the screenshot
    duplicate_of: Optional[str] = None
    flags: list[str] = field(default_factory=list)

    def get(self, name: str) -> Any:
        f = self.fields.get(name)
        return None if f is None else f.value

    def field(self, name: str) -> ExtractedField:
        if name not in self.fields:
            self.fields[name] = ExtractedField()
        return self.fields[name]

    def critical_unresolved(self) -> list[str]:
        out = []
        for n in CRITICAL_FIELDS:
            f = self.fields.get(n)
            if f is None or f.value is None or f.needs_review():
                out.append(n)
        return out

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "fields": {k: v.to_dict() for k, v in self.fields.items()},
            "source_files": self.source_files,
            "account_hint": self.account_hint,
            "snapshot_hint": self.snapshot_hint,
            "duplicate_of": self.duplicate_of,
            "flags": self.flags,
            "critical_unresolved": self.critical_unresolved(),
        }


@dataclass
class Lot:
    quantity: int
    price: float
    buy_date: Optional[date] = None


@dataclass
class Holding:
    """A confirmed holding used for analysis."""
    symbol: str
    name: str
    quantity: float
    avg_price: Optional[float]
    instrument_type: InstrumentType = InstrumentType.EQUITY
    exchange: str = "NSE"
    ltp: Optional[float] = None            # price as seen in the upload
    lots: list[Lot] = field(default_factory=list)
    verified: bool = False                 # user confirmed quantity and avg price
    account: str = "primary"
    isin: Optional[str] = None
    sector: Optional[str] = None
    price_date: Optional[date] = None      # "as on" date printed on the upload, if any

    @property
    def invested(self) -> Optional[float]:
        if self.avg_price is None:
            return None
        return round(self.quantity * self.avg_price, 2)


@dataclass
class PriceQuote:
    symbol: str
    price: float
    as_of: date
    source: str
    stale: bool = False


@dataclass
class InvestorProfile:
    age: Optional[int] = None
    horizon_years: Optional[float] = None
    risk_tolerance: str = "moderate"        # conservative | moderate | aggressive (stated)
    monthly_income: Optional[float] = None
    monthly_expenses: Optional[float] = None
    monthly_investment: float = 0.0
    emergency_fund_months: Optional[float] = None
    liabilities: float = 0.0
    dependents: int = 0
    liquidity_need_12m: float = 0.0
    tax_slab_pct: float = 30.0
    tax_residency: str = "IN"
    available_cash: float = 0.0
    max_position_pct: Optional[float] = None    # per-investor cap; derived if None
    max_sector_pct: Optional[float] = None
    target_return_pct: Optional[float] = None
    goals: list[dict] = field(default_factory=list)
    preferences: dict = field(default_factory=dict)
    risk_capacity: Optional[str] = None         # computed: low | medium | high
