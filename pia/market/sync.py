"""Real market data from free, official, public sources.

Sources (no API key, no account, no user data sent):
- NSE Bhavcopy (UDiFF CM file), published after market close each trading day:
  https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip
- NSE index closing values (Nifty 50, Bank, VIX, ... with index P/E, P/B):
  https://nsearchives.nseindia.com/content/indices/ind_close_all_DDMMYYYY.csv
- AMFI daily NAV of every mutual fund scheme:
  https://portal.amfiindia.com/spages/NAVAll.txt

These are end-of-day files. Live intraday quotes are not available from a free
official source (NSE's website API blocks automated clients, and this app does
not work around that); a broker market-data API would be needed.

Only bulk files are downloaded, so nothing about the user's holdings leaves
the machine.
"""
from __future__ import annotations

import csv
import io
import json
import os
import threading
import time
import urllib.error
import urllib.request
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional

from ..research.data import MARKET_DIR
USER_AGENT = "PortfolioIntelligenceAI/4.0 (personal research tool)"
BHAV_URL = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip"
INDEX_URL = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{dmy}.csv"
AMFI_URL = "https://portal.amfiindia.com/spages/NAVAll.txt"
HISTORY_SESSIONS = int(os.getenv("PIA_MARKET_HISTORY_SESSIONS", "250"))
EQUITY_SERIES = {"EQ", "BE", "BZ", "SM", "ST", "GB"}
KEY_INDICES = ("Nifty 50", "Nifty Bank", "Nifty Next 50", "Nifty Midcap 150", "Nifty Smallcap 250",
               "Nifty IT", "India VIX")
EOD_FIELDS = ["symbol", "trade_date", "open", "high", "low", "close", "prev_close", "volume", "turnover_inr"]
INDEX_FIELDS = ["index", "trade_date", "open", "high", "low", "close", "change", "change_pct", "pe", "pb", "div_yield"]
NAV_FIELDS = ["scheme_code", "isin_growth", "isin_reinvest", "scheme", "plan", "option", "nav", "nav_date", "amc", "category"]

Fetcher = Callable[[str], Optional[bytes]]


