"""A full equity research report for one company, written for someone with no finance background.

Everything here is computed in Python from the data on file: the same analysts, deep checks and price facts the
rest of the app uses. Claude writes nothing in this report. Text that came from AI research (growth drivers and
risks) is passed through as data and labelled; the UI escapes it.

The report is rebuilt every time it is opened, so it follows each market sync, new research and Screener import.
A small snapshot per company (in data/reports/stocks/, kept on this computer) lets the report say what changed
since the last time it was built on an earlier day.
"""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from typing import Optional

from .data import DATA_DIR

REPORT_VERSION = 1
KEEP_SNAPSHOTS = 60

BOTTOM_LINE = {
    "passes": ("good", "A strong business at a price that looks reasonable",
               "It passes every check in this app: business quality, finances, accounting, management and price."),
    "expensive": ("warn", "A decent business, but the price already expects a lot",
                  "The business holds up, but today's price only makes sense if the future is clearly better than "
                  "the past."),
    "weak": ("warn", "Some important checks fail",
             "One or more measures of the business are below what this app needs before it calls a company "
             "a candidate."),
    "thesis": ("bad", "The reasons to own it are weakening",
               "Two or more of the conditions that would break the case are already breached."),
    "governance": ("bad", "Concerns about how the company is run",
                   "Promoter pledging, a falling promoter stake, auditor remarks or regulatory issues were found."),
    "forensic": ("bad", "The accounts show warning signs",
                 "The accounting checks found patterns that often come before trouble. Read the annual report first."),
    "illiquid": ("warn", "Hard to buy and sell",
                 "Too little of the share trades each day for this app to suggest it."),
    "insufficient": ("info", "Not enough information to judge",
                     "Some of the numbers needed for a fair view are missing. Nothing is guessed."),
}

SCORE_PLAIN = [
    ("business_quality", "Business quality", "How much the business earns on the money put into it, and how steady that is."),
    ("fundamental", "Financial strength", "Growth, profit margins, debt and how much profit arrives as cash."),
    ("governance", "Management & trust", "Promoter stake and pledging, auditor remarks and related-party dealings."),
    ("forensic", "Clean accounts", "Accounting checks that look for profit that is not backed by cash."),
    ("sector", "Against its own industry", "The same measures compared with what is normal in its industry."),
    ("valuation", "Price vs profit", "Today's price against the company's own history and its industry (P/E view)."),
    ("cash_flow", "Price vs cash it can make", "Today's price against the cash the business can produce (cash-flow view)."),
]

GLOSSARY = {
    "Return on capital (ROCE)": "Profit before interest and tax for every ₹100 put into the business by "
                                "shareholders and lenders. Higher is better; above 15% is good for most industries.",
    "Return on equity (ROE)": "Profit for every ₹100 of shareholders' money in the business.",
    "Operating margin": "Out of every ₹100 of sales, how much is left as operating profit.",
    "Debt to equity": "Borrowings compared with shareholders' money. 0.5x means ₹50 of debt for every ₹100 of equity.",
    "Cash conversion": "How much of the reported profit actually arrived in the bank as cash. Around 100% or more is "
                       "healthy.",
    "Free cash flow": "Cash left after the company has paid for its new machines, buildings and software.",
    "CAGR": "Compound annual growth rate: the steady yearly growth that takes you from the first number to the last.",
    "P/E (price to earnings)": "How many years of today's profit you pay for when you buy the share. A P/E of 25 means "
                               "you pay 25 years of current profit.",
    "P/B (price to book)": "Price compared with the shareholders' money on the balance sheet. Used for banks.",
    "What the price assumes": "We work backwards from today's price to the yearly profit growth it needs (a "
                              "'reverse DCF'), then compare that with what the company actually delivered.",
    "Bear, base and bull": "A bad, a normal and a good future, each turned into a value per share with the "
                           "assumptions written out. They are ranges, not targets.",
    "Cost of capital": "The yearly return investors expect for the risk they take. This app uses 12%.",
    "Volatility": "How much the price usually swings in a year. Nifty 50 is often around 12–15%.",
    "Worst fall": "The largest drop from a high point to a later low during the period.",
    "Beta": "How much the share tends to move when the market moves. 1.0 moves with the market; 0.7 moves less.",
    "Nifty 50": "An index of 50 large Indian companies, used here as the yardstick for the market.",
    "Kill criteria": "Measurable conditions that would mean the reasons to own the share no longer hold.",
    "Promoter / pledge": "Promoters are the founders or controlling owners. A pledge means they borrowed against "
                         "their shares, which can force sales if the price falls.",
    "Altman Z''": "A formula that combines balance-sheet ratios to flag financial distress risk.",
    "Piotroski F-score": "Nine simple pass/fail tests of profit, cash, debt and efficiency. 7 or more is strong.",
    "Beneish M-score": "A formula that looks for patterns often seen when profits are overstated.",
    "Gross NPA": "Loans that have stopped being repaid, as a share of all loans. Lower is better.",
    "Capital adequacy": "A bank's own capital as a share of its risky loans. Regulators require a minimum.",
    "Net interest margin": "What a lender earns on loans minus what it pays on deposits, as a share of its assets.",
}
LENDER_TERMS = {"Gross NPA", "Capital adequacy", "Net interest margin", "P/B (price to book)"}
INDUSTRIAL_TERMS = {"Return on capital (ROCE)", "Operating margin", "Debt to equity", "Free cash flow",
                    "Altman Z''", "Piotroski F-score", "Beneish M-score"}


