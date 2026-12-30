# features/metrics.py - numbers read from the game, for income projections
"""Record game numbers the workflows read (gems, bomb charge counts, pickaxe
and contract levels). Every value is logged as `[METRIC] key=value`, appended
to temp/metrics.csv (timestamp, key, value) for later analysis, and kept as
the latest value per key (temp/metrics_latest.json) so the run summary at a
prestige can include it.

Readers live in core/digit_reader.py; the workflow step `read_metrics`
(features/workflows.py) decides what to read on which page.
"""
import csv
import json
import threading
import time

import config.settings as s
from config.json_store import atomic_write_json
from core.file_logger import bot_log

_lock = threading.Lock()
_latest = None


def _dir():
    d = s.TEMP_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load():
    global _latest
    if _latest is None:
        try:
            _latest = json.loads((_dir() / "metrics_latest.json").read_text())
        except (OSError, ValueError):
            _latest = {}
    return _latest


def record(key, value, ts=None, log=True):
    """Store one value; returns the previous value of the key (or None)."""
    ts = time.time() if ts is None else ts
    with _lock:
        latest = _load()
        previous = latest.get(key, {}).get("value")
        latest[key] = {"value": value, "ts": ts}
        try:
            with open(_dir() / "metrics.csv", "a", newline="") as fh:
                csv.writer(fh).writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)), key, value])
            atomic_write_json(_dir() / "metrics_latest.json", latest, indent=1, sort_keys=True,
                              ensure_ascii=True, trailing_newline=False, allow_nan=True)
        except OSError as exc:
            bot_log(f"[METRIC] could not save {key}: {exc}", "TXT")
    if log:
        bot_log(f"[METRIC] {key}={value}", "TXT")
    return previous


def latest(key, default=None, max_age_s=None):
    """Latest value of key; with max_age_s, default when it is older."""
    with _lock:
        entry = _load().get(key, {})
    if max_age_s is not None and time.time() - float(entry.get("ts") or 0) > max_age_s:
        return default
    return entry.get("value", default)


def entry(key):
    """{"value", "ts"} of the latest value of key, {} when never recorded."""
    with _lock:
        return dict(_load().get(key) or {})


def summary(keys, since=None, now=None):
    """'key=value, ...' for the keys that have a value.

    A reading taken before `since` (the run start) did not come from this run:
    it is the last value ever recorded, which is not the same thing. Mark it
    with its age rather than dropping it, because a stale reading is still
    evidence - it just must not be read as "at prestige". On 2026-12-26 a
    carried `gems=2629` (the true value was 652) and a carried
    `contracts_completed=926` from the previous run were both reported as
    prestige-time readings, and both cost real analysis time.
    """
    now = time.time() if now is None else now
    with _lock:
        data = _load()
        out = []
        for k in keys:
            rec = data.get(k)
            if not rec:
                continue
            text = f"{k}={rec['value']}"
            ts = rec.get("ts") or 0
            if since and ts and ts < float(since):
                text += f" (stale {(now - ts) / 60:.0f} min)"
            out.append(text)
        return ", ".join(out)


def reset_for_tests():
    global _latest
    _latest = None
