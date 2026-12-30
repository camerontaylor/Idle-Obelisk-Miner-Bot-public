"""Run the Archaeology stat-split optimizer from the dashboard.

The maths is `tools/arch_optimizer.py search` (docs/ARCHAEOLOGY.md, "How to
Re-run the Optimization"): a full grid of stat splits simulated against a
clone of the IoM Arch Optimizer engine, refined around the leaders. It is
deterministic - fixed seeds per pass - so nothing here needs a judgement call;
the only judgement is WHICH target to live by, and that is the two buttons on
the Archaeology tab, not this module.

It is also minutes of pure CPU, on the same Mac as the emulator. So:

  * one run at a time, never two;
  * `nice -n 19` and a small `--jobs`, because a starved emulator misses taps;
  * its own process, not a thread: the optimiser uses multiprocessing.Pool,
    and a search must survive a bot restart rather than die half-done.

The subprocess writes the finalists to a JSON file (`search --json`). Nothing
here parses the human table. A search that never got there leaves no file, so
a half-finished run can never be mistaken for a result.

On success the two winners are written to config/arch_builds.json: the best
`mythic` build becomes `farming`, the best `reach` build becomes `depth`. That
only fills the buttons in - it does not change the plan, and the bot keeps
whatever split the plan already names until the owner presses one.
"""
import json
import os
import signal
import subprocess
import threading
import time
from pathlib import Path

from config import arch_builds
from config.json_store import atomic_write_json

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = None                  # tests and the dashboard preview set a directory

# Both targets come out of ONE search: the coarse pass is the same for either,
# so asking for the second costs nothing but the final re-runs.
TARGETS = ("mythic", "reach")
# `floor` (mean deepest stage) is searched as well, though no build is named
# after it. `reach` is a rare event - 0.1% of runs at stage 57 - so at the 15
# and 200 runs of the first two passes nearly every split scores 0 and the
# deep builds only reach the finalists by luck. `floor` asks the same question
# less strictly and is measurable at those run counts, so it is what carries
# them into the final pass, where `reach` is then measured properly.
SEARCH_TARGETS = TARGETS + ("floor",)
# The cheap recipe of docs/ARCHAEOLOGY.md step 5, not the tool's own defaults.
# Those are the exhaustive ones (--step 1 --runs 60): at 66 points that is
# 511,070 splits x 60 runs, and the first live press of the button was stopped
# after 2 h 21 min with the first pass unfinished (2026-12-28, about 13 hours
# projected on 2 jobs). With every pass sized as below a search at 67 points
# took 39 minutes on 4 jobs beside the running emulator (2026-12-29).
STEP = 2                        # first pass: every 2nd point of the grid
DEFAULT_RUNS = 15               # first pass: runs per split
REFINE_RUNS = 200               # second pass: runs per neighbour of a leader
# The finalists are re-run at the count `compare` uses (step 6), because the
# builds are written without anyone reading the table first. At the tool's
# default of 3,000 a 0.1% event is three runs: that night one split led on
# `reach` 0.267% to 0.034%, and at 20,000 runs the two were 0.11% and 0.12%.
# Fewer finalists pay for it: 10 per target instead of 40.
FINAL_TOP = 10
FINAL_RUNS = 20000
DEFAULT_JOBS = 4                # of saturn's 10 cores; `nice` yields to the emulator
MAX_JOBS = 8
DEFAULT_RADIUS = 2              # refine within 2 moves of the coarse leaders
MAX_RUNS = 10000                # runs per split in the coarse pass
# Each step widens the neighbourhood of every refine leader: at 62 points a
# radius of 2 gives 131 splits per leader and 6 gives 5,321, times 20 leaders
# at 200 runs each. Nothing else bounds the run time - `nice` lowers the
# priority, it does not stop a search - so the only other brake is
# DELETE /api/arch/search (CodeRabbit #271).
MAX_RADIUS = 4
LOG_TAIL = 12                   # lines of the log the dashboard shows

_lock = threading.RLock()
# The Popen of a search THIS process started. A child that has exited stays a
# zombie until somebody waits on it, and a zombie answers `kill 0`: without
# this, a finished search reads as running for as long as the bot lives.
# Polling it is the wait. After a bot restart there is no Popen and none is
# needed - the orphan was re-parented and reaped elsewhere, so `kill 0` tells
# the truth again.
_proc = None


def out_dir():
    if OUT_DIR is not None:
        return Path(OUT_DIR)
    return BASE_DIR / "temp" / "archaeology" / "search"


def _state_path():
    return out_dir() / "state.json"


def _read_state():
    try:
        with open(_state_path()) as fh:
            state = json.load(fh)
        return state if isinstance(state, dict) else None
    except (OSError, ValueError):
        return None


def _write_state(state):
    out_dir().mkdir(parents=True, exist_ok=True)
    atomic_write_json(_state_path(), state, ensure_ascii=True,
                      trailing_newline=False, allow_nan=True)


def _posix():
    """Is this a macOS or Linux box? Its own function so a test can say "no"
    without patching `os.name`, which also changes what pathlib builds."""
    return os.name == "posix"