def _num(x) -> Optional[float]:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _div(a, b) -> Optional[float]:
    a, b = _num(a), _num(b)
    return a / b if a is not None and b not in (None, 0) else None


def _pct(x: Optional[float], d: int = 0) -> str:
    return "—" if x is None else f"{x * 100:.{d}f}%"


def _rs(x: Optional[float]) -> str:
    return "—" if x is None else f"₹{x:,.0f}"


def reports_dir() -> Path:
    return Path(os.environ.get("PIA_REPORTS_DIR") or DATA_DIR / "reports" / "stocks")


# --------------------------------------------------------------------------------------------- pieces
def _price_chart(symbol: str, today: date) -> dict:
    """One year of the share and Nifty 50, both starting at 100, so they share one axis."""
    from ..market import scan
    from .data import LocalEODProvider
    hist = LocalEODProvider(today=today).history(symbol)
    nifty = scan._index_closes()
    rows = [(d.isoformat(), c, nifty.get(d.isoformat())) for d, c, _ in hist if c]
    rows = [r for r in rows if r[2]][-250:]
    if len(rows) < 20:
        return {}
    s0, n0 = rows[0][1], rows[0][2]
    pick = rows[::5] + ([rows[-1]] if (len(rows) - 1) % 5 else [])
    pts = [{"d": d, "stock": round(c / s0 * 100, 2), "nifty": round(n / n0 * 100, 2), "close": c} for d, c, n in pick]
    sr, nr = rows[-1][1] / s0 - 1, rows[-1][2] / n0 - 1
    if sr > nr + 0.02:
        text = f"Over this period the share returned {_pct(sr)} against {_pct(nr)} for Nifty 50: it did better than the market."
    elif sr < nr - 0.02:
        text = f"Over this period the share returned {_pct(sr)} against {_pct(nr)} for Nifty 50: it lagged the market."
    else:
        text = f"Over this period the share returned {_pct(sr)}, close to Nifty 50's {_pct(nr)}."
    return {"points": pts, "stock_return": sr, "nifty_return": nr, "from": rows[0][0], "to": rows[-1][0],
            "text": text + " Past prices do not predict future prices."}


def _financials(f) -> dict:
    lender = f.template in ("bank", "nbfc", "insurance")
    years = []
    for r in f.annual:
        rev, pat, cfo, eq = (_num(r.get(k)) for k in ("revenue", "pat", "cfo", "equity"))
        years.append({"fy": r.get("fy"), "revenue": rev, "pat": pat, "cfo": None if lender else cfo,
                      "margin": _div(pat, rev), "roe": _div(pat, eq)})
    notes = []
    if lender:
        notes.append("For a lender, deposits and loans flow through operating cash, so 'profit vs cash' is not a "
                     "useful test. Loan quality (bad loans) and capital matter more; see the sector view.")
    good = [] if lender else [y for y in years if y["pat"] is not None and y["cfo"] is not None]
    if good:
        cash = sum(y["cfo"] for y in good[-3:])
        prof = sum(y["pat"] for y in good[-3:])
        if prof > 0:
            ratio = cash / prof
            notes.append(f"In the last {min(3, len(good))} years it reported {_rs(prof)} Cr of profit and received "
                         f"{_rs(cash)} Cr in cash from its operations ({ratio * 100:.0f}%). "
                         + ("Profits are backed by cash." if ratio >= 0.9 else
                            "Part of the profit has not turned into cash yet; worth watching." if ratio >= 0.7 else
                            "Much of the profit has not turned into cash. That is a warning sign."))
    m = [y["margin"] for y in years if y["margin"] is not None]
    if len(m) >= 2:
        diff = m[-1] - m[0]
        notes.append(f"Net profit was {_pct(m[-1])} of sales in the latest year, against {_pct(m[0])} in the first "
                     "year shown: " + ("margins improved." if diff > 0.01 else "margins shrank." if diff < -0.01
                                       else "margins held steady."))
    return {"years": years, "notes": notes, "lender": lender}


