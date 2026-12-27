"""Click trial: run the pulse-click arms beside the live bot and analyze the
data (docs/PULSE_CLICKS.md). Read only toward the game; settings change only
through the dashboard's patch endpoint.

run:
  python tools/click_trial.py run --arms S1 --minutes 4 --out DIR
        [--grab] [--base-url http://127.0.0.1:6001] [--arms-file FILE]
  Reads the current arm settings (GET /api/config/settings), saves them to
  DIR/restore.json, then for each arm patches only those keys through
  POST /api/config/settings/patch, waits the minutes, and records the arm
  with wall and monotonic start/end and the floor and auto-fire bomb read at
  start and end in DIR/arms.jsonl. Restores restore.json at the end, on
  SIGINT and on any exception. Never sends input. With --grab a read-only
  gRPC frame grabber records frame data to DIR/frames.jsonl and keeps crops.

analyze:
  python tools/click_trial.py analyze DIR [--panel temp/resource_panel.csv]
        [--metrics temp/metrics.csv] [--trace PATH]
  Cuts every source by the arm windows, dropping the first 30 s of each arm
  and samples whose floor or auto-fire bomb differs from the arm start.
  Prints one markdown table per arm and writes DIR/report.md and the grid
  images (DIR/grid_<n>_<arm>.png).
"""
import argparse
import copy
import json
import os
import re
import signal
import statistics
import sys
import threading
import time
from collections import Counter, defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import resource_rates, xp_rates  # noqa: E402  (after the path fix)

DEFAULT_BASE_URL = "http://127.0.0.1:6001"
SECTION = "transmute_hold"
ARM_KEYS = ("TRANSMUTE_HOLD_CLICKS", "TRANSMUTE_HOLD_CLICKS_DELAY_MS",
            "TRANSMUTE_HOLD_CLICKS_WINDOW_MS", "TRANSMUTE_HOLD_CLICKS_GATE",
            "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR", "TRANSMUTE_HOLD_CLICKS_PRESS_MS",
            "TRANSMUTE_HOLD_CLICKS_GAP_MS", "TRANSMUTE_HOLD_CLICKS_RESERVE_MS",
            "TRANSMUTE_HOLD_CLICKS_STYLE")   # every arm sets all of them; the run restores them
ROW_TIMING_KEYS = tuple(k for k in ARM_KEYS
                        if k not in ("TRANSMUTE_HOLD_CLICKS", "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR"))
SETTLE_S = 30.0              # the first 30 s of each arm are dropped (settling)
CLEAR_BOMB_WINDOW_S = 0.040  # a clear within 0-40 ms after a landing counts as a bomb kill
CROP_FX = 0.5                # half-size field crops
CROP_BEFORE, CROP_AFTER, CROP_EVERY = 3, 2, 50
GRID_SIZE = (16, 20)         # per-frame gray grid of the field (w, h) for refill detection
GRAB_CLEAR_DARK = 0.08       # provisional dark share for keeping crops at grab time (Stone: fresh 0.02, cleared 0.14)


def _arm(clicks, delay=40, window=360, gate="off", min_floor=73, press=0, gap=0, reserve=0,
         style="taps"):
    return {"TRANSMUTE_HOLD_CLICKS": clicks, "TRANSMUTE_HOLD_CLICKS_DELAY_MS": delay,
            "TRANSMUTE_HOLD_CLICKS_WINDOW_MS": window, "TRANSMUTE_HOLD_CLICKS_GATE": gate,
            "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR": min_floor, "TRANSMUTE_HOLD_CLICKS_PRESS_MS": press,
            "TRANSMUTE_HOLD_CLICKS_GAP_MS": gap, "TRANSMUTE_HOLD_CLICKS_RESERVE_MS": reserve,
            "TRANSMUTE_HOLD_CLICKS_STYLE": style}