def _is_ours(pid):
    """Is that pid really the optimizer, and not a pid the system handed out
    again? Only asked on the orphan path - after a bot restart there is no
    Popen left, and a bare pid is then somebody else's as easily as ours. It
    matters twice over: a recycled pid reads as a search that never ends, and
    cancel() would SIGTERM that process's whole group, which on the bot's own
    Mac could be the emulator.

    Being unsure answers "not ours", which is the safe direction: the worst of
    it is an orphaned search reported as finished, where the other way round
    signals a process group that is not ours.
    """
    # POSIX only, and asked before anything is run rather than caught after.
    # The bot runs on macOS; CI runs on Windows, where there is no `ps` and
    # the call does not fail - it hangs inside subprocess waiting on a reader
    # thread that never starts, which no `except` can rescue.
    if not _posix():
        return False
    try:
        out = subprocess.run(["ps", "-o", "command=", "-p", str(int(pid))],
                             capture_output=True, text=True, timeout=5)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return False
    return "arch_optimizer.py" in (out.stdout or "")


def _alive(pid):
    """Is that process still running? `kill 0` only asks; it sends nothing."""
    if not pid:
        return False
    if _proc is not None and _proc.pid == int(pid):
        return _proc.poll() is None       # the poll is also what reaps it
    try:
        os.kill(int(pid), 0)
    except (OSError, ValueError, TypeError):
        return False
    return _is_ours(pid)


def _exit_code(pid):
    """The exit status of a search this process started, or None."""
    if _proc is not None and pid and _proc.pid == int(pid):
        return _proc.poll()
    return None


def _tail(path, lines=LOG_TAIL):
    try:
        with open(path, errors="replace") as fh:
            return [ln.rstrip("\n") for ln in fh.readlines()[-lines:]]
    except OSError:
        return []


def _result(state):
    """The finalists the subprocess wrote, or None if it never got there.

    Older than the run that was started means it belongs to a previous search:
    that file is not this run's result, however good it looks.
    """
    path = state.get("json")
    if not path:
        return None
    try:
        if os.path.getmtime(path) + 1 < float(state.get("started_at") or 0):
            return None
        with open(path) as fh:
            data = json.load(fh)
    except (OSError, ValueError, TypeError):
        return None
    return data if isinstance(data, dict) and data.get("best") else None


def _pick(best, target):
    """The winning build for `target` out of the finalists.

    `reach` is the share of runs that enter a stage past the highest one
    reached. When nothing in the grid manages it that share is 0.0 for every
    finalist and the order is meaningless, so fall back to `floor` - the mean
    deepest stage - which is the same question asked less strictly.
    """
    rows = best.get(target) or []
    if not rows:
        return None
    if target == "reach" and not any((row.get("rates") or {}).get("reach") for row in rows):
        pool = [row for rows_ in best.values() for row in rows_]
        rows = sorted(pool, key=lambda row: -((row.get("rates") or {}).get("floor") or 0))
    return rows[0]


# --- the read the profile comes from ------------------------------------------

def read_problem():
    """Why the saved Archaeology read cannot be optimised against, or "".

    A card the reader could not name is not a small error: at level 65 the
    missing 16th card understated the depth tail by about half (2026-12-28),
    because a card it cannot see is a card the engine is not given. Searching
    on such a read spends minutes to answer the wrong question.
    """
    from features import archaeology
    path = archaeology.latest_path()
    if path is None:
        return "no Archaeology read yet: run \"Read stats\" first"
    try:
        with open(path) as fh:
            read = json.load(fh)
    except (OSError, ValueError) as exc:
        return f"the Archaeology read cannot be read: {exc}"
    if not read.get("cards_named_by_art"):
        return "the saved read predates cards named by art: run \"Read stats\" again"
    failed = read.get("failed") or []
    if failed:
        return f"the saved read is incomplete ({failed[0]}): run \"Read stats\" again"
    return ""


# --- the run -------------------------------------------------------------------

