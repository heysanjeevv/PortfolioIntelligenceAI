"""Market and fundamental data access with provenance, freshness and failover.

What ships
- ``LocalEODProvider``: NSE end-of-day closes from public Bhavcopy files
  (data/reference/nse_eod_prices.csv, exported from the EquityLens project).
- ``UploadPriceProvider``: the price printed on the user's own screenshot.
- ``ManualPriceProvider``: prices the user types.
- ``FundamentalsStore``: JSON files in data/fundamentals/, one per company,
  each value with its source and period. No licensed fundamentals feed is
  configured, so real companies have no fundamentals until a file is added.
- ``FundHoldingsStore``: scheme portfolio disclosures in data/funds/ with the
  disclosure date (AMCs publish these monthly).

Nothing here invents data. A missing value stays missing, and the research
engine marks the conclusion it would have supported as "research required".
"""
from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Optional, Protocol

from ..models import PriceQuote

DATA_DIR = Path(os.getenv("PIA_DATA_DIR", Path(__file__).resolve().parents[2] / "data"))
MARKET_DIR = Path(os.getenv("PIA_MARKET_DIR", DATA_DIR / "market"))   # synced NSE/AMFI files
STALE_PRICE_DAYS = 5
CONFLICT_TOL = 0.02


class PriceProvider(Protocol):
    name: str

    def quote(self, symbol: str) -> Optional[PriceQuote]: ...


class ProviderError(RuntimeError):
    pass


@lru_cache(maxsize=4)
def _load_eod(path: str) -> dict[str, list[tuple[date, float, float]]]:
    """Load one CSV, or every *eod_prices.csv in one or more directories ("a|b").

    Later paths win for the same symbol and date, so synced market data
    (data/market) overrides the bundled snapshot (data/reference).
    """
    out: dict[str, list[tuple[date, float, float]]] = {}
    files = []
    for part in path.split("|"):
        p = Path(part)
        files += sorted(p.glob("*eod_prices.csv")) if p.is_dir() else ([p] if p.exists() else [])
    for fp in files:
        with fp.open(newline="") as f:
            rd = csv.reader(f)
            head = next(rd, [])
            try:
                i_s, i_d, i_c = head.index("symbol"), head.index("trade_date"), head.index("close")
            except ValueError:
                continue
            i_t = head.index("turnover_inr") if "turnover_inr" in head else None
            for r in rd:
                try:
                    t = float(r[i_t] or 0) if i_t is not None else 0.0
                    out.setdefault(r[i_s].upper(), []).append((date.fromisoformat(r[i_d]), float(r[i_c]), t))
                except (ValueError, IndexError):
                    continue
    from ..market import corporate
    corp = {}
    for part in path.split("|"):
        corp.update(corporate.load(Path(part) / "corporate_actions.csv"))
    for k, v in out.items():
        dedup = {}
        for d, px, t in v:            # later files override earlier ones for the same day
            dedup[d] = (d, px, t)
        out[k] = corporate.adjust(sorted(dedup.values()), corp.get(k, []))
    return out


def corporate_actions(symbol: str) -> list[dict]:
    from ..market import corporate
    return corporate.load(MARKET_DIR / "corporate_actions.csv").get(symbol.upper(), [])


class LocalEODProvider:
    name = "nse-bhavcopy-eod"

    def __init__(self, path: Optional[Path] = None, today: Optional[date] = None):
        self.path = str(path) if path else f"{DATA_DIR / 'reference'}|{MARKET_DIR}"
        self.today = today or date.today()

    def history(self, symbol: str) -> list[tuple[date, float, float]]:
        return _load_eod(self.path).get(symbol.upper(), [])

    def quote(self, symbol: str) -> Optional[PriceQuote]:
        h = self.history(symbol)
        if not h:
            return None
        d, px, _ = h[-1]
        return PriceQuote(symbol, px, d, self.name, stale=(self.today - d).days > STALE_PRICE_DAYS)

    def avg_daily_turnover(self, symbol: str, days: int = 20) -> Optional[float]:
        h = self.history(symbol)[-days:]
        if not h:
            return None
        return sum(t for _, _, t in h) / len(h)


class UploadPriceProvider:
    name = "screenshot"

    def __init__(self, prices: dict[str, tuple[float, Optional[date]]], today: Optional[date] = None):
        self.prices = {k.upper(): v for k, v in prices.items()}
        self.today = today or date.today()

    def quote(self, symbol: str) -> Optional[PriceQuote]:
        v = self.prices.get(symbol.upper())
        if not v or v[0] is None:
            return None
        px, d = v
        if d is None:   # no date visible on the upload: cannot be treated as a current price
            return PriceQuote(symbol, px, self.today, self.name + " (date unknown)", stale=True)
        return PriceQuote(symbol, px, d, self.name, stale=(self.today - d).days > STALE_PRICE_DAYS)


class ManualPriceProvider:
    name = "manual"

    def __init__(self, prices: dict[str, float], as_of: Optional[date] = None):
        self.prices = {k.upper(): v for k, v in prices.items()}
        self.as_of = as_of or date.today()

    def quote(self, symbol: str) -> Optional[PriceQuote]:
        px = self.prices.get(symbol.upper())
        return PriceQuote(symbol, px, self.as_of, self.name) if px else None


@dataclass
class PriceResolution:
    quote: Optional[PriceQuote]
    tried: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)

    @property
    def validated(self) -> bool:
        return self.quote is not None and not self.quote.stale