ARMS = {
    "B0": _arm(0),
    "C2": _arm(2),
    "C5": _arm(5),
    "C5L": _arm(5, delay=150),
    "C5G": _arm(5, gate="marks"),
    "C8X": _arm(8, window=1000),
    # owner 2026-12-20: as fast as possible up to the next Transmuter tap, and
    # one held press over the same window
    "F": _arm(12, window=1000, press=22, gap=25, reserve=60),
    "H": _arm(1, window=1000, reserve=60, style="hold"),
    # the one-tick control floor (e.g. 59) is below the default click minimum
    # (73): these arms lower it to 0; the restore puts it back (CodeRabbit, PR #127)
    "B0lo": _arm(0, min_floor=0),
    "C2lo": _arm(2, min_floor=0),
    "C5lo": _arm(5, min_floor=0),
}
ARM_SETS = {
    "S1": ("B0", "C2", "C5"),
    "S2": ("B0", "C5L", "C5G"),
    "S3": ("B0", "C8X", "B0"),
    "CONTROL": ("B0lo", "C2lo", "C5lo"),
    "S4": ("B0", "F", "H", "C8X"),
    "S5": ("H", "F", "B0"),
}


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="patch each arm, wait, record the arm window")
    r.add_argument("--arms", default="S1", help="arm set name (S1, S2, S3, CONTROL) or comma-separated arm names")
    r.add_argument("--arms-file", help="JSON list of arm names or {name, keys} objects")
    r.add_argument("--minutes", type=float, default=4.0, help="minutes per arm")
    r.add_argument("--out", required=True, help="output directory")
    r.add_argument("--grab", action="store_true", help="also run the read-only gRPC frame grabber")
    r.add_argument("--base-url", default=DEFAULT_BASE_URL, help="dashboard base URL")
    r.add_argument("--device", help="emulator serial for the frame grabber (default: active device)")
    a = sub.add_parser("analyze", help="cut the logs by the arm windows and report")
    a.add_argument("dir", help="trial directory (arms.jsonl, frames.jsonl, crops/)")
    a.add_argument("--panel", help="resource panel CSV (default: resource_rates default paths)")
    a.add_argument("--metrics", default=str(ROOT / "temp" / "metrics.csv"), help="metrics.csv")
    a.add_argument("--trace", help="pulse trace JSONL (OBELISK_PHASE_TRACE)")
    return ap


# ------------------------------------------------------------------ HTTP (patched in tests)

class HttpError(RuntimeError):
    """An HTTP failure with its status code (a missing endpoint is a 404)."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def http_json(base_url, path, payload=None, timeout=10.0, method=None):
    """GET or POST JSON; raises RuntimeError on an HTTP error."""
    import urllib.error
    import urllib.request
    url = base_url.rstrip("/") + path
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if method is None:
        method = "POST" if payload is not None else "GET"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise HttpError(f"{req.method} {url}: HTTP {exc.code} {detail}", exc.code) from None
    return json.loads(body)


def fetch_settings(base_url):
    return http_json(base_url, "/api/config/settings")


def patch_settings(base_url, values):
    body = {SECTION: values}
    result = http_json(base_url, "/api/config/settings/patch", body)
    if isinstance(result, dict) and result.get("ok") is False:
        raise RuntimeError(f"settings patch failed: {result.get('error')}")
    return result


def check_arm_keys(settings, keys=ARM_KEYS):
    sec = settings.get(SECTION) if isinstance(settings, dict) else None
    missing = [k for k in keys if not isinstance(sec, dict) or k not in sec]
    if missing:
        raise RuntimeError(f"settings response has no {', '.join(missing)} in {SECTION}")


def fetch_combos(base_url):
    """GET /api/combos, or None only when the bot has no such endpoint (HTTP 404).

    Any other failure stops the trial before anything is changed: a 500, a
    timeout or a malformed answer must not quietly fall back to the old
    settings path and run arms against the wrong thing."""
    try:
        payload = http_json(base_url, "/api/combos")
    except Exception as exc:
        status = getattr(exc, "status", None)
        missing = (status == 404) if status is not None else bool(re.search(r"\bHTTP 404\b", str(exc)))
        if missing:
            return None
        raise RuntimeError(f"GET /api/combos failed: {exc}") from None
    if not isinstance(payload, dict):
        raise RuntimeError("GET /api/combos returned a malformed answer: expected a JSON object")
    if payload.get("ok") is False:
        raise RuntimeError(f"GET /api/combos failed: {payload.get('error') or 'the bot refused'}")
    if not isinstance(payload.get("actuate"), bool):
        raise RuntimeError("GET /api/combos returned a malformed answer: no actuate flag")
    return payload


def combo_row_target(payload):
    """(row id, preset, original row value) for the row in `now`."""
    now = payload.get("now") if isinstance(payload, dict) else None
    if not isinstance(now, dict) or not isinstance(now.get("row"), str) or not now["row"]:
        raise RuntimeError("GET /api/combos has no current row in now")
    row = now["row"]
    preset = payload.get("preset")
    if not isinstance(preset, str) or not preset:
        raise RuntimeError("GET /api/combos has no preset")
    for item in payload.get("rows") or []:
        if isinstance(item, dict) and item.get("id") == row:
            return row, preset, copy.deepcopy(item.get("value"))
    raise RuntimeError(f"GET /api/combos has no row {row!r}")


def row_with_clicks(value, clicks):
    """A copy of the combo row with its base clicks and every step's clicks
    replaced by the arm's value."""
    from features.policy import combos
    row = copy.deepcopy(value)
    if not isinstance(row, dict) or not isinstance(row.get("extra"), dict):
        raise RuntimeError("the combo row has no extra clicks")
    row["extra"]["clicks"] = int(clicks)
    for step in row.get("steps") or []:
        if isinstance(step, dict) and isinstance(step.get("extra"), dict):
            step["extra"]["clicks"] = int(clicks)
    return combos.validate_row(row)


