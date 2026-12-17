"""Per-question diagnostics for the V4 pipeline (backend/logs/diagnostics.jsonl).

For every freshly answered question one JSON line records what happened at each stage, so a weak answer can be
traced to its cause: the generated queries, every retrieved passage with its score and whether it was kept or
removed (and why), the claims the model wrote, which quotes passed or failed the verbatim check, the entailment
verdicts, the claim-to-source mapping, and the timings. Tokens per step are in usage.jsonl.

* On by default; V4_DIAG=off disables it. It never stores keys, passwords or the .env contents.
* It only observes: nothing here changes what is retrieved, written or shown.
* Cached answers are not re-recorded (nothing ran).
Read the latest entry with:  python scripts/show_diagnostics.py
"""
import json
import logging
import threading
import time
from contextvars import ContextVar
from pathlib import Path

log = logging.getLogger("researchos.diag")
BASE = Path(__file__).resolve().parents[1]
LOG_PATH = BASE / "logs" / "diagnostics.jsonl"     # tests redirect this
_lock = threading.Lock()
_cur: ContextVar = ContextVar("v4_diag", default=None)
MAX_BYTES = 50_000_000                              # stop appending past ~50 MB (a few thousand questions)


def enabled(cfg):
    return str(cfg.get("V4_DIAG") or "on").strip().lower() not in ("off", "0", "false", "no")


def start(cfg):
    """Begin collecting for this request; returns the dict (or None when disabled)."""
    d = {"t0": time.time(), "timings": {}} if enabled(cfg) else None
    _cur.set(d)
    return d


def get():
    return _cur.get()


def put(**kv):
    d = _cur.get()
    if d is not None:
        d.update(kv)


def timing(name, seconds):
    d = _cur.get()
    if d is not None:
        d["timings"][name] = round(seconds, 2)


def finish(extra=None):
    """Write the collected entry (if any) and clear it. Never raises."""
    d = _cur.get()
    _cur.set(None)
    if not d or len(d) <= 2:          # nothing recorded (cache hit, budget refusal)
        return
    d["timings"]["total"] = round(time.time() - d.pop("t0"), 2)
    entry = dict(extra or {}, ts=time.strftime("%Y-%m-%d %H:%M:%S"), **d)
    try:
        with _lock:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            if LOG_PATH.exists() and LOG_PATH.stat().st_size > MAX_BYTES:
                return
            with LOG_PATH.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
    except OSError:
        log.warning("could not write diagnostics log")
