"""Runs the agent team on their cadences while the app is open (and on demand)."""
from __future__ import annotations

import threading
import time
from typing import Optional

from ..ai.claude_code import find_cli
from . import store
from .team import AGENTS, RUNNERS

ORDER = ["market", "results", "news", "annual_report", "funds", "fundamentals", "coverage", "thesis", "chief"]
_running: set[str] = set()
_lock = threading.Lock()


def agent_status() -> list[dict]:
    rs, st = store.runs(), store.settings()
    ai_ok = find_cli() is not None
    out = []
    for key in ORDER:
        a, r = AGENTS[key], rs.get(key, {})
        last = r.get("last_end") or r.get("last_start")
        nxt = (last + a["every"].total_seconds()) if last else None
        out.append({"key": key, "title": a["title"], "job": a["job"], "ai": a["ai"],
                    "every_hours": round(a["every"].total_seconds() / 3600, 1),
                    "enabled": st["agents"].get(key, True), "status": "running" if key in _running else r.get("status", "never run"),
                    "last_run": last, "next_due": nxt, "error": r.get("error"), "summary": r.get("summary"),
                    "available": (ai_ok or not a["ai"]), "needs_portfolio": a.get("needs_portfolio", True)})
    return out


def run_agent(key: str, ctx: Optional[dict] = None) -> dict:
    with _lock:
        if key in _running:
            return {"started": False, "reason": "already running"}
        _running.add(key)
    start = time.time()
    store.record_run(key, "running", start)
    try:
        res = RUNNERS[key](ctx or {})
        store.record_run(key, "ok", start, summary=res)
        return {"started": True, "result": res}
    except Exception as exc:  # noqa: BLE001 - reported on the Monitor page
        store.record_run(key, "failed", start, error=str(exc)[:500])
        return {"started": True, "error": str(exc)}
    finally:
        _running.discard(key)


def run_async(key: str) -> dict:
    if key not in RUNNERS:
        return {"started": False, "reason": "unknown agent"}
    if key in _running:
        return {"started": False, "reason": "already running"}
    threading.Thread(target=run_agent, args=(key,), daemon=True, name=f"agent-{key}").start()
    return {"started": True}


def due_agents(now: Optional[float] = None) -> list[str]:
    now = now or time.time()
    st = store.settings()
    if not st.get("enabled"):
        return []
    has_pf = store.load_portfolio() is not None
    ai_ok = find_cli() is not None
    out = []
    for a in agent_status():
        if not a["enabled"] or a["status"] == "running" or (a["ai"] and not ai_ok):
            continue
        if a["needs_portfolio"] and a["key"] != "market" and not has_pf:
            continue
        if a["key"] == "coverage" and not st.get("coverage_per_day"):
            continue
        if a["next_due"] is None or a["next_due"] <= now:
            out.append(a["key"])
    return out


def loop(interval: int = 300) -> None:
    while True:
        try:
            for key in due_agents():
                run_agent(key)      # sequential: keeps Claude usage and load modest
        except Exception:  # noqa: BLE001 - keep the loop alive
            pass
        time.sleep(interval)