def read_live(base_url):
    """(floor, auto-fire bomb) from read-only GETs; missing values are None."""
    floor = bomb = None
    try:
        state = http_json(base_url, "/api/state") or {}
        floor = ((state.get("detect_floor") or {}).get("current"))
    except Exception:
        pass
    try:
        arb = http_json(base_url, "/api/arbiter") or {}
        decision = arb.get("decision") or {}
        bomb = decision.get("bomb")
        if floor is None:
            floor = decision.get("floor")
    except Exception:
        pass
    return floor, bomb


def load_arms(names=None, arms_file=None):
    """[(name, keys)] from a named set, comma-separated names or a JSON file."""
    if arms_file:
        items = json.loads(Path(arms_file).read_text(encoding="utf-8"))
        if not isinstance(items, list):
            raise ValueError("--arms-file: expected a JSON list")
        out = []
        for item in items:
            if isinstance(item, str):
                if item not in ARMS:
                    raise ValueError(f"--arms-file: unknown arm {item!r}")
                out.append((item, dict(ARMS[item])))
            elif isinstance(item, dict):
                values = item.get("keys")
                if values is None:
                    values = {k: item[k] for k in ARM_KEYS if k in item}
                name = str(item.get("name") or item.get("arm") or "custom")
                merged = dict(ARMS["B0"])
                merged.update({k: values[k] for k in ARM_KEYS if k in values})
                out.append((name, merged))
            else:
                raise ValueError(f"--arms-file: expected a name or object, got {item!r}")
        return out
    text = str(names or "S1")
    if text in ARM_SETS:
        seq = ARM_SETS[text]
    else:
        seq = [part.strip() for part in text.split(",") if part.strip()]
    out = []
    for name in seq:
        if name not in ARMS:
            raise ValueError(f"unknown arm {name!r} (known: {', '.join(ARMS)}, sets {', '.join(ARM_SETS)})")
        out.append((name, dict(ARMS[name])))
    return out


# ------------------------------------------------------------------ frame grabber (read only)

def grab_preflight(serial=None):
    """One read-only gRPC frame from the device the grab will use, or a
    RuntimeError. Run from a worktree, the default device comes from that
    checkout's settings, not the live bot's (2026-12-20: 127.0.0.1:16384
    instead of emulator-5554 lost two sessions' frames): pass --device."""
    from core import adb_helper, emu_grpc
    device = serial or adb_helper.get_active_device()
    try:
        img = emu_grpc.get_client(device).screenshot()
    except Exception as exc:
        raise RuntimeError(f"--grab: no gRPC frame from {device!r} ({type(exc).__name__}: {exc}); "
                           f"pass --device emulator-5554") from exc
    if img is None:
        raise RuntimeError(f"--grab: no gRPC frame from {device!r}; pass --device")
    return device


