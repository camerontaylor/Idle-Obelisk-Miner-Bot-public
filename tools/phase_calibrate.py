"""Auto-fire timer-bar calibration from a screen recording (read only).

Re-measures the game facts in features/hold_phase.py from a clip:
the bar fill -> phase fit, the period and its jitter, where the auto bomb
lands relative to the bar reset (the rock field goes dark on a clear with the
mining indication on; any full-field change counts as a hit), the refill
delay after a clear, and how often the bar reader answers None.

Usage (the repo venv's OpenCV reads the mp4s; frames are streamed):
  python tools/phase_calibrate.py clip CLIP.mp4 [--csv out.csv]
  python tools/phase_calibrate.py presses CLIP.mp4 CLIP.json
      v3-style clip with hand presses: the JSON's `presses` list (tap_start,
      tap_end, frame_ts = the decision frame's arrival, index, frame) and the
      saved press frames. Each press frame is matched into the video (field
      signature + bar fill), the hand clear is the next dark-share jump, and
      the latency in the worker's terms (frames stamped at arrival) is
      (landing - capture in video time) - (tap_start - frame_ts in host
      time). host_before_record only narrows the search (screenrecord's
      start-up offset, ~0.35 s in v3, is printed as a check).
"""
import argparse
import csv
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from features import hold_phase as hp  # noqa: E402  (after the path fix)


SIG_SIZE = (66, 86)       # field signature for matching a saved frame into the video


def signature(img):
    """A small grey copy of the rock field (frames are matched on it)."""
    x1, y1, x2, y2 = hp.FIELD_ROI
    g = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    return cv2.resize(g, SIG_SIZE, interpolation=cv2.INTER_AREA).astype(np.int16)


def scan(path, sigs=None, keep=()):
    """[(t, fill, dark, diff)] per video frame (t from CAP_PROP_POS_MSEC: the
    clips have a variable frame rate). With a list as `sigs`, one entry per
    frame is appended: the field signature (11 KB) for a frame inside one of
    the `keep` windows [(lo, hi)] of video time, else None. Memory bound:
    signatures for len(keep) x window length x frame rate frames (presses
    mode: 2 x MATCH_WINDOW_S = 4 s per press, ~240 frames at 60 fps,
    ~2.6 MB per press), whatever the clip length."""
    cap = cv2.VideoCapture(str(path))
    out, prev = [], None
    x1, y1, x2, y2 = hp.FIELD_ROI
    while True:
        ok, f = cap.read()
        if not ok:
            break
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
        field = f[y1:y2, x1:x2]
        v = cv2.cvtColor(field, cv2.COLOR_BGR2HSV)[..., 2]
        small = cv2.resize(v, (165, 215), interpolation=cv2.INTER_AREA).astype(np.int16)
        diff = float(np.abs(small - prev).mean()) if prev is not None else 0.0
        prev = small
        out.append((t, hp.read_fill(f), float((v < hp.DARK_V).mean()), diff))
        if sigs is not None:
            sigs.append(signature(f) if any(lo <= t <= hi for lo, hi in keep) else None)
    return out


def resets(rows):
    """Bar resets seen on consecutive frames (full, then empty, gap < 30 ms):
    [(index of the empty frame, midpoint time)]."""
    out = []
    for k in range(1, len(rows)):
        a, b = rows[k - 1], rows[k]
        if a[1] is not None and b[1] is not None and a[1] >= 1.0 and b[1] == 0.0 and b[0] - a[0] < 0.03:
            out.append((k, (a[0] + b[0]) / 2))
    return out


