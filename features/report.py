# features/report.py - Morning report: what the bot did in the last N hours
"""Read-only summary built from data the bot already writes:

  bot.log (+ bot.log.1 ...)   streamed line by line, unknown lines ignored
  temp/metrics.csv            floor / star_floor / level time series
  temp/metrics_latest.json    latest bomb stocks
  temp/run_tracker.json       the current prestige run
  temp/targets.json           targeted-upgrade purchase counts
  temp/decisions.jsonl(.N)    shadow arbiter journal
  temp/incidents/             flight recorder bundles
  temp/grainbow/              Grainbow capture sets

`build_report(hours)` returns a JSON-able dict, `render_markdown(report)` a
Markdown text. Nothing is written, nothing here touches the game or the
bot's in-memory state, so it is safe to call from the dashboard thread.
"""
import csv
import json
import os
import re
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

DEFAULT_HOURS = 12.0
MAX_HOURS = 24 * 14
GAP_CAP_S = 120.0           # a metric sample stands for at most this long
LEVEL_DROP = 5              # same threshold as features/run_tracker (new run)
TOP = 8                     # rows kept per "top N" table

_TS_FMT = "%Y-%m-%d %H:%M:%S"
_LINE = re.compile(r"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] (.*)$")
_NUM = re.compile(r"\d+(?:\.\d+)?")
_GB_FLOOR = re.compile(r"^\[GRAINBOW\] floor (\S+?): (.*)$")
_GB_OUTCOME = re.compile(r"^(.*?)(?: in ([\d.]+)s)?(?:,|$)")
_WF_DONE = re.compile(r"^\[WF:([\w\-]+)\] completed")
_WF_ABORT = re.compile(r"^\[WF:([\w\-]+)\] step (\d+) \((\w+)\) reported failure -> abort")
_WF_CALL_ERR = re.compile(r"^\[WF\] call_workflow '([\w\-]+)' ended with '(\w+)'")
_TRIGGER = re.compile(r"^\[WORKFLOWS\] trigger '([\w\-]+)'.*-> (\w+)\s*$")
_STARS = re.compile(r"^\[CATCH\] stars: (\d+) tap\(s\), (\d+) skipped[^,]*, (\d+) failed")
_TARGET_ARMED = re.compile(r"^\[TARGET\] (.+?): armed")
_TARGET_BOUGHT = re.compile(r"^\[TARGET\] bought (.+?) \((\d+)/(\d+)\)")
_TARGET_WAIT = re.compile(r"^\[WF\] target_upgrade: (waiting.*|armed.*|farming.*)$")
_FIRE = re.compile(r"^\[FLOORS\] auto-fire: (\w+)")
_WORLD_REACHED = re.compile(r"^\[FLOORS\] World (\d+) floor (\d+) reached \(([\d.]+) min")
_EXC_LINE = re.compile(r"^(?:[\w.]+\.)?\w*(?:Error|Exception)\b[:\s]")
_ERROR_TAG = re.compile(r"\[(?:ERROR|CRITICAL|EXCEPTION)\]|Traceback \(most recent call last\)")
# The legacy kinds (floor guard, star move, chain, drone, owner) only occur in
# journal files written before the 2026-12-13 cleanup stopped computing them;
# they stay so an old journal still classifies.
_DIFF_KIND = re.compile(r"^(drone state|floor guard|star move|autofire|chain|drone|owner)")


def _ts(text):
    try:
        return datetime.strptime(text, _TS_FMT).timestamp()
    except ValueError:
        return None


def _stamp_ts(day, clock):
    """'20261204', '231500' -> epoch seconds (file name stamps)."""
    return _ts(f"{day[:4]}-{day[4:6]}-{day[6:]} {clock[:2]}:{clock[2:4]}:{clock[4:]}")


