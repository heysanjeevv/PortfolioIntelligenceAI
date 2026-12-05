"""Tiny background job runner for slow AI tasks (research can take a few minutes)."""
from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pia-ai")
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


def submit(kind: str, label: str, fn: Callable, *args, **kwargs) -> str:
    jid = uuid.uuid4().hex[:10]
    with _lock:
        _jobs[jid] = {"id": jid, "kind": kind, "label": label, "status": "queued", "created": time.time(),
                      "result": None, "error": None}

    def work():
        _jobs[jid]["status"] = "running"
        try:
            _jobs[jid]["result"] = fn(*args, **kwargs)
            _jobs[jid]["status"] = "done"
        except Exception as exc:  # noqa: BLE001 - reported to the user
            _jobs[jid]["error"] = str(exc)[:500]
            _jobs[jid]["status"] = "failed"
        _jobs[jid]["finished"] = time.time()

    _pool.submit(work)
    return jid


def get(jid: str) -> dict | None:
    return _jobs.get(jid)


def recent(n: int = 30) -> list[dict]:
    return sorted(_jobs.values(), key=lambda j: -j["created"])[:n]