def report_clip(rows):
    n = len(rows)
    none = sum(1 for r in rows if r[1] is None)
    print(f"frames {n}, bar unreadable {none} ({none / max(1, n):.1%})")
    rs = resets(rows)
    mids = np.array([m for _k, m in rs])
    per = np.diff(mids)
    per = per[per < 0.75]                 # consecutive resets only
    if len(per):
        print(f"resets {len(rs)}; period mean {per.mean():.4f} s, median {np.median(per):.4f}, "
              f"sd {per.std():.4f}, min {per.min():.3f}, max {per.max():.3f}")
    ph, fl = [], []
    for t, f, _d, _x in rows:
        prev = mids[mids <= t]
        if f is not None and 0.0 < f < 1.0 and len(prev) and t - prev[-1] < 0.6:
            ph.append(t - prev[-1])
            fl.append(f)
    if len(fl) > 10:
        m, c = np.polyfit(fl, ph, 1)
        res = np.array(ph) - (m * np.array(fl) + c)
        print(f"phase = {m:.4f} s x fill + {c:.4f} s (full at {m + c:.4f}); residual sd {res.std():.4f}")
    clears = [k for k in range(1, n) if rows[k][2] - rows[k - 1][2] > 0.08]
    refills = [k for k in range(1, n) if rows[k][2] - rows[k - 1][2] < -0.08]
    hits = [k for k in range(1, n) if rows[k][3] > 1.0]
    rk = [k for k, _m in rs]
    if rk and clears:
        off = [min((c - r for r in rk), key=abs) for c in clears]
        print(f"clears {len(clears)}; frames from the nearest reset: "
              + ", ".join(f"{d:+d}: {off.count(d)}" for d in sorted(set(off))))
    if rk and hits:
        off = [min((h - r for r in rk), key=abs) for h in hits]
        print(f"field hits (diff > 1) {len(hits)}; on the reset frame: {off.count(0)}")
    gaps = []
    for f in refills:
        before = [c for c in clears if c < f]
        if before:
            gaps.append(rows[f][0] - rows[before[-1]][0])
    if gaps:
        g = np.array(gaps)
        print(f"refill after a clear: median {np.median(g):.3f} s, mean {g.mean():.3f}, sd {g.std():.3f}")


AGE_MAX_S = 0.5          # a screenshot older than this at arrival is not matched (< one ramp)
FILL_TOL = 0.04          # bar fills within this match
RUN_GAP_S = 0.1          # matching video frames further apart are separate bar passes


def frame_age(rows, ft, fill):
    """The screenshot's age at arrival (video time ft) from its bar fill:
    the video frames before ft (the capture cannot be later than its
    arrival), at most AGE_MAX_S earlier, showing the same fill. The fill
    repeats once per auto cycle, so matches from two passes of the bar
    (frames more than RUN_GAP_S apart) are ambiguous: None. Never negative
    (CodeRabbit F1, PR #12)."""
    near = [r for r in rows if r[1] is not None and 0.0 <= ft - r[0] <= AGE_MAX_S
            and abs(r[1] - fill) < FILL_TOL]
    if not near:
        return None
    times = sorted(r[0] for r in near)
    if any(b - a > RUN_GAP_S for a, b in zip(times, times[1:])):
        return None
    best = min(near, key=lambda r: abs(r[1] - fill))
    return ft - best[0]


MATCH_WINDOW_S = 2.0      # search the press frame this far around its host-aligned time
MATCH_FILL_W = 40.0       # score weight of a bar-fill difference (vs mean grey difference)
MATCH_AMBIGUOUS = 1.1     # a second match (>0.1 s away) within this factor: no match
CLEAR_JUMP = 0.06         # dark-share rise that marks the hand clear
LAND_MAX_S = 1.5


def press_windows(meta):
    """The video-time windows a press frame is searched in (host-aligned
    guess +- MATCH_WINDOW_S): only these frames keep a signature."""
    t0 = float(meta["host_before_record"])
    return [(float(p["frame_ts"]) - t0 - MATCH_WINDOW_S, float(p["frame_ts"]) - t0 + MATCH_WINDOW_S)
            for p in meta.get("presses", []) if "frame_ts" in p]