class PriceChain:
    """Ordered providers with failover, staleness and cross-source conflict checks."""

    def __init__(self, providers: list):
        self.providers = providers

    def resolve(self, symbol: str) -> PriceResolution:
        res = PriceResolution(None)
        quotes: list[PriceQuote] = []
        for p in self.providers:
            res.tried.append(p.name)
            try:
                q = p.quote(symbol)
            except Exception as exc:  # noqa: BLE001 - failover on any provider error
                res.errors.append(f"{p.name}: {exc}")
                continue
            if q:
                quotes.append(q)
        if not quotes:
            return res
        fresh = [q for q in quotes if not q.stale]
        # provider order is priority order (market data before uploads); newest only among stale fallbacks
        best = fresh[0] if fresh else max(quotes, key=lambda q: q.as_of)
        res.quote = best
        for q in quotes:
            if q is not best and abs((q.as_of - best.as_of).days) <= 1 and abs(q.price - best.price) / best.price > CONFLICT_TOL:
                res.conflicts.append(f"{q.source} shows Rs {q.price:,.2f} vs {best.source} Rs {best.price:,.2f} "
                                     f"on {best.as_of}")
        return res


# ---------------------------------------------------------------- fundamentals

@dataclass
class Fundamentals:
    symbol: str
    name: str
    sector: str
    template: str                       # industrial | bank | nbfc | insurance | it_services | utility
    market_cap_cr: Optional[float]
    annual: list[dict]                  # oldest -> newest; each {fy, revenue, ebit, pat, cfo, capex, debt, equity, ...}
    governance: dict
    valuation: dict
    sources: list[dict]
    as_of: Optional[date]
    is_demo: bool = False
    thesis: dict = field(default_factory=dict)
    provenance: dict = field(default_factory=dict)   # e.g. AI-collected, user_verified, validation issues
    sector_kpis: dict = field(default_factory=dict)  # sector-specific operating numbers (CASA, attrition, EBITDA/t ...)

    @property
    def ai_unverified(self) -> bool:
        return bool(self.provenance) and "AI" in self.provenance.get("method", "") and \
            not self.provenance.get("user_verified")

    def series(self, key: str) -> list[Optional[float]]:
        return [row.get(key) for row in self.annual]

    def latest(self, key: str) -> Optional[float]:
        for row in reversed(self.annual):
            if row.get(key) is not None:
                return row[key]
        return None


class FundamentalsStore:
    def __init__(self, directory: Optional[Path] = None):
        self.dir = Path(directory or DATA_DIR / "fundamentals")

    def get(self, symbol: str) -> Optional[Fundamentals]:
        p = self.dir / f"{symbol.upper()}.json"
        if not p.exists():
            return None
        d = json.loads(p.read_text())
        return Fundamentals(
            symbol=d["symbol"], name=d.get("name", d["symbol"]), sector=d.get("sector", "Unknown"),
            template=d.get("template", "industrial"), market_cap_cr=d.get("market_cap_cr"),
            annual=d.get("annual", []), governance=d.get("governance", {}), valuation=d.get("valuation", {}),
            sources=d.get("sources", []), as_of=date.fromisoformat(d["as_of"]) if d.get("as_of") else None,
            is_demo=bool(d.get("is_demo")), thesis=d.get("thesis", {}), provenance=d.get("provenance", {}),
            sector_kpis=d.get("sector_kpis", {}),
        )


class FundHoldingsStore:
    def __init__(self, directory: Optional[Path] = None):
        self.dir = Path(directory or DATA_DIR / "funds")

    def get(self, key: str, name: Optional[str] = None, isin: Optional[str] = None) -> Optional[dict]:
        """By file key first; then (imported AMC disclosures) by the fund's ISIN or scheme name, any plan."""
        p = self.dir / f"{key.upper()}.json"
        if p.exists():
            return json.loads(p.read_text())
        if not (name or isin) or not self.dir.exists():
            return None
        from ..market.nav import _norm, match_fund
        names = {_norm(name)} if name else set()
        if isin:
            m = match_fund(isin=isin)
            if m:
                names.add(_norm(m["scheme"]))
                q = self.dir / f"AMFI{m['scheme_code']}.json"
                if q.exists():
                    return json.loads(q.read_text())
        names.discard("")
        if not names:
            return None
        for q in sorted(self.dir.glob("*.json")):
            try:
                d = json.loads(q.read_text())
            except ValueError:
                continue
            if names & {_norm(a) for a in d.get("aliases", []) + [d.get("name", "")]}:
                return d
        return None

    def list(self) -> list[dict]:
        out = []
        for q in sorted(self.dir.glob("*.json")) if self.dir.exists() else []:
            try:
                d = json.loads(q.read_text())
            except ValueError:
                continue
            out.append({"key": d.get("key", q.stem), "name": d.get("name"), "as_of": d.get("as_of"),
                        "asset_class": d.get("asset_class"), "stocks": len(d.get("holdings", [])),
                        "mix": d.get("mix"), "is_demo": bool(d.get("is_demo")), "source": d.get("source")})
        return out


def sector_for(symbol: str, fundamentals: Optional[Fundamentals]) -> str:
    if fundamentals and fundamentals.sector:
        return fundamentals.sector
    from ..extraction.validate import symbol_master
    row = symbol_master().get(symbol.upper())
    if (row or {}).get("industry"):
        return row["industry"]
    from ..market.members import industry
    return industry(symbol) or "Unclassified"