def status():
    """What the last or current search is doing, collecting a finished one.

    Collecting here, rather than in a thread, is deliberate: the search
    outlives the bot process that started it, so there is no Popen to wait on
    after a restart. It is idempotent - `applied_at` records that the builds
    were already written, so polling does not re-stamp them.
    """
    with _lock:
        state = _read_state()
        if not state:
            return {"state": "none", "read_problem": read_problem()}
        running = _alive(state.get("pid"))
        result = _result(state)
        out = {"started_at": state.get("started_at"), "pid": state.get("pid"),
               "jobs": state.get("jobs"), "targets": state.get("targets") or list(TARGETS),
               "log": _tail(state.get("log", "")),
               "elapsed_s": round(time.time() - float(state.get("started_at") or 0), 1),
               "applied_at": state.get("applied_at"), "read_problem": read_problem()}
        if running:
            return {**out, "state": "running"}
        if result is None:
            code = _exit_code(state.get("pid"))
            return {**out, "state": "failed",
                    "error": "the search ended without writing a result"
                             + (f" (exit {code})" if code else "")}
        out["result"] = {k: v for k, v in result.items() if k != "best"}
        out["best"] = result["best"]
        if not state.get("applied_at"):
            try:
                _apply(result)
                state["applied_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                _write_state(state)
                out["applied_at"] = state["applied_at"]
            except (OSError, ValueError, RuntimeError) as exc:
                return {**out, "state": "failed", "error": f"the builds were not written: {exc}"}
        return {**out, "state": "done"}


def _apply(result):
    """Write the winners into config/arch_builds.json."""
    best, points = result.get("best") or {}, result.get("points")
    for name in arch_builds.BUILD_NAMES:
        target = arch_builds.BUILD_TARGETS[name]
        row = _pick(best, target)
        if not row or not row.get("split"):
            continue
        arch_builds.set_build(name, {
            "split": row["split"], "target": target, "rates": row.get("rates") or {},
            "points": points, "source": "search",
            "note": (f"best by {target} of a search over {points} points on the read of "
                     f"{result.get('at', '')}, {result.get('final_runs')} runs per finalist"),
        })


def running():
    return status().get("state") == "running"


def command(jobs, radius, runs, result):
    """The optimizer command line. Every pass is given its size here: a flag
    left out takes the tool's default, and those are sized for a provable
    answer, not for a button (see STEP)."""
    cmd = ["nice", "-n", "19", "python3", "tools/arch_optimizer.py",
           "--from-game", "--game-cards", "search",
           "--jobs", str(int(jobs)), "--step", str(STEP),
           "--runs", str(int(runs or DEFAULT_RUNS)),
           "--radius", str(int(radius)), "--refine-runs", str(REFINE_RUNS),
           "--top", str(FINAL_TOP), "--final-runs", str(FINAL_RUNS),
           "--json", str(result)]
    for target in SEARCH_TARGETS:
        cmd += ["--target", target]
    return cmd


def start(jobs=DEFAULT_JOBS, radius=DEFAULT_RADIUS, runs=None, force=False):
    """Start a search. Raises ValueError when one must not start."""
    global _proc
    jobs = int(jobs)
    if not 1 <= jobs <= MAX_JOBS:
        raise ValueError(f"jobs: expected a whole number from 1 to {MAX_JOBS}")
    if not 0 <= int(radius) <= MAX_RADIUS:
        raise ValueError(f"radius: expected a whole number from 0 to {MAX_RADIUS}")
    if runs is not None and not 1 <= int(runs) <= MAX_RUNS:
        raise ValueError(f"runs: expected a whole number from 1 to {MAX_RUNS}")
    with _lock:
        now = status()
        if now.get("state") == "running":
            raise ValueError(f"a search is already running (pid {now.get('pid')}, "
                             f"{now.get('elapsed_s')}s in)")
        problem = now.get("read_problem")
        if problem and not force:
            raise ValueError(problem)
        # Last, because everything above is about the request and this is about
        # the machine: macOS and Linux only. The command is
        # `nice -n 19 python3 ...`, neither of which exists on Windows, and
        # `start_new_session` is a POSIX idea. The bot runs on a Mac; a Windows
        # install of this repo gets an Archaeology tab whose other three cards
        # work and whose Calculate button says why it does not, which beats a
        # FileNotFoundError from `nice`.
        if not _posix():
            raise ValueError("the optimizer runs on macOS and Linux only: it needs "
                             "`nice` and `python3`. Run tools/arch_optimizer.py by "
                             "hand (docs/ARCHAEOLOGY.md) and write the result with "
                             "PUT /api/arch/builds.")
        stamp = time.strftime("%Y%m%d_%H%M%S")
        directory = out_dir()
        directory.mkdir(parents=True, exist_ok=True)
        log, result = directory / f"{stamp}.log", directory / f"{stamp}.json"
        cmd = command(jobs, radius, runs, result)
        with open(log, "w") as fh:
            fh.write(" ".join(cmd) + "\n")
            fh.flush()
            # start_new_session: the search is meant to outlive a bot restart,
            # and a Ctrl-C or a stop signal to the bot must not take it down
            # half-way through. cwd is the checkout: the tool is run the way
            # its own docstring documents.
            proc = subprocess.Popen(cmd, cwd=str(BASE_DIR), stdout=fh,
                                    stderr=subprocess.STDOUT, start_new_session=True)
        _proc = proc
        _write_state({"started_at": time.time(), "pid": proc.pid, "jobs": jobs,
                      "radius": int(radius), "targets": list(TARGETS),
                      "log": str(log), "json": str(result),
                      "cmd": " ".join(cmd), "applied_at": None})
        return status()


def cancel():
    """Stop a running search. Its whole process group goes: the optimiser's
    Pool workers are children, and killing only the parent leaves them busy."""
    with _lock:
        state = _read_state()
        pid = state.get("pid") if state else None
        if not _alive(pid):
            raise ValueError("no search is running")
        try:
            os.killpg(os.getpgid(int(pid)), signal.SIGTERM)
        except OSError as exc:
            raise ValueError(f"the search did not stop: {exc}") from exc
        return status()
