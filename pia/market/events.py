"""Price-derived event alerts for a stock: corporate actions, big moves, unusual turnover,
new period highs/lows and deep drawdowns. These come from exchange data only; this
is not a news feed (no free official news source is configured)."""
from __future__ import annotations

from datetime import date
from typing import Optional

BIG_MOVE = 0.08
TURNOVER_SPIKE = 3.0
DEEP_DRAWDOWN = 0.30


def events_for(symbol: str, history: list[tuple[date, float, float]], corporate: Optional[list[dict]] = None,
               today: Optional[date] = None, recent_sessions: int = 10) -> list[dict]:
    out: list[dict] = []
    today = today or date.today()
    if corporate:
        for e in corporate:
            if (today - e["ex_date"]).days <= 365:
                if e.get("factor"):
                    out.append({"type": "corporate_action", "severity": "watch", "date": e["ex_date"].isoformat(),
                                "text": f"{e['kind'].capitalize()} on {e['ex_date']:%d %b %Y} (price factor about "
                                        f"{e['factor']:g}x). Check that your quantity and average price are adjusted."})
                else:
                    out.append({"type": "corporate_action", "severity": "alert", "date": e["ex_date"].isoformat(),
                                "text": f"Price fell to 1/{e['observed']:.2f} on {e['ex_date']:%d %b %Y}, which matches "
                                        "no common split/bonus ratio: check for a demerger, rights issue or other event."})
    if len(history) < 2:
        return out
    closes = [c for _, c, _ in history]
    recent = history[-recent_sessions:]
    base = len(history) - len(recent)
    for i, (d, c, t) in enumerate(recent):
        j = base + i
        if j == 0:
            continue
        prev = closes[j - 1]
        move = c / prev - 1 if prev else 0
        if abs(move) >= BIG_MOVE and not any(e["date"] == d.isoformat() for e in out):
            out.append({"type": "big_move", "severity": "watch", "date": d.isoformat(),
                        "text": f"{'Rose' if move > 0 else 'Fell'} {abs(move):.1%} on {d:%d %b %Y}."})
        window = [x[2] for x in history[max(0, j - 20):j] if x[2]]
        if t and len(window) >= 10:
            avg = sum(window) / len(window)
            if avg and t / avg >= TURNOVER_SPIKE:
                out.append({"type": "turnover_spike", "severity": "info", "date": d.isoformat(),
                            "text": f"Traded value {t / avg:.1f}x its 20-day average on {d:%d %b %Y}."})
    last_d, last, _ = history[-1]
    hi, lo = max(closes), min(closes)
    n = len(closes)
    if n >= 120 and last >= hi:
        out.append({"type": "period_high", "severity": "info", "date": last_d.isoformat(),
                    "text": f"Closed at a {n}-session high."})
    if n >= 120 and last <= lo:
        out.append({"type": "period_low", "severity": "watch", "date": last_d.isoformat(),
                    "text": f"Closed at a {n}-session low."})
    if hi and 1 - last / hi >= DEEP_DRAWDOWN:
        out.append({"type": "drawdown", "severity": "watch", "date": last_d.isoformat(),
                    "text": f"{1 - last / hi:.0%} below its {n}-session high."})
    out.sort(key=lambda e: e["date"], reverse=True)
    return out