def _bottom_line(prof: dict) -> dict:
    rs = prof.get("research") or {}
    v = rs.get("verdict") if rs.get("status") == "researched" else "insufficient"
    tone, title, text = BOTTOM_LINE.get(v or "insufficient", BOTTOM_LINE["insufficient"])
    why = rs.get("why")
    if why and (rs.get("label") or "").strip().lower() == why.strip().lower():
        why = None
    return {"verdict": v or "insufficient", "label": rs.get("label") or "Not researched yet", "tone": tone,
            "title": title, "text": text, "why": why}


def _scorecard(prof: dict) -> list[dict]:
    rs, deep = prof.get("research") or {}, prof.get("deep") or {}
    src = dict(rs.get("scores") or {})
    if deep.get("forensic"):
        src.setdefault("forensic", deep["forensic"].get("score"))
    if deep.get("sector"):
        src.setdefault("sector", deep["sector"].get("score"))
    if deep.get("cash_flow_score") is not None:
        src.setdefault("cash_flow", deep.get("cash_flow_score"))
    out = []
    for key, label, plain in SCORE_PLAIN:
        s = _num(src.get(key))
        if s is None:
            continue
        tone = "good" if s >= 70 else "ok" if s >= 50 else "weak"
        out.append({"key": key, "label": label, "score": round(s), "tone": tone, "plain": plain,
                    "word": {"good": "Strong", "ok": "Average", "weak": "Weak"}[tone]})
    return out


def _one_minute(prof: dict, fin: dict, price: dict, scores: list[dict]) -> list[dict]:
    pts = {p["topic"]: p for p in prof.get("fundamental_points", [])}
    out = []
    for topic in ("Return on capital", "Sales growth", "Debt", "Cash vs profit"):
        if topic in pts:
            out.append({"tone": pts[topic]["tone"], "text": pts[topic]["text"]})
    for p in prof.get("deep_points", []):
        if p["topic"] == "What the price assumes":
            out.append({"tone": p["tone"], "text": p["text"]})
    if price:
        out.append({"tone": "info", "text": price["text"].split(" Past prices")[0]})
    weak = [s for s in scores if s["tone"] == "weak"]
    if weak:
        out.append({"tone": "weak", "text": "Weakest area: " + ", ".join(s["label"].lower() for s in weak) + "."})
    return out[:7]


def _valuation(prof: dict, f, m: dict) -> dict:
    deep, pr = prof.get("deep") or {}, (prof.get("price") or {}).get("close")
    out: dict = {"price": pr}
    rd = deep.get("reverse_dcf") or {}
    for p in prof.get("deep_points", []):
        if p["topic"] == "What the price assumes":
            out["assumes"] = p["text"]
            out["assumes_tone"] = p["tone"]
    if rd:
        out["implied_growth"], out["record_growth"] = rd.get("implied"), rd.get("actual")
    sc = deep.get("scenarios")
    if sc and sc.get("weighted") is not None:
        out["scenarios"] = {k: {"value": sc[k]["value"], "assumption": sc[k]["assumption"]}
                            for k in ("bear", "base", "bull")}
        out["weighted"] = sc["weighted"]
        if pr:
            gap = sc["weighted"] / pr - 1
            out["weighted_text"] = (
                f"Weighing the three cases (25% bad, 50% normal, 25% good) gives about {_rs(sc['weighted'])} a share, "
                f"{abs(gap) * 100:.0f}% {'above' if gap >= 0 else 'below'} today's price of {_rs(pr)}. "
                "This is a rough range from stated assumptions, not a target price.")
    eps = m.get("eps") if m else None
    if pr and eps and eps > 0:
        pe = pr / eps
        out["pe"] = pe
        sec = (f.valuation or {}).get("sector_median_pe") if f else None
        txt = f"At {_rs(pr)} you pay about {pe:.0f} years of last year's profit per share (P/E {pe:.1f})."
        if sec:
            out["sector_pe"] = sec
            txt += (f" Its industry typically trades at about {sec:.0f}, so it looks "
                    + ("cheaper than its industry." if pe < sec * 0.9 else "more expensive than its industry."
                       if pe > sec * 1.1 else "in line with its industry."))
        out["pe_text"] = txt
    return out


