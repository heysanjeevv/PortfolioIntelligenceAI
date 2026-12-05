"""Corporate-action detection from the Bhavcopy itself, and price-history adjustment.

NSE's UDiFF Bhavcopy reports the previous close *unadjusted*, so a 1:5 split
shows up as an ~80% one-day "fall". Daily price bands cap ordinary moves at
20%, so a fall of more than 30% whose size matches a common split/bonus ratio
is classified as a corporate action and earlier prices are divided by that
factor. A large fall that matches no common ratio is reported as
"unexplained" and left unadjusted, so the user is told rather than guessed for.
"""
from __future__ import annotations

import csv
from datetime import date
from pathlib import Path
from typing import Iterable, Optional

# split / bonus factors seen on NSE (1:10 bonus = 1.1, 1:1 bonus = 2, 10->1 split = 10, ...)
COMMON_FACTORS = [1.1, 1.2, 1.25, 4 / 3, 1.5, 5 / 3, 2, 2.5, 3, 4, 5, 6, 8, 10, 20, 25, 50, 100]
MIN_DROP = 0.30          # ordinary price bands stop at 20%
TOLERANCE = 0.12         # observed factor within 12% of a common one (the stock can still move that day)
FIELDS = ["symbol", "ex_date", "factor", "observed", "kind", "confidence"]


def classify_jump(prev_close: float, close: float) -> Optional[dict]:
    if not prev_close or not close or close / prev_close > 1 - MIN_DROP:
        return None
    observed = prev_close / close
    best = min(COMMON_FACTORS, key=lambda f: abs(observed / f - 1))
    if abs(observed / best - 1) <= TOLERANCE:
        kind = "bonus" if best < 2 else "split or bonus"
        return {"factor": round(best, 4), "observed": round(observed, 4), "kind": kind,
                "confidence": "high" if abs(observed / best - 1) <= 0.05 else "medium"}
    return {"factor": None, "observed": round(observed, 4), "kind": "unexplained large fall", "confidence": "low"}


def detect(rows: Iterable[dict]) -> list[dict]:
    """rows sorted by (symbol, trade_date) with close and prev_close."""
    out, last_sym, last_close = [], None, None
    for r in rows:
        try:
            c, p = float(r["close"]), float(r.get("prev_close") or 0)
        except (TypeError, ValueError):
            continue
        if r["symbol"] == last_sym and p > 0:
            hit = classify_jump(p, c)
            if hit:
                out.append({"symbol": r["symbol"], "ex_date": r["trade_date"], **hit})
        last_sym, last_close = r["symbol"], c
    return out


def write(path: Path, events: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(events)


def load(path: Path) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    if not path.exists():
        return out
    with path.open() as f:
        for r in csv.DictReader(f):
            r["ex_date"] = date.fromisoformat(r["ex_date"])
            r["factor"] = float(r["factor"]) if r["factor"] else None
            out.setdefault(r["symbol"].upper(), []).append(r)
    return out


def adjust(history: list[tuple[date, float, float]], events: list[dict]) -> list[tuple[date, float, float]]:
    """Divide prices before each ex-date by its factor (turnover unchanged)."""
    facts = [(e["ex_date"], e["factor"]) for e in events if e.get("factor")]
    if not facts:
        return history
    out = []
    for d, px, t in history:
        f = 1.0
        for ex, k in facts:
            if d < ex:
                f *= k
        out.append((d, px / f, t))
    return out