def grab_loop(out_dir, stop, serial=None):
    """Read-only gRPC frames while the trial runs: appends to
    DIR/frames.jsonl per frame (t, wall, fill, dark, labels, crop) and keeps
    half-size field crops for 3 frames before and 2 after each provisional
    clear plus one frame in 50."""
    import cv2
    from core import adb_helper, emu_grpc
    from features import hold_phase, transmute_marks
    out = Path(out_dir)
    (out / "crops").mkdir(parents=True, exist_ok=True)
    device = serial or adb_helper.get_active_device()
    try:
        client = emu_grpc.get_client(device)
    except Exception as exc:
        print(f"[click_trial] grab unavailable: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 0
    x1, y1, x2, y2 = hold_phase.FIELD_ROI
    rows = []
    buffer = deque(maxlen=CROP_BEFORE)
    keep_next = 0
    prev_dark = None
    idx = 0

    def save_crop(i, crop):
        name = f"crops/{i:06d}.png"
        cv2.imwrite(str(out / name), crop)
        return name

    try:
        while not stop.is_set():
            t0 = time.monotonic()
            try:
                img = client.screenshot()
            except Exception as exc:
                print(f"[click_trial] grab frame failed: {type(exc).__name__}: {exc}", file=sys.stderr)
                stop.wait(0.5)
                continue
            t1 = time.monotonic()
            wall = time.time()
            if img is None:
                continue
            fill = hold_phase.read_fill(img)
            crop = dark = grid = None
            if img.ndim == 3 and img.shape[:2] == (1600, 900):
                field = img[y1:y2, x1:x2]
                v = cv2.cvtColor(field, cv2.COLOR_BGR2HSV)[..., 2]
                dark = float((v < hold_phase.DARK_V).mean())
                # a coarse gray grid of the field on every frame: refills
                # (a new set) show as large frame-to-frame changes (refill_events)
                gray = cv2.cvtColor(field, cv2.COLOR_BGR2GRAY)
                grid = cv2.resize(gray, GRID_SIZE, interpolation=cv2.INTER_AREA).flatten().tolist()
                crop = cv2.resize(field, None, fx=CROP_FX, fy=CROP_FX)
            labels = transmute_marks.count_labels(img)
            keep = idx % CROP_EVERY == 0
            if keep_next > 0:
                keep = True
                keep_next -= 1
            if dark is not None and prev_dark is not None and dark >= GRAB_CLEAR_DARK > prev_dark:
                keep = True
                keep_next = CROP_AFTER
                for bi, bcrop in list(buffer):
                    if bcrop is not None and rows[bi].get("crop") is None:
                        rows[bi]["crop"] = save_crop(bi, bcrop)
            name = save_crop(idx, crop) if keep and crop is not None else None
            rows.append({"t": t1, "t0": t0, "wall": wall, "fill": fill, "dark": dark,
                         "labels": labels, "crop": name, "grid": grid})
            buffer.append((idx, crop))
            prev_dark = dark
            idx += 1
    finally:
        with open(out / "frames.jsonl", "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row) + "\n")
    return len(rows)


# ------------------------------------------------------------------ run

def _wait_until(end_mono, stop):
    while not stop.is_set():
        left = end_mono - time.monotonic()
        if left <= 0:
            break
        stop.wait(min(left, 0.5))


def run(args):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    base = args.base_url.rstrip("/")
    settings = fetch_settings(base)
    combos_payload = fetch_combos(base)
    row_mode = isinstance(combos_payload, dict) and combos_payload.get("actuate") is True
    if row_mode:
        check_arm_keys(settings, ROW_TIMING_KEYS)
        row_id, row_preset, row_original = combo_row_target(combos_payload)
    else:
        check_arm_keys(settings)
    if args.grab:
        grab_preflight(args.device)        # before any patch: a silent grab failure loses the frames
    saved = {k: settings[SECTION][k] for k in (ROW_TIMING_KEYS if row_mode else ARM_KEYS)}
    restore_payload = {SECTION: saved}
    if row_mode:
        restore_payload["combos"] = {"row": row_id, "preset": row_preset,
                                     "value": copy.deepcopy(row_original)}
    restore_path = out / "restore.json"
    if restore_path.exists():
        # a run in this directory may have ended without its restore: the
        # live values now could be an arm's, so never overwrite the saved ones
        raise RuntimeError(f"{restore_path} exists: restore it by hand or use a new --out")
    restore_path.write_text(json.dumps(restore_payload, indent=1), encoding="utf-8")
    arms = load_arms(args.arms, args.arms_file)
    stop = threading.Event()
    grab_thread = None
    if args.grab:
        grab_thread = threading.Thread(target=grab_loop, args=(out, stop, args.device),
                                       name="click-trial-grab", daemon=True)
        grab_thread.start()
    old_int = None

    def _sigint(signum, frame):
        stop.set()
        raise KeyboardInterrupt

    old_term = None
    try:
        old_int = signal.signal(signal.SIGINT, _sigint)
        old_term = signal.signal(signal.SIGTERM, _sigint)   # a kill restores too
    except (ValueError, TypeError):
        old_int = None
    lines = out / "arms.jsonl"
    try:
        for name, keys in arms:
            if row_mode:
                patch_settings(base, {k: keys[k] for k in ROW_TIMING_KEYS})
                row_value = row_with_clicks(row_original, keys["TRANSMUTE_HOLD_CLICKS"])
                http_json(base, f"/api/combos/{row_id}",
                          {"preset": row_preset, "value": row_value}, method="PUT")
            else:
                patch_settings(base, keys)
            floor0, bomb0 = read_live(base)
            wall0, mono0 = time.time(), time.monotonic()
            _wait_until(mono0 + max(0.0, float(args.minutes) * 60.0), stop)
            wall1, mono1 = time.time(), time.monotonic()
            floor1, bomb1 = read_live(base)
            record = {"arm": name, "keys": keys,
                      "wall_start": wall0, "mono_start": mono0,
                      "wall_end": wall1, "mono_end": mono1,
                      "floor_start": floor0, "floor_end": floor1,
                      "autofire_start": bomb0, "autofire_end": bomb1}
            with open(lines, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record) + "\n")
            print(f"[click_trial] {name}: {args.minutes:.1f} min, floor {floor0}, auto {bomb0}")
            if stop.is_set():
                break
    finally:
        stop.set()
        if grab_thread is not None:
            grab_thread.join(timeout=15.0)
        restore_errors = []
        try:
            restore = json.loads(restore_path.read_text(encoding="utf-8"))
        except Exception as exc:
            restore = None
            restore_errors.append(f"restore file: {exc}")
        if isinstance(restore, dict):
            try:
                patch_settings(base, restore[SECTION])
            except Exception as exc:
                restore_errors.append(f"settings: {exc}")
            row_restore = restore.get("combos") if row_mode else None
            if isinstance(row_restore, dict):
                try:
                    http_json(base, f"/api/combos/{row_restore['row']}",
                              {"preset": row_restore["preset"], "value": row_restore["value"]},
                              method="PUT")
                except Exception as exc:
                    restore_errors.append(f"combo row: {exc}")
        if restore_errors:
            # keep restore.json for a manual restore and fail the run (CodeRabbit, PR #127)
            restore_failed = RuntimeError("; ".join(restore_errors))
            print(f"[click_trial] RESTORE FAILED, the last arm may still be live: {restore_failed}; "
                  f"restore {restore_path} by hand", file=sys.stderr)
        else:
            restore_failed = None
            restore_path.rename(out / "restored.json")
            print("[click_trial] settings restored", file=sys.stderr)
        for sig, old in ((signal.SIGINT, old_int), (signal.SIGTERM, old_term)):
            if old is not None:
                try:
                    signal.signal(sig, old)
                except (ValueError, TypeError):
                    pass
    if restore_failed is not None:
        raise RuntimeError(f"settings restore failed: {restore_failed}")
    return 0


# ------------------------------------------------------------------ analyze: frames

def otsu_threshold(values, bins=256):
    """Otsu's threshold for values in [0, 1]: the boundary between two
    clusters (fresh vs cleared dark share), or None when there is one bin."""
    hist = [0] * bins
    for v in values:
        if v is None:
            continue
        i = min(bins - 1, max(0, int(float(v) * bins)))
        hist[i] += 1
    total = sum(hist)
    if total < 2 or sum(1 for h in hist if h) < 2:
        return None
    sum_all = sum(i * h for i, h in enumerate(hist))
    w0 = s0 = 0.0
    best, best_t = -1.0, None
    for i, h in enumerate(hist):
        w0 += h
        if w0 == 0 or w0 == total:
            continue
        s0 += i * h
        w1 = total - w0
        m0 = s0 / w0
        m1 = (sum_all - s0) / w1
        between = w0 * w1 * (m0 - m1) ** 2
        if between > best:
            best = between
            best_t = (i + 1) / bins
    return best_t


def frame_metrics(frames):
    """Clear/frame figures for one arm from its frames.jsonl rows."""
    from features import transmute_marks
    out = {"clears_per_min": None, "ticks_per_set": None, "pct_on_landing": None,
           "pct_marked": None, "refill_ms": None, "frames": len(frames), "clears": 0}
    data = sorted((f for f in frames if f.get("dark") is not None and f.get("t") is not None),
                  key=lambda f: f["t"])
    if len(data) < 2:
        return out
    thr = otsu_threshold([f["dark"] for f in data])
    if thr is None:
        return out
    landings = []
    for a, b in zip(data, data[1:]):
        fa, fb = a.get("fill"), b.get("fill")
        if fa is not None and fb is not None and fb < fa - 0.5:
            landings.append((a["t"] + b["t"]) / 2.0)
    clears = []
    last_return = None
    prev = data[0]["dark"]
    for i in range(1, len(data)):
        f = data[i]
        dark = f["dark"]
        if prev < thr <= dark:
            nearest = min(landings, key=lambda L: abs(L - f["t"])) if landings else None
            delta = (f["t"] - nearest) if nearest is not None else None
            refill = None
            for nxt in data[i + 1:]:
                if nxt["dark"] < thr:
                    refill = nxt["t"] - f["t"]
                    break
            ticks = None
            ref_start = last_return
            if ref_start is None and clears:
                ref_start = clears[-1]["t"]
            if ref_start is not None and landings:
                ticks = sum(1 for L in landings if ref_start < L <= f["t"] + 0.10)
                if ticks == 0:
                    ticks = 1
            clears.append({"t": f["t"], "labels": data[i - 1].get("labels"),
                           "bomb_kill": bool(delta is not None and 0.0 <= delta <= CLEAR_BOMB_WINDOW_S),
                           "refill": refill, "ticks": ticks})
        elif prev >= thr > dark:
            last_return = f["t"]
        prev = dark
    span_min = (data[-1]["t"] - data[0]["t"]) / 60.0
    out["threshold"] = thr
    out["clears"] = len(clears)
    if span_min > 0:
        out["clears_per_min"] = len(clears) / span_min
    if clears:
        ticks = [c["ticks"] for c in clears if c["ticks"] is not None]
        if ticks:
            out["ticks_per_set"] = statistics.median(ticks)
        out["pct_on_landing"] = 100.0 * sum(1 for c in clears if c["bomb_kill"]) / len(clears)
        out["pct_marked"] = 100.0 * sum(
            1 for c in clears if c["labels"] is not None and transmute_marks.labels_marked(c["labels"])
        ) / len(clears)
        refills = [c["refill"] for c in clears if c["refill"] is not None]
        if refills:
            out["refill_ms"] = 1000.0 * statistics.median(refills)
    return out


REFILL_BIN_S = 0.1     # refill detection: frames binned to this (median grid per bin)
REFILL_K = 3           # ... the mean of K bins after vs K bins before each bin
REFILL_THR = 8.0       # ... a persistent change of at least this (gray levels, grid mean) is a refill
REFILL_GAP_S = 1.0     # ... peaks closer than this are one refill
REFILL_MIN_BIN_FRAMES = 3   # ... a bin needs this many frames (the grab runs at ~50 fps)
# Calibrated on floor 84, 2026-12-20 (S1c): click hits flicker the whole field
# for a frame (frame-to-frame diff ~8), so single-frame diffs cannot tell a
# refill; the before/after means can. Peaks checked on crops (dead set before,
# fresh labelled set after). Thresholds 6-10 gave the same counts.


def refill_metrics(frames, period_s=None):
    """Sets per minute from the per-frame gray grid (frames.jsonl "grid"):
    a refill is a peak of the persistent change |mean(next K bins) -
    mean(previous K bins)| >= REFILL_THR, at least REFILL_GAP_S apart.
    Also the refill phase after the last auto landing (bar reset), in ms.
    On deep floors the ores die one by one, so a whole-field "clear" (the
    dark share) does not happen; the refill (a new set) is what marks the
    end of a set."""
    import numpy as np
    out = {"refills": 0, "sets_per_min": None, "set_s": None, "phase_ms": None}
    data = sorted((f for f in frames if f.get("grid") and f.get("t") is not None), key=lambda f: f["t"])
    if len(data) < 20:
        return out
    t = np.array([f["t"] for f in data])
    g = np.array([f["grid"] for f in data], np.float32)
    b = ((t - t[0]) / REFILL_BIN_S).astype(int)
    nb = int(b.max()) + 1
    grid = np.full((nb, g.shape[1]), np.nan, np.float32)
    counts = np.bincount(b, minlength=nb)
    for i in np.unique(b):
        if counts[i] >= REFILL_MIN_BIN_FRAMES:
            grid[i] = np.median(g[b == i], axis=0)   # the bin median drops a lone flicker frame

    def state(lo_bin, hi_bin):
        """Mean of the bin medians lo..hi-1, or None unless every bin had
        REFILL_MIN_BIN_FRAMES frames: with sparse capture (one frame per
        bin) a single click-flicker frame would survive the bin median, so
        such windows give no refill (CodeRabbit, PR #128)."""
        lo_bin, hi_bin = max(0, lo_bin), min(nb, hi_bin)
        win = grid[lo_bin:hi_bin]
        if hi_bin <= lo_bin or np.isnan(win).any():
            return None
        return win.mean(axis=0)
    k = REFILL_K
    change = np.full(nb, np.nan)
    with np.errstate(all="ignore"):
        for i in range(k, nb - k):
            # per-cell median over the K bins on each side: one flicker bin
            # (a click frame, or a sparse capture with one frame per bin)
            # cannot make a refill on its own (CodeRabbit, PR #128)
            before, after = state(i - k, i), state(i + 1, i + 1 + k)
            if before is not None and after is not None:
                change[i] = float(np.mean(np.abs(after - before)))
    gap = int(round(REFILL_GAP_S / REFILL_BIN_S))
    peaks = []
    for i in range(1, nb - 1):
        c = change[i]
        if np.isnan(c) or c < REFILL_THR:
            continue
        lo, hi = max(0, i - gap // 2), min(nb, i + gap // 2 + 1)
        if c >= np.nanmax(change[lo:hi]) and (not peaks or i - peaks[-1] >= gap):
            peaks.append(i)
    # the refill time: the first frame near the peak that is closer to the
    # after-state than to the before-state (a plateau's first bin can precede
    # the change and its landing; CodeRabbit, PR #128)
    times = []
    with np.errstate(all="ignore"):
        for i in peaks:
            # the median makes a plateau up to k+1 bins wide from the first
            # peak bin: search all of it, against states outside it
            before = state(i - k, i)
            after = state(i + k + 1, i + 2 * k + 1)
            if before is None or after is None:
                times.append(t[0] + (i + 0.5) * REFILL_BIN_S)
                continue
            lo_t = t[0] + (i - 1) * REFILL_BIN_S
            hi_t = t[0] + (i + k + 2) * REFILL_BIN_S
            at = t[0] + (i + 0.5) * REFILL_BIN_S
            for j in np.nonzero((t >= lo_t) & (t < hi_t))[0]:
                if np.abs(g[j] - after).mean() < np.abs(g[j] - before).mean():
                    at = float(t[j])
                    break
            times.append(at)
    span_min = (t[-1] - t[0]) / 60.0
    out["refills"] = len(times)
    if span_min > 0:
        out["sets_per_min"] = len(times) / span_min
    if len(times) > 2:
        out["set_s"] = float(np.median(np.diff(times)))
    landings = [(a["t"] + c["t"]) / 2.0 for a, c in zip(data, data[1:])
                if a.get("fill") is not None and c.get("fill") is not None and c["fill"] < a["fill"] - 0.5]
    if landings and times:
        import bisect
        phases = []
        for x in times:
            j = bisect.bisect_right(landings, x) - 1
            if j >= 0 and (period_s is None or x - landings[j] <= 2 * period_s):
                phases.append(1000.0 * (x - landings[j]))
        if phases:
            out["phase_ms"] = float(np.median(phases))
    return out


def _write_grid(frames, out_dir, path):
    """A contact sheet of the kept crops of this arm (pergrid.py style)."""
    import cv2
    import numpy as np
    tiles = []
    for f in sorted(frames, key=lambda f: f.get("t", 0)):
        rel = f.get("crop")
        if not rel:
            continue
        img = cv2.imread(str(Path(out_dir) / rel))
        if img is None:
            continue
        tile = img.copy()
        text = f"#{len(tiles)} t={f.get('t', 0):.2f} dark={f.get('dark')} lab={f.get('labels')}"
        cv2.putText(tile, text, (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)
        tiles.append(tile)
    if not tiles:
        return None
    shape = tiles[0].shape[:2]
    tiles = [cv2.resize(t, (shape[1], shape[0])) if t.shape[:2] != shape else t for t in tiles]
    cols = 6
    while len(tiles) % cols:
        tiles.append(np.zeros((shape[0], shape[1], 3), np.uint8))
    rows = [np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)]
    cv2.imwrite(str(path), np.vstack(rows))
    return path


# ------------------------------------------------------------------ analyze: other sources

def _same_text(a, b):
    if a is None or b is None:
        return True
    sa, sb = str(a).strip(), str(b).strip()
    if sa == sb:
        return True
    try:
        return float(sa) == float(sb)
    except ValueError:
        return False


def _metric_value(series, ts, max_age):
    """Latest value of a metrics series at or before ts, if fresh enough."""
    best = None
    for t, v in series:
        if t <= ts:
            best = (t, v)
        else:
            break
    if best is None or ts - best[0] > max_age:
        return None
    return best[1]


def arm_metrics(data, floor, bomb, start, end):
    """xp_rates data sliced to the arm, keeping level readings whose floor and
    auto-fire bomb match the arm's start."""
    sliced = {k: [(t, v) for t, v in series if start <= t <= end]
              for k, series in data.items()}
    autos = {t: str(v) for t, v in sliced.get("autofire_bomb", [])}
    xp_floor = {t: str(v) for t, v in sliced.get("xp_floor", []) if str(v) not in ("", "None")}
    floors = sliced.get("floor", [])
    levels = []
    for t, lv in sliced.get("level", []):
        fl = xp_floor.get(t)
        if fl is None:
            fl = _metric_value(floors, t, xp_rates.MAX_FLOOR_AGE_S)
        if floor is not None and not _same_text(fl, floor):
            continue
        b = autos.get(t)
        if bomb is not None and not _same_text(b, bomb):
            continue
        levels.append((t, lv))
    keep = {t for t, _ in levels}
    out = dict(sliced)
    out["level"] = levels
    out["xp"] = [(t, v) for t, v in sliced.get("xp", []) if t in keep]
    out["xp_needed"] = [(t, v) for t, v in sliced.get("xp_needed", []) if t in keep]
    out.setdefault("floor", [])
    out.setdefault("xp_floor", [])
    out.setdefault("autofire_bomb", [])
    return out


def _fmt(value, spec="{:.2f}"):
    if value is None:
        return "-"
    try:
        return spec.format(float(value))
    except (TypeError, ValueError):
        return str(value)


def _trace_stats(events, start, end):
    tr = [e for e in events if start <= float(e.get("t") or 0.0) <= end]
    pulses = [e for e in tr if e.get("event") == "pulse"]
    clicks = [e for e in tr if e.get("event") == "clicks"]
    sent = 0
    reasons = Counter()
    for e in clicks:
        for p in (e.get("presses") or []):
            if isinstance(p, (list, tuple)) and len(p) > 1 and p[1] == "tapped":
                sent += 1
        reason = str(e.get("reason") or "?")
        if reason != "count":
            reasons[reason] += 1
    ticks = len(pulses) or len(clicks)
    return {"presses_per_tick": (sent / ticks) if ticks else None,
            "skips": ", ".join(f"{k}={v}" for k, v in sorted(reasons.items())) or "-",
            "trace_ticks": ticks}


def analyze(args):
    from features import ore_map
    out_dir = Path(args.dir)
    arms = []
    with open(out_dir / "arms.jsonl", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                arms.append(json.loads(line))
    panel_paths = [args.panel] if args.panel else resource_rates.default_paths()
    panel = resource_rates.load(panel_paths)
    metrics_data = xp_rates.load(args.metrics) if args.metrics and os.path.exists(args.metrics) else {}
    events = []
    if args.trace and os.path.exists(args.trace):
        with open(args.trace, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    try:
                        events.append(json.loads(line))
                    except ValueError:
                        pass
    frames = []
    frames_path = out_dir / "frames.jsonl"
    if frames_path.exists():
        with open(frames_path, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    frames.append(json.loads(line))

    lines = ["# Pulse click trial", ""]
    seen = Counter()
    for idx, rec in enumerate(arms, 1):
        name = str(rec.get("arm", "arm"))
        seen[name] += 1
        label = name if seen[name] == 1 else f"{name} #{seen[name]}"
        w0, w1 = float(rec.get("wall_start", 0.0)), float(rec.get("wall_end", 0.0))
        m0, m1 = float(rec.get("mono_start", 0.0)), float(rec.get("mono_end", 0.0))
        start, end = w0 + SETTLE_S, w1
        mstart, mend = m0 + SETTLE_S, m1
        floor, bomb = rec.get("floor_start"), rec.get("autofire_start")
        minutes = max(0.0, (end - start) / 60.0)
        lines.append(f"## {label} (floor {floor if floor is not None else '?'}, "
                     f"auto {bomb if bomb is not None else '?'}, {minutes:.1f} min)")
        lines.append("")
        rows = []

        # resources (resource_rates.stats per icon)
        arm_panel = [r for r in panel
                     if start <= r["ts"] <= end
                     and _same_text(r.get("floor"), floor)
                     and _same_text(r.get("autofire"), bomb)]
        by_icon = defaultdict(list)
        for r in arm_panel:
            by_icon[r.get("icon", "?")].append(r)
        bars_total = ore_total = 0.0
        for icon in sorted(by_icon):
            recs = sorted(by_icon[icon], key=lambda r: (r["ts"], int(r.get("row") or 0)))
            st = resource_rates.stats(recs)
            kinds = [str(r.get("kind") or "").rstrip("?") for r in recs]
            kind = next((k for k in kinds if k), "")
            rate = st["rise_per_min"]
            if kind == "bar":
                label_kind = "bars"
                if rate:
                    bars_total += rate
            elif kind == "ore":
                label_kind = "ore"
                if rate:
                    ore_total += rate
            else:
                label_kind = kind or "resource"
            rows.append((f"{label_kind}/min {icon}", _fmt(rate)))
        rows.append(("bars/ore", _fmt(bars_total / ore_total if ore_total else None)))

        # kills/min (xp_rates.rates; no Exp bomb in the slot during the trial)
        if metrics_data:
            md = arm_metrics(metrics_data, floor, bomb, start, end)
            xr = xp_rates.rates(md)
            xpms = [r[4] for r in xr if r[4] is not None]
            xpm = statistics.median(xpms) if xpms else None
            per_ore = None
            try:
                if floor is not None:
                    per_ore = ore_map.floor_xp(int(floor))
            except (TypeError, ValueError):
                per_ore = None
            kills = (xpm / per_ore) if xpm is not None and per_ore else None
            rows.append(("kills/min", _fmt(kills, "{:.2f}")))
        else:
            rows.append(("kills/min", "-"))

        # frames
        arm_frames = [f for f in frames
                      if mstart <= float(f.get("t") or 0.0) <= mend]
        fm = frame_metrics(arm_frames)
        rm = refill_metrics(arm_frames)
        rows.append(("sets/min (refills)", _fmt(rm.get("sets_per_min"))))
        rows.append(("median set (s)", _fmt(rm.get("set_s"))))
        rows.append(("refill after landing (ms, median)", _fmt(rm.get("phase_ms"), "{:.0f}")))
        rows.append(("clears/min (dark share; Stone-calibrated)", _fmt(fm.get("clears_per_min"))))
        rows.append(("ticks/set", _fmt(fm.get("ticks_per_set"), "{:.1f}")))
        rows.append(("% clears on a landing", _fmt(fm.get("pct_on_landing"), "{:.1f}%")))
        rows.append(("% marked at death", _fmt(fm.get("pct_marked"), "{:.1f}%")))
        rows.append(("refill delay (ms)", _fmt(fm.get("refill_ms"), "{:.0f}")))

        # trace
        if events:
            ts = _trace_stats(events, start, end)
            rows.append(("presses/tick sent", _fmt(ts["presses_per_tick"])))
            rows.append(("skips by reason", ts["skips"]))
        else:
            rows.append(("presses/tick sent", "-"))
            rows.append(("skips by reason", "-"))

        lines.extend(["| metric | value |", "|---|---|"])
        for metric, value in rows:
            lines.append(f"| {metric} | {value} |")
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)
        grid_path = _write_grid(arm_frames, out_dir, out_dir / f"grid_{idx}_{safe}.png")
        if grid_path is not None:
            lines.append("")
            lines.append(f"Grid: {grid_path.name}")
        lines.append("")

    report = "\n".join(lines).rstrip() + "\n"
    (out_dir / "report.md").write_text(report, encoding="utf-8")
    print(report, end="")
    return 0


def main(argv=None):
    args = parser().parse_args(argv)
    if args.cmd == "run":
        try:
            return run(args)
        except KeyboardInterrupt:
            print("[click_trial] interrupted", file=sys.stderr)
            return 130
        except Exception as exc:
            print(f"[click_trial] {exc}", file=sys.stderr)
            return 1
    return analyze(args)


if __name__ == "__main__":
    sys.exit(main())