def _fmt_ts(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "-"


def _shape(text):
    """Collapse numbers so repeated messages group together."""
    return _NUM.sub("N", text)[:160]


def _top(counter, n=TOP):
    return [[k, v] for k, v in counter.most_common(n)]


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def log_files(base_dir, since_ts):
    """Existing log files, oldest first, skipping rotations that ended
    before the window (a rotated file's mtime is its last line)."""
    found = []
    for name in os.listdir(base_dir) if os.path.isdir(base_dir) else []:
        m = re.fullmatch(r"bot\.log(?:\.(\d+))?", name)
        if m:
            found.append((int(m.group(1) or 0), name))
    found.sort(reverse=True)            # bot.log.3 ... bot.log
    out = []
    for _, name in found:
        path = os.path.join(base_dir, name)
        try:
            if os.path.getmtime(path) < since_ts:
                continue
        except OSError:
            continue
        out.append(path)
    return out


def iter_log(paths, since_ts, until_ts):
    """Yield (ts, text) for log lines inside the window. Continuation lines
    (tracebacks) come as (None, text) while the previous entry is inside."""
    for path in paths:
        try:
            fh = open(path, encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            inside = False
            for raw in fh:
                raw = raw.rstrip("\n")
                m = _LINE.match(raw)
                if m:
                    ts = _ts(m.group(1))
                    inside = ts is not None and since_ts <= ts <= until_ts
                    if inside:
                        yield ts, m.group(2)
                elif inside and raw:
                    yield None, raw


class _Log:
    """Accumulates the log-derived sections."""

    def __init__(self):
        self.lines = 0
        self.first = None
        self.last = None
        self.restarts = []
        self.pause = Counter()
        self.stars = Counter()
        self.rainbow_bursts = 0
        self.near_misses = 0
        self.star_moves = 0
        self.world_reached = []
        self.gb_outcomes = Counter()
        self.gb_secs = defaultdict(list)
        self.gb_floors = Counter()
        self.gb_detect = 0
        self.gb_drone = Counter()
        self.gb_fire = 0
        self.t_armed = Counter()
        self.t_bought = {}
        self.t_wait = Counter()
        self.t_last_wait = ""
        self.fire = Counter()
        self.fire_all_taps = 0
        self.wf_done = Counter()
        self.wf_abort = Counter()
        self.wf_call_err = Counter()
        self.trigger_err = Counter()
        self.arb_log = Counter()
        self.errors = Counter()
        self.tracebacks = 0
        self.exc_lines = Counter()
        self.incident_lines = []
        self.template_fail = Counter()

    def feed(self, ts, text):
        if ts is None:             # continuation line of a multi-line entry
            if text.startswith("Traceback (most recent call last)"):
                self.tracebacks += 1
            elif _EXC_LINE.match(text):
                self.exc_lines[_shape(text)] += 1
            return
        self.lines += 1
        self.first = ts if self.first is None else self.first
        self.last = ts
        try:
            self._feed(ts, text)
        except Exception:          # unknown shapes must never break the report
            pass

    def _feed(self, ts, t):
        if "Traceback (most recent call last)" in t:
            self.tracebacks += 1
            return
        if not t.startswith("[") or t.startswith("[SCREENSHOT]") or t.startswith("[LOOTBUG] no lootbug"):
            return                 # the bulk of the log, nothing to report
        if t.startswith("[STARTUP] Workflows feature armed"):
            self.restarts.append(ts)
        elif t.startswith("[PAUSE]"):
            self.pause["paused" if "paused" in t else "resumed"] += 1
        elif t.startswith("[CATCH]"):
            m = _STARS.match(t)
            if m:
                self.stars["taps"] += int(m.group(1))
                self.stars["skipped"] += int(m.group(2))
                self.stars["failed"] += int(m.group(3))
            elif t.startswith("[CATCH] rainbow burst"):
                self.rainbow_bursts += 1
            elif t.startswith("[CATCH] near miss"):
                self.near_misses += 1
        elif t.startswith("[GRAINBOW]"):
            m = _GB_FLOOR.match(t)
            if m:
                o = _GB_OUTCOME.match(m.group(2))
                outcome = (o.group(1) if o else m.group(2)).strip() or "unknown"
                self.gb_outcomes[outcome] += 1
                self.gb_floors[m.group(1)] += 1
                if o and o.group(2):
                    self.gb_secs[outcome].append(float(o.group(2)))
            elif t.startswith("[GRAINBOW] rainbow floor"):
                self.gb_detect += 1
                if "fire Transmuter" in t or "fire Plenty" in t:
                    self.gb_fire += 1
            elif t.startswith("[GRAINBOW] drone pause mode"):
                m = re.search(r"mode (\w+) -> (\w+)", t)
                if m:
                    self.gb_drone[f"{m.group(1)} -> {m.group(2)}"] += 1
        elif t.startswith("[FLOORS]"):
            m = _FIRE.match(t)
            if m:
                self.fire[m.group(1)] += 1
            m = _WORLD_REACHED.match(t)
            if m:
                self.world_reached.append([ts, int(m.group(1)), int(m.group(2)), float(m.group(3))])
            if "moved to star floor" in t:
                self.star_moves += 1
        elif t.startswith("[TARGET]"):
            m = _TARGET_BOUGHT.match(t)
            if m:
                self.t_bought[m.group(1)] = self.t_bought.get(m.group(1), 0) + 1
                return
            m = _TARGET_ARMED.match(t)
            if m:
                self.t_armed[m.group(1)] += 1
        elif t.startswith("[WF"):
            m = _WF_DONE.match(t)
            if m:
                self.wf_done[m.group(1)] += 1
                return
            m = _WF_ABORT.match(t)
            if m:
                self.wf_abort[f"{m.group(1)} step {m.group(2)} ({m.group(3)})"] += 1
                return
            m = _WF_CALL_ERR.match(t)
            if m:
                self.wf_call_err[f"{m.group(1)} -> {m.group(2)}"] += 1
                return
            m = _TARGET_WAIT.match(t)
            if m:
                self.t_wait[_shape(m.group(1))] += 1
                self.t_last_wait = m.group(1)
                return
            if "fire_all_bomb_tpl' hit" in t:
                self.fire_all_taps += 1
            m = re.search(r"click_template '([^']+)' NOT found .*\[FAIL\]", t)
            if m:
                self.template_fail[m.group(1)] += 1
        elif t.startswith("[WORKFLOWS]"):
            m = _TRIGGER.match(t)
            if m and m.group(2) not in ("ok", "completed", "done"):
                self.trigger_err[f"{m.group(1)} -> {m.group(2)}"] += 1
        elif t.startswith("[ARBITER]"):
            m = re.match(r"\[ARBITER\] shadow differs \((\w+)\)", t)
            if m:
                self.arb_log[m.group(1)] += 1
        elif t.startswith("[INCIDENT]"):
            self.incident_lines.append(t[:160])
        if _ERROR_TAG.search(t):
            self.errors[_shape(t)] += 1


# ---------------------------------------------------------------- metrics.csv

def scan_metrics(path, since_ts, until_ts):
    """Stream metrics.csv once: floor series, star-floor flag, level series."""
    series = {"floor": [], "star_floor": [], "level": []}
    try:
        fh = open(path, newline="", encoding="utf-8", errors="replace")
    except OSError:
        return series["floor"], series["star_floor"], series["level"]
    with fh:
        for row in csv.reader(fh):
            if len(row) != 3 or row[1] not in series:
                continue
            ts = _ts(row[0])
            if ts is None or ts < since_ts or ts > until_ts:
                continue
            try:
                series[row[1]].append((ts, int(float(row[2]))))
            except ValueError:
                continue
    return series["floor"], series["star_floor"], series["level"]


def _weighted(series, end_ts):
    """[(value, seconds)]: each sample lasts until the next one, capped."""
    out = []
    for i, (ts, v) in enumerate(series):
        nxt = series[i + 1][0] if i + 1 < len(series) else end_ts
        out.append((v, max(0.0, min(nxt - ts, GAP_CAP_S))))
    return out


def floors_section(floors, stars, end_ts):
    if not floors:
        return {"samples": 0}
    secs = Counter()
    for v, d in _weighted(floors, end_ts):
        secs[v] += d
    vals = sorted(v for _, v in floors)
    sw = _weighted(stars, end_ts)
    star_s = sum(d for v, d in sw if v)
    obs_s = sum(d for _, d in sw)
    return {
        "samples": len(floors),
        "min": vals[0], "max": vals[-1], "median": vals[len(vals) // 2],
        "last": floors[-1][1],
        "time_by_floor_min": [[f, round(s / 60, 1)] for f, s in secs.most_common(TOP)],
        "star_floor_min": round(star_s / 60, 1),
        "star_floor_observed_min": round(obs_s / 60, 1),
        "star_floor_share": round(star_s / obs_s, 3) if obs_s else None,
    }


def runs_section(levels, floors, log, tracker, now):
    """Runs are split where the level series drops by more than LEVEL_DROP
    (the bot logs no prestige line; run_tracker uses the same rule)."""
    runs = []
    cur = None
    for ts, lv in levels:
        if cur is not None and lv < cur["best_level"] - LEVEL_DROP:
            runs.append(cur)
            cur = None
        if cur is None:
            cur = {"start": ts, "end": ts, "best_level": lv, "first_level": lv}
        else:
            cur["end"] = ts
            cur["best_level"] = max(cur["best_level"], lv)
    if cur:
        runs.append(cur)
    fi = 0
    for i, r in enumerate(runs):
        stop = runs[i + 1]["start"] if i + 1 < len(runs) else float("inf")
        deepest = 0
        while fi < len(floors) and floors[fi][0] < stop:
            if floors[fi][0] >= r["start"]:
                deepest = max(deepest, floors[fi][1])
            fi += 1
        r["deepest_floor"] = deepest or None
        r["minutes"] = round((r["end"] - r["start"]) / 60, 1)
        r["start_text"] = _fmt_ts(r["start"])
    run_start = float(tracker.get("run_start_ts") or 0)
    return {
        "runs_seen": len(runs),
        "prestiges": max(0, len(runs) - 1),
        "best_level": max((r["best_level"] for r in runs), default=None),
        "runs": runs[-12:],
        "current_run": {
            "start": _fmt_ts(run_start),
            "minutes": round((now - run_start) / 60, 1) if run_start else None,
            "best_level": tracker.get("best_level"),
            "levelups": len(tracker.get("levelups") or []),
        },
        "world_floor_events": [[_fmt_ts(t), w, f, m] for t, w, f, m in log.world_reached[-10:]],
    }


# ------------------------------------------------------------ journals & dirs

def scan_arbiter(temp_dir, since_ts):
    kinds, stages = Counter(), Counter()
    checks = differing = notes = 0
    for name in ("decisions.jsonl.2", "decisions.jsonl.1", "decisions.jsonl"):
        try:
            fh = open(os.path.join(temp_dir, name), encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for raw in fh:
                try:
                    d = json.loads(raw)
                    ts = float(d.get("ts") or 0)
                    diffs = d.get("differs") or []
                except (ValueError, TypeError, AttributeError):
                    continue
                if ts < since_ts:
                    continue
                checks += 1
                stages[str(d.get("stage"))] += 1
                if diffs:
                    differing += 1
                    for text in diffs:
                        m = _DIFF_KIND.match(str(text))
                        kinds[m.group(1) if m else _shape(str(text))[:40]] += 1
                if d.get("notes"):
                    notes += 1
    return {"checks": checks, "with_differences": differing, "owner_notes": notes,
            "by_kind": _top(kinds), "by_stage": _top(stages)}


def scan_incidents(temp_dir, since_ts):
    out = []
    try:
        names = sorted(os.listdir(os.path.join(temp_dir, "incidents")))
    except OSError:
        return out
    for name in names:
        m = re.match(r"(\d{8})_(\d{6})\d*_(.*)", name)
        ts = _stamp_ts(m.group(1), m.group(2)) if m else None
        if ts and ts >= since_ts:
            out.append({"time": _fmt_ts(ts), "reason": m.group(3), "dir": name})
    return out[-20:]


def scan_grainbow_dir(temp_dir, since_ts):
    sets = set()
    try:
        names = os.listdir(os.path.join(temp_dir, "grainbow"))
    except OSError:
        return 0
    for name in names:
        m = re.match(r"(\d{8})_(\d{6})_", name)
        ts = _stamp_ts(m.group(1), m.group(2)) if m else None
        if ts and ts >= since_ts:
            sets.add(m.group(1) + m.group(2))
    return len(sets)


# ------------------------------------------------------------------- builder

def build_report(hours=DEFAULT_HOURS, base_dir=None, temp_dir=None, now=None):
    try:
        hours = float(hours)
    except (TypeError, ValueError):
        hours = DEFAULT_HOURS
    if hours != hours:             # NaN
        hours = DEFAULT_HOURS
    hours = min(max(hours, 0.05), MAX_HOURS)
    if base_dir is None:
        base_dir = Path(__file__).resolve().parent.parent
    base_dir = str(base_dir)
    temp_dir = str(temp_dir if temp_dir is not None else os.path.join(base_dir, "temp"))
    now = float(now if now is not None else time.time())
    since = now - hours * 3600

    log = _Log()
    paths = log_files(base_dir, since)
    for ts, text in iter_log(paths, since, now):
        log.feed(ts, text)

    floors, stars, levels = scan_metrics(os.path.join(temp_dir, "metrics.csv"), since, now)
    tracker = _read_json(os.path.join(temp_dir, "run_tracker.json"), {})
    targets = _read_json(os.path.join(temp_dir, "targets.json"), {})
    latest = _read_json(os.path.join(temp_dir, "metrics_latest.json"), {})

    h = hours
    taps = log.stars["taps"]
    gb_total = sum(log.gb_outcomes.values())
    bombs_stock = {k.split(".", 1)[1]: v.get("value") for k, v in latest.items()
                   if k.startswith("bombs.") and isinstance(v, dict)}
    arbiter = scan_arbiter(temp_dir, since)
    if not arbiter["checks"] and log.arb_log:      # journal gone: fall back to the log
        arbiter["by_kind"] = _top(log.arb_log)
        arbiter["with_differences"] = sum(log.arb_log.values())

    return {
        "window": {"hours": hours, "from": _fmt_ts(since), "to": _fmt_ts(now),
                   "log_files": [os.path.basename(p) for p in paths],
                   "log_lines": log.lines},
        "runs": runs_section(levels, floors, log, tracker, now),
        "floors": floors_section(floors, stars, now),
        "stars": {"taps": taps, "taps_per_hour": round(taps / h, 1),
                  "skipped": log.stars["skipped"], "failed_taps": log.stars["failed"],
                  "rainbow_bursts": log.rainbow_bursts,
                  "near_misses": log.near_misses,
                  "near_misses_per_hour": round(log.near_misses / h, 1),
                  "star_floor_moves": log.star_moves},
        "grainbow": {"instances": gb_total,
                     "per_hour": round(gb_total / h, 1),
                     "by_outcome": [[k, v, round(sum(log.gb_secs[k]) / len(log.gb_secs[k]), 1)
                                     if log.gb_secs.get(k) else None]
                                    for k, v in log.gb_outcomes.most_common(TOP)],
                     "by_floor": _top(log.gb_floors),
                     "detections": log.gb_detect, "fires_queued": log.gb_fire,
                     "drone_mode_changes": _top(log.gb_drone),
                     "capture_sets": scan_grainbow_dir(temp_dir, since)},
        "targets": {"bought_in_window": dict(log.t_bought),
                    "bought_total": {k: v for k, v in targets.items()
                                     if not k.startswith("_") and isinstance(v, int)},
                    "armed": targets.get("_armed"),
                    "armed_log_lines": _top(log.t_armed),
                    "waiting_reasons": _top(log.t_wait),
                    "last_wait": log.t_last_wait},
        "bombs": {"auto_fire_switches": _top(log.fire),
                  "fire_all_taps": log.fire_all_taps,
                  "grainbow_fires_queued": log.gb_fire,
                  "stock_now": bombs_stock},
        "workflows": {"completed": _top(log.wf_done, 12),
                      "aborts": _top(log.wf_abort),
                      "call_errors": _top(log.wf_call_err),
                      "trigger_errors": _top(log.trigger_err),
                      "template_failures": _top(log.template_fail),
                      "incident_bundles": scan_incidents(temp_dir, since),
                      "incident_log_lines": log.incident_lines[-5:]},
        "arbiter": arbiter,
        "errors": {"tracebacks": log.tracebacks, "exceptions": _top(log.exc_lines),
                   "error_lines": _top(log.errors)},
        "restarts": {"count": len(log.restarts), "at": [_fmt_ts(t) for t in log.restarts[-10:]],
                     "pauses": dict(log.pause)},
    }


# ------------------------------------------------------------------ markdown

def _table(rows, head):
    if not rows:
        return ["_none_"]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        out.append("| " + " | ".join("-" if c is None else str(c) for c in r) + " |")
    return out


def render_markdown(rep):
    w, r, f, s = rep["window"], rep["runs"], rep["floors"], rep["stars"]
    g, t, b = rep["grainbow"], rep["targets"], rep["bombs"]
    wf, ar, e, rs = rep["workflows"], rep["arbiter"], rep["errors"], rep["restarts"]
    cr = r["current_run"]
    o = [f"# Morning report: last {w['hours']:g} h ({w['from']} to {w['to']})", "",
         f"Log: {w['log_lines']} lines in the window from {', '.join(w['log_files']) or 'no log files'}.", "",
         "## Runs and prestiges", "",
         f"- Runs seen: {r['runs_seen']}, prestiges: {r['prestiges']}, best level: {r['best_level'] or '-'}",
         f"- Current run: started {cr['start']}, {cr['minutes'] or '-'} min, "
         f"best level {cr['best_level'] or '-'}, {cr['levelups']} level-ups", ""]
    o += _table([[x["start_text"], x["minutes"], x["first_level"], x["best_level"], x["deepest_floor"]]
                 for x in r["runs"]], ["start", "min", "first lvl", "best lvl", "deepest floor"])
    if r["world_floor_events"]:
        o += ["", "World floor milestones: " + "; ".join(
            f"{t_} W{wd} floor {fl} after {m} min" for t_, wd, fl, m in r["world_floor_events"][-5:])]
    o += ["", "## Floors", ""]
    if f.get("samples"):
        share = f" ({f['star_floor_share'] * 100:.0f}%)" if f["star_floor_share"] is not None else ""
        o += [f"- Floor min/median/max: {f['min']}/{f['median']}/{f['max']} ({f['samples']} samples), last {f['last']}",
              "- Time by floor (min): " + ", ".join(f"{k}: {m}" for k, m in f["time_by_floor_min"]),
              f"- Star-floor flag set: {f['star_floor_min']} of {f['star_floor_observed_min']} min{share}"]
    else:
        o += ["- no floor samples in the window"]
    o += ["", "## Stars", "",
          f"- Taps: {s['taps']} ({s['taps_per_hour']}/h), skipped {s['skipped']}, failed {s['failed_taps']}",
          f"- Rainbow bursts: {s['rainbow_bursts']}, near misses: {s['near_misses']} "
          f"({s['near_misses_per_hour']}/h), star-floor moves: {s['star_floor_moves']}", "",
          "## Grainbow", "",
          f"- Instances: {g['instances']} ({g['per_hour']}/h), detections {g['detections']}, "
          f"fires queued {g['fires_queued']}, capture sets {g['capture_sets']}", ""]
    o += _table(g["by_outcome"], ["outcome", "count", "avg s"])
    if g["by_floor"]:
        o += ["", "By floor: " + ", ".join(f"{k}: {v}" for k, v in g["by_floor"])]
    o += ["", "## Targets", "",
          f"- Armed now: {t['armed'] or '-'}; bought in window: "
          f"{', '.join(f'{k} x{v}' for k, v in t['bought_in_window'].items()) or 'none'}",
          f"- Levels of permanent upgrades: {sum(t['bought_total'].values())} over {len(t['bought_total'])} targets"]
    if t["waiting_reasons"]:
        o += ["- Waiting: " + "; ".join(f"{k} (x{v})" for k, v in t["waiting_reasons"][:4])]
    o += ["", "## Bombs", "",
          "- Auto-fire switches: " + (", ".join(f"{k} {v}" for k, v in b["auto_fire_switches"]) or "none"),
          f"- Fire All taps: {b['fire_all_taps']}, Grainbow fires queued: {b['grainbow_fires_queued']}",
          "- Stock now: " + (", ".join(f"{k} {v}" for k, v in sorted(b["stock_now"].items())) or "unknown"), "",
          "## Workflows, aborts, incidents", "",
          "- Completed: " + (", ".join(f"{k} {v}" for k, v in wf["completed"][:8]) or "none")]
    for label, key in (("Aborts", "aborts"), ("Call errors", "call_errors"),
                       ("Trigger errors", "trigger_errors"), ("Template failures", "template_failures")):
        if wf[key]:
            o += [f"- {label}: " + ", ".join(f"{k} x{v}" for k, v in wf[key][:5])]
    names = ", ".join(i["dir"] for i in wf["incident_bundles"][-3:])
    o += [f"- Incident bundles: {len(wf['incident_bundles'])}" + (f" ({names})" if names else ""), "",
          "## Arbiter (shadow)", "",
          f"- Checks: {ar['checks']}, with differences: {ar['with_differences']}, owner notes: {ar['owner_notes']}",
          "- By kind: " + (", ".join(f"{k} {v}" for k, v in ar["by_kind"]) or "none"), "",
          "## Errors and restarts", "",
          f"- Tracebacks: {e['tracebacks']}, error lines: {sum(v for _, v in e['error_lines'])}"]
    for k, v in (e["exceptions"] + e["error_lines"])[:4]:
        o += [f"  - {k} (x{v})"]
    o += [f"- Restarts: {rs['count']}" + (" at " + ", ".join(rs["at"][-4:]) if rs["count"] else "")
          + f"; pauses {rs['pauses'].get('paused', 0)}, resumes {rs['pauses'].get('resumed', 0)}"]
    return "\n".join(o) + "\n"


# ------------------------------------------------------------ cached entry point

CACHE_TTL_S = 60.0
_cache = {}                 # hours -> (built_at, report)
_cache_lock = threading.Lock()


def cached_report(hours=DEFAULT_HOURS, ttl=CACHE_TTL_S, **kwargs):
    """build_report with a per-`hours` cache for the dashboard. The lock is
    held while building, so concurrent requests share one parse of the logs
    instead of each competing with the star catcher for the GIL."""
    try:
        key = round(min(max(float(hours), 0.05), MAX_HOURS), 2)
    except (TypeError, ValueError):
        key = DEFAULT_HOURS
    if key != key:
        key = DEFAULT_HOURS
    with _cache_lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl and not kwargs:
            return hit[1]
        rep = build_report(key, **kwargs)
        if not kwargs:
            if len(_cache) > 16:
                _cache.clear()
            _cache[key] = (time.monotonic(), rep)
        return rep
