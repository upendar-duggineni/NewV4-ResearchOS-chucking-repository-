"""Token/latency logging, a daily token budget, and a persistent answer cache for the V4 pipeline.

* Every model call records its tokens (input, output, hidden thinking) into the current request's tracker.
* Each answered question appends one line to backend/logs/usage.jsonl (also when it fails part-way, so wasted
  tokens are visible).
* V4_DAILY_TOKEN_LIMIT (0 = off) refuses new, uncached questions once today's total is reached.
* Answers are cached on disk (backend/cache/answers.json): an identical question costs 0 tokens, even after a
  restart. V4_CACHE=off disables it; V4_CACHE_MAX (default 500) bounds it.
Nothing here changes what the model reads or writes.
"""
import json
import logging
import os
import threading
import time
from collections import OrderedDict
from contextvars import ContextVar
from datetime import date
from pathlib import Path

log = logging.getLogger("researchos.usage")
BASE = Path(__file__).resolve().parents[1]
LOG_PATH = BASE / "logs" / "usage.jsonl"
CACHE_PATH = BASE / "cache" / "answers.json"
_lock = threading.RLock()
_track: ContextVar = ContextVar("v4_usage_tracker", default=None)


class BudgetExceeded(Exception):
    """Raised when today's token total has reached V4_DAILY_TOKEN_LIMIT."""


# ------------------------------------------------------------------ per-request tracker
def start():
    t = {"calls": [], "t0": time.time()}
    _track.set(t)
    return t


def record(step, tokens_in, tokens_out, tokens_think, seconds):
    t = _track.get()
    if t is not None:
        t["calls"].append({"step": step or "other", "input": int(tokens_in or 0), "output": int(tokens_out or 0),
                           "thinking": int(tokens_think or 0), "seconds": round(seconds, 1)})


def finish(t, cached=False):
    calls = t["calls"] if t else []
    i = sum(c["input"] for c in calls)
    o = sum(c["output"] for c in calls)
    k = sum(c["thinking"] for c in calls)
    info = {"total_tokens": i + o + k, "input_tokens": i, "output_tokens": o, "thinking_tokens": k,
            "model_calls": len(calls), "seconds": round(time.time() - t["t0"], 1) if t else 0.0,
            "cached": bool(cached), "steps": calls}
    _track.set(None)
    return info


# ------------------------------------------------------------------ usage log and daily budget
_day = {"date": None, "tokens": 0, "answers": 0}


def _load_day():
    today = date.today().isoformat()
    if _day["date"] == today:
        return
    _day.update(date=today, tokens=0, answers=0)
    try:
        for line in LOG_PATH.read_text(encoding="utf-8").splitlines():
            e = json.loads(line)
            if e.get("date") == today:
                _day["tokens"] += e.get("total_tokens", 0)
                _day["answers"] += 1
    except (OSError, ValueError):
        pass


def write_log(entry):
    with _lock:
        _load_day()
        entry = dict(entry, date=date.today().isoformat(), ts=time.strftime("%Y-%m-%d %H:%M:%S"))
        _day["tokens"] += entry.get("total_tokens", 0)
        _day["answers"] += 1
        try:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with LOG_PATH.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            log.warning("could not write usage log")


def daily_limit(cfg):
    try:
        return max(0, int(cfg.get("V4_DAILY_TOKEN_LIMIT") or 0))
    except (TypeError, ValueError):
        return 0


def check_budget(cfg):
    limit = daily_limit(cfg)
    if not limit:
        return
    with _lock:
        _load_day()
        used = _day["tokens"]
    if used >= limit:
        raise BudgetExceeded(f"Daily token limit reached ({used:,} of {limit:,} tokens used today). "
                             "Cached answers still work. Try again tomorrow or raise V4_DAILY_TOKEN_LIMIT in backend/.env.")
    if used >= 0.8 * limit:
        log.warning("daily token usage at %d%% of the limit", int(100 * used / limit))


def summary_today(cfg):
    with _lock:
        _load_day()
        used, n = _day["tokens"], _day["answers"]
    limit = daily_limit(cfg)
    return {"date": _day["date"], "tokens_used": used, "answers_logged": n, "daily_limit": limit or None,
            "percent_of_limit": round(100 * used / limit, 1) if limit else None,
            "average_tokens_per_answer": round(used / n) if n else None, "log_file": str(LOG_PATH)}


# ------------------------------------------------------------------ persistent answer cache
class AnswerCache:
    """Key -> answer result, kept in memory and mirrored to a JSON file (oldest entries evicted first)."""

    def __init__(self):
        self._data = None

    def _load(self):
        if self._data is None:
            self._data = OrderedDict()
            try:
                self._data.update(json.loads(CACHE_PATH.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
        return self._data

    @staticmethod
    def enabled(cfg):
        return (cfg.get("V4_CACHE") or "on").strip().lower() not in ("off", "0", "false", "no")

    @staticmethod
    def max_entries(cfg):
        try:
            return max(1, int(cfg.get("V4_CACHE_MAX") or 500))
        except (TypeError, ValueError):
            return 500

    def get(self, key):
        with _lock:
            v = self._load().get(key)
            return json.loads(json.dumps(v)) if v is not None else None

    def put(self, key, result, cfg):
        clean = {k: v for k, v in result.items() if k not in ("usage", "cached")}
        with _lock:
            data = self._load()
            data.pop(key, None)
            data[key] = clean
            while len(data) > self.max_entries(cfg):
                data.popitem(last=False)
            try:
                CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
                tmp = CACHE_PATH.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, CACHE_PATH)
            except OSError:
                log.warning("could not write answer cache")

    def clear(self):
        with _lock:
            n = len(self._load())
            self._data = OrderedDict()
            try:
                CACHE_PATH.unlink()
            except OSError:
                pass
            return n

    def __len__(self):
        with _lock:
            return len(self._load())


CACHE = AnswerCache()
