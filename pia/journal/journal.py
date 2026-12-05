"""Decision journal, monitoring and accountability.

Records every report and proposal with the price at the time. The user marks
each proposal approved / rejected / deferred: that records a decision, it
never places an order. Later, ``accountability`` compares what happened to the
price after each proposal, and ``monitor`` re-runs research to flag changes.
"""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Optional

from ..research.data import DATA_DIR

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (id TEXT PRIMARY KEY, user TEXT, created REAL, kind TEXT, summary TEXT);
CREATE TABLE IF NOT EXISTS proposals (
  id TEXT PRIMARY KEY, report_id TEXT, user TEXT, symbol TEXT, classification TEXT, quantity TEXT,
  price REAL, research TEXT, status TEXT DEFAULT 'proposed', note TEXT, decided REAL, created REAL);
CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, user TEXT, event TEXT, detail TEXT);
"""
STATUSES = {"proposed", "approved", "rejected", "deferred"}


class Journal:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path or DATA_DIR / "journal.db")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._c() as c:
            c.executescript(SCHEMA)

    def _c(self):
        return sqlite3.connect(self.path)

    def log(self, user: str, event: str, detail: dict) -> None:
        with self._c() as c:
            c.execute("INSERT INTO audit_log (ts,user,event,detail) VALUES (?,?,?,?)",
                      (time.time(), user, event, json.dumps(detail, default=str)))

    def record_report(self, user: str, report: dict, kind: str = "doctor") -> str:
        rid = uuid.uuid4().hex
        now = time.time()
        prices = {p["symbol"]: p["price"] for p in report.get("positions", [])}
        research = {p["symbol"]: (p.get("research") or {}).get("scores") for p in report.get("positions", [])}
        with self._c() as c:
            c.execute("INSERT INTO reports VALUES (?,?,?,?,?)",
                      (rid, user, now, kind, json.dumps(report.get("summary", {}), default=str)))
            for a in report.get("actions", []):
                c.execute("INSERT INTO proposals (id,report_id,user,symbol,classification,quantity,price,research,"
                          "created) VALUES (?,?,?,?,?,?,?,?,?)",
                          (uuid.uuid4().hex, rid, user, a["symbol"], a["classification"],
                           json.dumps(a.get("quantity")), prices.get(a["symbol"]),
                           json.dumps(research.get(a["symbol"])), now))
        self.log(user, "report_recorded", {"report_id": rid, "kind": kind})
        return rid

    def proposals(self, user: str, report_id: Optional[str] = None) -> list[dict]:
        q = "SELECT id,report_id,symbol,classification,quantity,price,status,note,decided,created FROM proposals WHERE user=?"
        args: list = [user]
        if report_id:
            q += " AND report_id=?"
            args.append(report_id)
        with self._c() as c:
            rows = c.execute(q + " ORDER BY created", args).fetchall()
        keys = ["id", "report_id", "symbol", "classification", "quantity", "price", "status", "note", "decided", "created"]
        out = [dict(zip(keys, r)) for r in rows]
        for o in out:
            o["quantity"] = json.loads(o["quantity"]) if o["quantity"] else None
        return out

    def decide(self, user: str, proposal_id: str, status: str, note: str = "") -> None:
        if status not in STATUSES:
            raise ValueError("status must be one of " + ", ".join(sorted(STATUSES)))
        with self._c() as c:
            n = c.execute("UPDATE proposals SET status=?, note=?, decided=? WHERE id=? AND user=?",
                          (status, note, time.time(), proposal_id, user)).rowcount
        if not n:
            raise KeyError("proposal not found")
        self.log(user, "proposal_decision", {"proposal": proposal_id, "status": status,
                                             "note": "recorded only; no order placed"})

    def accountability(self, user: str, current_prices: dict[str, float]) -> dict:
        """How did each class of proposal play out since it was made (price only, before costs/tax)."""
        stats: dict[str, dict] = {}
        rows = []
        for p in self.proposals(user):
            now = current_prices.get(p["symbol"])
            if not p["price"] or not now:
                continue
            chg = now / p["price"] - 1
            # an exit/trim "worked" if the price then fell; an add/hold if it rose
            sell_side = p["classification"].startswith(("FULL EXIT", "PARTIAL EXIT"))
            good = chg < 0 if sell_side else chg > 0
            s = stats.setdefault(p["classification"], {"count": 0, "favourable": 0, "avg_change": 0.0})
            s["count"] += 1
            s["favourable"] += int(good)
            s["avg_change"] += chg
            rows.append({"symbol": p["symbol"], "classification": p["classification"], "status": p["status"],
                         "price_then": p["price"], "price_now": now, "change": round(chg, 4), "favourable": good})
        for s in stats.values():
            s["avg_change"] = round(s["avg_change"] / s["count"], 4)
            s["hit_rate"] = round(s["favourable"] / s["count"], 3)
        return {"by_classification": stats, "rows": rows,
                "note": "Price-only check over the elapsed period; short periods say little about decision quality."}


def monitor(previous_report: dict, current_report: dict) -> list[dict]:
    """Alerts when a holding's research or action changed between two reports."""
    prev = {p["symbol"]: p for p in previous_report.get("positions", [])}
    prev_act = {a["symbol"]: a["classification"] for a in previous_report.get("actions", [])}
    alerts = []
    for p in current_report.get("positions", []):
        s = p["symbol"]
        old = prev.get(s)
        if not old or not p.get("research") or not old.get("research"):
            continue
        r0, r1 = old["research"], p["research"]
        if r0["thesis_health"] != r1["thesis_health"]:
            alerts.append({"symbol": s, "type": "thesis", "from": r0["thesis_health"], "to": r1["thesis_health"]})
        for k in ("fundamental", "governance", "valuation"):
            a, b = (r0["scores"].get(k), r1["scores"].get(k))
            if a is not None and b is not None and abs(b - a) >= 15:
                alerts.append({"symbol": s, "type": f"{k}_score", "from": a, "to": b})
    for a in current_report.get("actions", []):
        if prev_act.get(a["symbol"]) and prev_act[a["symbol"]] != a["classification"]:
            alerts.append({"symbol": a["symbol"], "type": "action", "from": prev_act[a["symbol"]],
                           "to": a["classification"]})
    return alerts
