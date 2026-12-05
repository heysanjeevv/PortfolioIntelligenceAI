"""Corporate actions: splits and bonus issues, plus detection of unadjusted uploads.

A split or bonus changes quantity and per-share cost but not the amount invested.
Cost-basis treatment for bonus shares under Indian tax rules differs (bonus
shares have nil cost; the original shares keep their cost); ``apply_bonus_tax_lots``
models that for tax lots, while ``apply_bonus`` gives the broker-style averaged view.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from ..models import Holding, Lot


def apply_split(h: Holding, old_fv: float, new_fv: float) -> Holding:
    """Face-value split, e.g. Rs 10 -> Rs 2 is a 1:5 split (ratio 5)."""
    ratio = old_fv / new_fv
    h.quantity = h.quantity * ratio
    if h.avg_price is not None:
        h.avg_price = h.avg_price / ratio
    if h.ltp is not None:
        h.ltp = h.ltp / ratio
    h.lots = [Lot(int(l.quantity * ratio), l.price / ratio, l.buy_date) for l in h.lots]
    return h


def apply_bonus(h: Holding, bonus: int, held: int) -> Holding:
    """Bonus bonus:held (e.g. 1:1). Broker view: quantity up, average cost down, invested unchanged."""
    ratio = (held + bonus) / held
    h.quantity = h.quantity * ratio
    if h.avg_price is not None:
        h.avg_price = h.avg_price / ratio
    if h.ltp is not None:
        h.ltp = h.ltp / ratio
    return h


def apply_bonus_tax_lots(lots: list[Lot], bonus: int, held: int, allotment: date) -> list[Lot]:
    """Tax view: original lots unchanged; bonus shares form new lots at nil cost acquired on allotment."""
    new = []
    for l in lots:
        extra = l.quantity * bonus // held
        if extra:
            new.append(Lot(extra, 0.0, allotment))
    return lots + new


def detect_unadjusted(upload_price: Optional[float], market_price: Optional[float]) -> Optional[str]:
    """Flag when an uploaded price differs from the market price by a near-integer factor (split/bonus)."""
    if not upload_price or not market_price:
        return None
    r = upload_price / market_price
    for k in (2, 3, 4, 5, 10):
        if abs(r - k) / k < 0.04:
            return (f"uploaded price is about {k}x the market price: a split or bonus may have happened after "
                    f"the screenshot. Check the quantity before acting.")
        if abs(1 / r - k) / k < 0.04:
            return (f"market price is about {k}x the uploaded price: check for a corporate action or a misread price.")
    return None
