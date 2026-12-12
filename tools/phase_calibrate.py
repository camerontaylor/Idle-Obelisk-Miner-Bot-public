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
      tap_end, frame_ts, index, frame) and host_before_record align host
      time with the video (video t = host - host_before_record, which
      ignores screenrecord's start-up). For each press: the first clear
      after tap_start in the video, so tap -> landing latency; and with the
      saved press frames, the frame's bar fill matched to the video gives the
      screenshot's capture time (frame_ts - capture = screenshot age).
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


def scan(path):
    """[(t, fill, dark, diff)] per video frame (t from CAP_PROP_POS_MSEC: the
    clips have a variable frame rate)."""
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


def report_presses(rows, meta, clip):
    t0 = float(meta["host_before_record"])
    clears = [rows[k][0] for k in range(1, len(rows)) if rows[k][2] - rows[k - 1][2] > 0.08]
    lat = []
    frames_dir = Path(clip).with_suffix("")
    for p in meta.get("presses", []):
        tap = float(p["tap_start"]) - t0
        after = [c for c in clears if c >= tap]
        land = after[0] - tap if after and after[0] - tap < 1.5 else None
        age = None
        name = p.get("frame")
        img = None
        if name:
            for cand in (Path(name), frames_dir.parent / name, frames_dir / name):
                if cand.exists():
                    img = cv2.imread(str(cand))
                    break
        fill = hp.read_fill(img) if img is not None else None
        if fill is not None and 0.0 < fill < 1.0:
            age = frame_age(rows, float(p["frame_ts"]) - t0, fill)
        if land is not None:
            lat.append(land)
        print(f"press {p.get('index')}: tap {tap:.3f}  landing +{land:.3f}s" if land is not None
              else f"press {p.get('index')}: tap {tap:.3f}  no clear seen",
              f" frame age {age:.3f}s" if age is not None else "")
    if lat:
        a = np.array(lat)
        print(f"tap -> landing: median {np.median(a):.3f} s, mean {a.mean():.3f}, sd {a.std():.3f}, n {len(a)}")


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
    rows = scan(args.clip)
    if args.cmd == "clip":
        if args.csv:
            with open(args.csv, "w", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["t", "fill", "dark", "diff"])
                w.writerows(rows)
        report_clip(rows)
        return 0
    with open(args.json, encoding="utf-8") as fh:
        meta = json.load(fh)
    report_clip(rows)
    report_presses(rows, meta, args.clip)
    return 0


if __name__ == "__main__":
    sys.exit(main())