def http_get(url: str, timeout: float = 30) -> Optional[bytes]:
    """GET a public file. Returns None for 404 (holiday / not yet published)."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def _f(x: str) -> Optional[float]:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ parsers

def parse_bhavcopy(raw: bytes) -> tuple[list[dict], list[dict]]:
    """UDiFF CM bhavcopy (zip or csv bytes) -> (eod rows, symbol rows)."""
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            raw = z.read(z.namelist()[0])
    eod, syms = [], []
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8", "replace"))):
        if r.get("SctySrs") not in EQUITY_SERIES or not r.get("TckrSymb"):
            continue
        close = _f(r.get("ClsPric"))
        if close is None:
            continue
        eod.append({"symbol": r["TckrSymb"].upper(), "trade_date": r["TradDt"], "open": _f(r.get("OpnPric")),
                    "high": _f(r.get("HghPric")), "low": _f(r.get("LwPric")), "close": close,
                    "prev_close": _f(r.get("PrvsClsgPric")), "volume": _f(r.get("TtlTradgVol")) or 0,
                    "turnover_inr": _f(r.get("TtlTrfVal")) or 0})
        syms.append({"symbol": r["TckrSymb"].upper(), "name": r.get("FinInstrmNm", ""), "isin": r.get("ISIN", ""),
                     "exchange": "NSE", "series": r["SctySrs"], "industry": ""})
    return eod, syms


def parse_indices(raw: bytes) -> list[dict]:
    out = []
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8", "replace"))):
        try:
            d = datetime.strptime(r["Index Date"], "%d-%m-%Y").date().isoformat()
        except (KeyError, ValueError):
            continue
        out.append({"index": r["Index Name"].strip(), "trade_date": d, "open": _f(r.get("Open Index Value")),
                    "high": _f(r.get("High Index Value")), "low": _f(r.get("Low Index Value")),
                    "close": _f(r.get("Closing Index Value")), "change": _f(r.get("Points Change")),
                    "change_pct": _f(r.get("Change(%)")), "pe": _f(r.get("P/E")), "pb": _f(r.get("P/B")),
                    "div_yield": _f(r.get("Div Yield"))})
    return out


def parse_amfi(raw: bytes) -> list[dict]:
    """AMFI NAVAll.txt -> rows. Section headers give category and AMC."""
    out, category, amc = [], "", ""
    for line in raw.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line or line.startswith("Scheme Code"):
            continue
        parts = line.split(";")
        if len(parts) < 6:
            if "Schemes" in line and "(" in line:
                category = line[line.index("(") + 1:].rstrip(")").strip()
            else:
                amc = line
            continue
        if len(parts) == 6:          # older layout: code;isin1;isin2;name;nav;date
            code, i1, i2, name, nav, d = parts
            plan, option = "", ""
        else:
            code, i1, i2, name, plan, option, nav, d = parts[:8]
        navf = _f(nav)
        try:
            nd = datetime.strptime(d.strip(), "%d-%b-%Y").date().isoformat()
        except ValueError:
            continue
        if navf is None:
            continue
        out.append({"scheme_code": code.strip(), "isin_growth": i1.strip() if i1.strip() != "-" else "",
                    "isin_reinvest": i2.strip() if i2.strip() != "-" else "", "scheme": name.strip(),
                    "plan": plan.strip(), "option": option.strip(), "nav": navf, "nav_date": nd,
                    "amc": amc, "category": category})
    return out


# ------------------------------------------------------------------ storage

def _read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open() as f:
        return list(csv.DictReader(f))


def _write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


class MarketStore:
    def __init__(self, directory: Optional[Path] = None):
        self.dir = Path(directory or MARKET_DIR)
        self.eod_path = self.dir / "nse_eod_prices.csv"
        self.sym_path = self.dir / "nse_bhav_symbols.csv"
        self.idx_path = self.dir / "nse_indices.csv"
        self.nav_path = self.dir / "amfi_nav.csv"
        self.state_path = self.dir / "state.json"
        self.latest_path = self.dir / "latest_session.csv"
        self.corp_path = self.dir / "corporate_actions.csv"

    def state(self) -> dict:
        if self.state_path.exists():
            return json.loads(self.state_path.read_text())
        return {}

    def save_state(self, **kw) -> dict:
        s = {**self.state(), **kw}
        self.dir.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(s, indent=1, default=str))
        return s

    def sessions(self) -> list[str]:
        return sorted(self.state().get("sessions", []))

    def merge_eod(self, rows: list[dict]) -> None:
        if not rows:
            return
        days = {r["trade_date"] for r in rows}
        keep = [r for r in _read_csv(self.eod_path) if r["trade_date"] not in days]
        allrows = keep + rows
        sessions = sorted({r["trade_date"] for r in allrows})[-HISTORY_SESSIONS:]
        cutoff = sessions[0] if sessions else ""
        allrows = [r for r in allrows if r["trade_date"] >= cutoff]
        allrows.sort(key=lambda r: (r["symbol"], r["trade_date"]))
        _write_csv(self.eod_path, EOD_FIELDS, allrows)
        last = sessions[-1] if sessions else None
        _write_csv(self.latest_path, EOD_FIELDS, [r for r in allrows if r["trade_date"] == last])
        from . import corporate
        corporate.write(self.corp_path, corporate.detect(allrows))
        self.save_state(sessions=sessions)

    def merge_indices(self, rows: list[dict]) -> None:
        if not rows:
            return
        days = {r["trade_date"] for r in rows}
        keep = [r for r in _read_csv(self.idx_path) if r["trade_date"] not in days]
        allrows = sorted(keep + rows, key=lambda r: (r["index"], r["trade_date"]))
        _write_csv(self.idx_path, INDEX_FIELDS, allrows)

    def write_symbols(self, rows: list[dict]) -> None:
        if rows:
            _write_csv(self.sym_path, ["symbol", "name", "isin", "exchange", "series", "industry"], rows)

    def write_nav(self, rows: list[dict]) -> None:
        if rows:
            _write_csv(self.nav_path, NAV_FIELDS, rows)

    # -- reads
    def indices(self, names: tuple[str, ...] = KEY_INDICES) -> list[dict]:
        rows = _read_csv(self.idx_path)
        out = []
        for n in names:
            hist = [r for r in rows if r["index"].lower() == n.lower()]
            if not hist:
                continue
            last = hist[-1]
            out.append({"index": last["index"], "trade_date": last["trade_date"], "close": _f(last["close"]),
                        "change": _f(last["change"]), "change_pct": _f(last["change_pct"]), "pe": _f(last["pe"]),
                        "pb": _f(last["pb"]), "spark": [_f(r["close"]) for r in hist[-30:]]})
        return out

    def movers(self, n: int = 5, min_turnover: float = 5e8) -> dict:
        """Top gainers/losers on the latest session among liquid stocks (turnover >= Rs 50 cr)."""
        rows = _read_csv(self.latest_path)
        if not rows:
            return {"gainers": [], "losers": [], "trade_date": None}
        last = max(r["trade_date"] for r in rows)
        day = []
        for r in rows:
            if r["trade_date"] != last:
                continue
            c, p, t = _f(r["close"]), _f(r["prev_close"]), _f(r["turnover_inr"]) or 0
            if c and p and t >= min_turnover:
                day.append({"symbol": r["symbol"], "close": c, "change_pct": round((c / p - 1) * 100, 2),
                            "turnover_cr": round(t / 1e7, 1)})
        day.sort(key=lambda x: x["change_pct"])
        return {"trade_date": last, "gainers": day[::-1][:n], "losers": day[:n],
                "advances": sum(1 for x in day if x["change_pct"] > 0),
                "declines": sum(1 for x in day if x["change_pct"] < 0)}


# ------------------------------------------------------------------ sync

def _ist_today() -> date:
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date()


class MarketSync:
    """Downloads missing sessions newest-first, then AMFI NAVs. Thread-safe, resumable."""

    def __init__(self, store: Optional[MarketStore] = None, fetch: Fetcher = http_get,
                 delay: float = 0.3, today: Optional[date] = None):
        self.store = store or MarketStore()
        self.fetch = fetch
        self.delay = delay
        self.today = today
        self.lock = threading.Lock()
        self.progress = {"running": False, "done": 0, "target": 0, "message": "idle"}

    def status(self) -> dict:
        s = self.store.state()
        sessions = s.get("sessions", [])
        last = sessions[-1] if sessions else None
        today = self.today or _ist_today()
        age = (today - date.fromisoformat(last)).days if last else None
        return {"last_session": last, "sessions": len(sessions), "nav_date": s.get("nav_date"),
                "last_sync": s.get("last_sync"), "last_error": s.get("last_error"),
                "fresh": age is not None and age <= 4, "age_days": age, "progress": dict(self.progress),
                "sources": ["NSE Bhavcopy (end of day)", "NSE index closes", "AMFI daily NAV"],
                "intraday": "not available: needs a broker market-data API (not configured)"}

    def run(self, sessions: Optional[int] = None, max_lookback_days: int = 420, include_nav: bool = True) -> dict:
        if not self.lock.acquire(blocking=False):
            return {"started": False, "reason": "sync already running"}
        try:
            return self._run(sessions or HISTORY_SESSIONS, max_lookback_days, include_nav)
        finally:
            self.progress["running"] = False
            self.lock.release()

    def _run(self, want: int, lookback: int, include_nav: bool) -> dict:
        state = self.store.state()
        have = set(self.store.sessions())
        closed = set(state.get("closed_days", []))      # holidays seen as 404 more than 2 days later
        today = self.today or _ist_today()
        p = self.progress
        p.update(running=True, done=0, target=want, message="Downloading NSE sessions")
        fetched, errors, latest_syms = [], [], None
        d, misses = today, 0
        batch_eod, batch_idx = [], []
        found = len([x for x in have if x >= (today - timedelta(days=lookback)).isoformat()])
        p["done"] = min(found, want)
        while (today - d).days <= lookback and p["done"] < want:
            iso = d.isoformat()
            if iso not in have and iso not in closed:
                failed = False
                try:
                    raw = self.fetch(BHAV_URL.format(ymd=d.strftime("%Y%m%d")))
                except Exception as e:  # noqa: BLE001 - network failures are reported, not fatal
                    errors.append(f"{iso}: {e}")
                    raw, failed = None, True
                    if len(errors) >= 5:
                        break
                if raw:
                    eod, syms = parse_bhavcopy(raw)
                    batch_eod += eod
                    if latest_syms is None:
                        latest_syms = syms
                    try:
                        ir = self.fetch(INDEX_URL.format(dmy=d.strftime("%d%m%Y")))
                        batch_idx += parse_indices(ir) if ir else []
                    except Exception as e:  # noqa: BLE001
                        errors.append(f"index {iso}: {e}")
                    fetched.append(iso)
                    p["done"] += 1
                    p["message"] = f"Downloaded {iso}"
                    if len(batch_eod) > 60000:     # flush every ~20 sessions
                        self.store.merge_eod(batch_eod)
                        self.store.merge_indices(batch_idx)
                        batch_eod, batch_idx = [], []
                elif not failed and (today - d).days > 2:
                    closed.add(iso)             # market holiday: do not ask again
                if self.delay:
                    time.sleep(self.delay)
            d -= timedelta(days=1)
        self.store.merge_eod(batch_eod)
        self.store.merge_indices(batch_idx)
        if latest_syms:
            self.store.write_symbols(latest_syms)
        nav_date = self.store.state().get("nav_date")
        last_nav_try = state.get("nav_checked")
        recent = last_nav_try and (datetime.now() - datetime.fromisoformat(last_nav_try)).total_seconds() < 3 * 3600
        if include_nav and not (recent and nav_date == today.isoformat()) and not (recent and fetched == [] and nav_date):
            p["message"] = "Downloading AMFI NAVs"
            try:
                raw = self.fetch(AMFI_URL)
                rows = parse_amfi(raw) if raw else []
                if rows:
                    self.store.write_nav(rows)
                    from collections import Counter
                    nav_date = Counter(r["nav_date"] for r in rows).most_common(1)[0][0]
            except Exception as e:  # noqa: BLE001
                errors.append(f"amfi: {e}")
        members_checked, members_tried = state.get("members_checked"), state.get("members_tried")
        tried_recently = members_tried and (datetime.now() - datetime.fromisoformat(members_tried)).total_seconds() < 86400
        due = not members_checked or (datetime.now() - datetime.fromisoformat(members_checked)).days >= 7 \
            or not (self.store.dir / "index_members.csv").exists()
        if due and not tried_recently:
            members_tried = datetime.now().isoformat(timespec="seconds")
            p["message"] = "Downloading Nifty 50/100/500 lists"
            from . import members as mem
            res = mem.download(self.fetch, self.store.dir)
            errors += [f"index list {e}" for e in res["errors"]]
            if res["counts"].get("nifty500"):
                members_checked = datetime.now().isoformat(timespec="seconds")
        extra = {"members_checked": members_checked, "members_tried": members_tried}
        self.store.save_state(**extra, last_sync=datetime.now().isoformat(timespec="seconds"), nav_date=nav_date,
                              closed_days=sorted(closed)[-600:],
                              nav_checked=(datetime.now().isoformat(timespec="seconds") if include_nav
                                           else state.get("nav_checked")),
                              last_error=errors[-1] if errors else None)
        invalidate_caches()
        p["message"] = "Up to date" if not errors else f"Finished with {len(errors)} error(s)"
        return {"started": True, "fetched_sessions": sorted(fetched), "errors": errors, **self.status()}


def invalidate_caches() -> None:
    from ..extraction import validate
    from ..research import data
    data._load_eod.cache_clear()
    validate.symbol_master.cache_clear()
    validate._name_index.cache_clear()
    from . import nav
    nav.nav_index.cache_clear()
    from . import members
    members.members.cache_clear()
    try:
        from . import scan
        scan.clear()
    except ImportError:
        pass