def _strengths_risks(prof: dict) -> tuple[list[dict], list[dict]]:
    strengths, risks = [], []
    for p in prof.get("fundamental_points", []) + prof.get("deep_points", []):
        if p["tone"] == "good":
            strengths.append({"text": p["text"], "source": "computed"})
        elif p["tone"] == "weak":
            risks.append({"text": p["text"], "source": "computed"})
    th = prof.get("thesis") or {}
    for t in (th.get("drivers") or [])[:4]:
        strengths.append({"text": str(t), "source": "ai"})
    for t in (th.get("invalidators") or [])[:4]:
        risks.append({"text": str(t), "source": "ai"})
    for c in prof.get("contradictions") or []:
        risks.append({"text": c if isinstance(c, str) else c.get("text", ""), "source": "computed"})
    for chk in ((prof.get("deep") or {}).get("forensic") or {}).get("checks", []):
        if chk.get("tone") == "weak":
            risks.append({"text": f"{chk['name']}: {chk['text']}", "source": "computed"})
    seen, uniq = set(), []
    for r in risks:
        if r["text"] and r["text"] not in seen:
            seen.add(r["text"]); uniq.append(r)
    return strengths[:8], uniq[:8]


def _watch(prof: dict) -> dict:
    kc = (prof.get("deep") or {}).get("kill_criteria") or {}
    items = [{"text": c.get("text"), "now": c.get("now"), "key": c.get("key"),
              "status": "breached" if c.get("breached") else ("holds" if c.get("now") is not None else "no data")}
             for c in kc.get("criteria", [])]
    status = kc.get("status")
    plain = {"intact": "All the conditions hold today.",
             "weakening": "One condition is already breached. Watch it closely.",
             "broken": "Two or more conditions are breached: the original case no longer holds."}.get(status, "")
    return {"status": status, "plain": plain, "items": items}


def _glossary(prof: dict, f) -> list[dict]:
    lender = bool(f and f.template in ("bank", "nbfc", "insurance"))
    has_deep = bool((prof.get("deep") or {}).get("forensic"))
    out = []
    for term, text in GLOSSARY.items():
        if term in LENDER_TERMS and not lender:
            continue
        if term in INDUSTRIAL_TERMS and lender:
            continue
        if term in ("Altman Z''", "Piotroski F-score", "Beneish M-score", "Kill criteria", "Bear, base and bull",
                    "What the price assumes", "Cost of capital") and not has_deep:
            continue
        out.append({"term": term, "text": text})
    return out


def _sources(f, prof: dict) -> dict:
    if not f:
        return {"method": "NSE end-of-day prices only", "items": [], "checked": False}
    prov = f.provenance or {}
    return {"method": prov.get("method") or ("Fictional demo data" if f.is_demo else "File on this computer"),
            "retrieved": prov.get("retrieved"), "checked": bool(prov.get("user_verified")),
            "ai": f.ai_unverified, "issues": list(prov.get("issues") or [])[:6],
            "items": [{"name": s.get("name"), "url": s.get("url")} for s in (f.sources or [])[:12]],
            "data_as_of": f.as_of.isoformat() if f.as_of else None}


# --------------------------------------------------------------------------------------------- changes
def _snapshot(rep: dict) -> dict:
    v = rep.get("valuation") or {}
    return {"date": rep["generated"], "price": (rep.get("price") or {}).get("close"),
            "price_date": (rep.get("price") or {}).get("date"), "verdict": rep["bottom_line"]["verdict"],
            "scores": {s["key"]: s["score"] for s in rep.get("scorecard", [])}, "weighted": v.get("weighted"),
            "watch": (rep.get("watch") or {}).get("status"), "data_as_of": (rep.get("sources") or {}).get("data_as_of")}