def match_capture(rows, sigs, img, guess):
    """Video time of a saved frame's capture: the frame within
    MATCH_WINDOW_S of `guess` whose field signature and bar fill match it
    best; None if a second, distinct match (>0.1 s away) is about as good."""
    s = signature(img)
    fill = hp.read_fill(img)
    scored = []
    for (t, f, _d, _x), sg in zip(rows, sigs):
        if sg is not None and abs(t - guess) <= MATCH_WINDOW_S:
            score = float(np.abs(sg - s).mean())
            if f is not None and fill is not None:
                score += MATCH_FILL_W * abs(f - fill)
            scored.append((score, t))
    if not scored:
        return None, None
    scored.sort()
    best = scored[0]
    rival = next((c for c in scored if abs(c[1] - best[1]) > 0.1), None)
    if rival is not None and rival[0] <= MATCH_AMBIGUOUS * best[0]:
        return None, best
    return best[1], best


def report_presses(rows, sigs, meta, clip):
    """Latency per press, in the worker's terms (docs/archive/INVERTED_HOLD.md 12):
    the phase clock stamps a frame at its arrival, so the latency it needs
    is (hand landing - press-frame capture, both in video time) - (tap_start
    - frame arrival, both host time). No host/video clock alignment enters
    (screenrecord's start-up offset is unknown); it is printed as a check."""
    t0 = float(meta["host_before_record"])
    clip = Path(clip)
    dirs = (clip.parent, clip.with_suffix(""), Path(str(clip.with_suffix("")) + "_frames"))
    lat = []
    for p in meta.get("presses", []):
        img = None
        for d in dirs:
            cand = d / str(p.get("frame", ""))
            if p.get("frame") and cand.exists():
                img = cv2.imread(str(cand))
                break
        if img is None:
            print(f"press {p.get('index')}: no saved frame")
            continue
        if "frame_ts" not in p or "tap_start" not in p:
            print(f"press {p.get('index')}: no frame_ts / tap_start")
            continue
        guess = float(p["frame_ts"]) - t0
        cap_v, best = match_capture(rows, sigs, img, guess)
        if cap_v is None:
            print(f"press {p.get('index')}: frame match ambiguous or missing")
            continue
        land = None
        for k in range(1, len(rows)):
            t = rows[k][0]
            if t > cap_v + LAND_MAX_S:
                break
            if t > cap_v and rows[k][2] - rows[k - 1][2] > CLEAR_JUMP:
                land, prev = t, rows[k - 1][0]
                break
        gap = float(p["tap_start"]) - float(p["frame_ts"])
        if land is None:
            print(f"press {p.get('index')}: capture v={cap_v:.3f}, no clear within {LAND_MAX_S} s")
            continue
        eff = land - cap_v - gap
        lat.append(eff)
        age = frame_age(rows, guess, hp.read_fill(img)) if hp.read_fill(img) not in (None, 0.0, 1.0) else None
        print(f"press {p.get('index')}: capture v={cap_v:.3f} (score {best[0]:.1f}; host-aligned guess "
              f"{guess:.3f}, offset {guess - cap_v:+.3f}), landing v={land:.3f} (+-{land - prev:.3f}), "
              f"tap_start - arrival {gap:.3f} -> latency {eff:.3f} s"
              + (f"; bar-only age {age:.3f}" if age is not None else ""))
    if lat:
        a = np.array(lat)
        print(f"latency (frame arrival clock): median {np.median(a):.3f} s, mean {a.mean():.3f}, "
              f"sd {a.std():.3f}, min {a.min():.3f}, max {a.max():.3f}, n {len(a)}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("clip")
    c.add_argument("clip")
    c.add_argument("--csv")
    p = sub.add_parser("presses")
    p.add_argument("clip")
    p.add_argument("json")
    args = ap.parse_args(argv)
    if not os.path.exists(args.clip):
        ap.error(f"no such clip: {args.clip}")
    sigs, keep, meta = None, (), None
    if args.cmd == "presses":
        with open(args.json, encoding="utf-8") as fh:
            meta = json.load(fh)
        sigs, keep = [], press_windows(meta)
    rows = scan(args.clip, sigs, keep)
    if args.cmd == "clip":
        if args.csv:
            with open(args.csv, "w", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["t", "fill", "dark", "diff"])
                w.writerows(rows)
        report_clip(rows)
        return 0
    report_clip(rows)
    report_presses(rows, sigs, meta, args.clip)
    return 0


if __name__ == "__main__":
    sys.exit(main())