def _diff(prev: dict, cur: dict) -> list[str]:
    out = []
    if prev.get("data_as_of") != cur.get("data_as_of") and cur.get("data_as_of"):
        out.append(f"New company data was added (now as of {cur['data_as_of']}).")
    if prev.get("verdict") != cur.get("verdict"):
        out.append(f"The overall result changed from “{BOTTOM_LINE.get(prev.get('verdict'), ('', prev.get('verdict')))[1]}” "
                   f"to “{BOTTOM_LINE.get(cur.get('verdict'), ('', cur.get('verdict')))[1]}”.")
    names = {k: lbl for k, lbl, _ in SCORE_PLAIN}
    for k, s in (cur.get("scores") or {}).items():
        p = (prev.get("scores") or {}).get(k)
        if p is not None and abs(s - p) >= 5:
            out.append(f"{names.get(k, k)} score {'rose' if s > p else 'fell'} from {p} to {s}.")
    if prev.get("watch") != cur.get("watch") and cur.get("watch"):
        out.append(f"Kill criteria status is now “{cur['watch']}” (was “{prev.get('watch') or 'not checked'}”).")
    pw, cw = prev.get("weighted"), cur.get("weighted")
    if pw and cw and abs(cw / pw - 1) >= 0.05:
        out.append(f"The weighted value moved from {_rs(pw)} to {_rs(cw)} a share.")
    pp, cp = prev.get("price"), cur.get("price")
    if pp and cp and prev.get("price_date") != cur.get("price_date"):
        out.append(f"The price moved from {_rs(pp)} to {_rs(cp)} ({(cp / pp - 1) * 100:+.1f}%).")
    return out


def _changes(symbol: str, rep: dict, store_dir: Optional[Path]) -> dict:
    d = Path(store_dir) if store_dir else reports_dir()
    path = d / f"{symbol}.json"
    hist = []
    if path.exists():
        try:
            hist = json.loads(path.read_text()).get("snapshots", [])
        except (ValueError, OSError):
            hist = []
    cur = _snapshot(rep)
    prev = next((s for s in reversed(hist) if s.get("date", "") < cur["date"]), None)
    hist = [s for s in hist if s.get("date") != cur["date"]] + [cur]
    try:
        d.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"symbol": symbol, "snapshots": hist[-KEEP_SNAPSHOTS:]}, indent=1))
    except OSError:
        pass
    if not prev:
        return {"since": None, "items": [], "text": "This is the first report for this company on this computer. "
                                                   "Next time, this section lists what changed."}
    items = _diff(prev, cur)
    return {"since": prev["date"], "items": items,
            "text": "" if items else "Nothing important changed since the last report."}


# --------------------------------------------------------------------------------------------- main
def build_report(symbol: str, today: Optional[date] = None, store_dir: Optional[Path] = None) -> dict:
    """The full plain-language report. Rebuilt from the latest data on every call."""
    from .analysts import compute_metrics
    from .data import FundamentalsStore
    from .explain import stock_profile
    today = today or date.today()
    sym = symbol.upper()
    prof = stock_profile(sym, today)
    f = FundamentalsStore().get(sym)
    m = compute_metrics(f) if f else {}
    price = _price_chart(sym, today) if not prof.get("is_demo") else {}
    fin = _financials(f) if f else {"years": [], "notes": []}
    scores = _scorecard(prof)
    strengths, risks = _strengths_risks(prof)
    rep = {
        "version": REPORT_VERSION, "symbol": sym, "name": prof["name"], "industry": prof.get("industry"),
        "sector": f.sector if f else None, "tier": prof.get("tier"), "generated": today.isoformat(),
        "is_demo": prof.get("is_demo"), "researched": bool(f), "price": prof.get("price"),
        "bottom_line": _bottom_line(prof), "scorecard": scores, "price_chart": price,
        "price_points": prof.get("price_points", []), "financials": fin,
        "business_points": prof.get("fundamental_points", []), "deep_points": prof.get("deep_points", []),
        "valuation": _valuation(prof, f, m), "strengths": strengths, "risks": risks, "watch": _watch(prof),
        "peers": prof.get("peers", []), "sector_view": (prof.get("deep") or {}).get("sector"),
        "forensic": (prof.get("deep") or {}).get("forensic"), "glossary": _glossary(prof, f),
        "sources": _sources(f, prof),
    }
    rep["one_minute"] = _one_minute(prof, fin, price, scores)
    if not f:
        rep["one_minute"] = [{"tone": "info", "text": "No company figures are on file yet, so the business itself "
                                                       "cannot be judged. Research it with AI or import a "
                                                       "Screener.in file, and this report fills in."}] + rep["one_minute"]
    rep["changes"] = _changes(sym, rep, store_dir) if not prof.get("is_demo") else {"since": None, "items": [], "text": ""}
    rep["updates"] = ("This report is rebuilt from the latest data every time you open it: after each market sync, "
                      "new AI research or a Screener.in import.")
    return rep
