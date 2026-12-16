"""On-rock Transmuter-mark detector, command line (read only).

The detector itself is features/transmute_marks.py (count_marks, classify,
MARKED_MIN and its calibration); this tool only runs it over saved frames.

Usage:
  python tools/mark_detector.py count FRAME.png [...]
  python tools/mark_detector.py presses CAPTURE_DIR
      CAPTURE_DIR holds <ts>.png frames and <ts>.press markers (written by
      the fast-test driver); for every press the last frame before it is
      classified as marked / unmarked (the set that press cleared).
  python tools/mark_detector.py labels FRAME.png [...]
      the zone-independent count (count_labels: Transmuter value labels).
  python tools/mark_detector.py track grpc SECS [--save DIR]
  python tools/mark_detector.py track video CLIP.mp4 [--save DIR]
      per auto-fire clear (timer-bar reset, features/hold_phase.read_fill):
      the label count on the last frame before it (marked at >=
      LABELS_MARKED_MIN) and whether the Fire button showed a press during
      that tick. grpc reads the emulator's screenshot stream (read only; run
      from the bot checkout with its venv); --save keeps each scored field.
"""
import argparse
import glob
import os
import sys
from collections import Counter
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from features.transmute_marks import (  # noqa: E402  (after the path fix)
    AREA, HUE, LABEL_ROI, LABELS_MARKED_MIN, MARKED_MIN, ROI, SAT_MIN, TWICE_MIN, VAL_MIN, classify,
    count_labels, count_marks, labels_marked)

__all__ = ["AREA", "HUE", "LABELS_MARKED_MIN", "MARKED_MIN", "ROI", "SAT_MIN", "TWICE_MIN", "VAL_MIN", "classify", "count_marks",
           "count_labels", "presses", "track", "main"]

FIRE_ROI = (605, 1385, 715, 1450)    # the bomb panel's Fire button (a press shows ~160 ms)
FIRE_DIFF = 15                       # mean abs difference from the idle button that counts as pressed
FIRE_REF_FRAMES = 60                 # frames whose median is the idle button


def presses(directory):
    """[(press ts, last frame ts before it, count, class)] for a capture dir."""
    frames = sorted(float(os.path.basename(f)[:-4]) for f in glob.glob(os.path.join(directory, "*.png")))
    marks = sorted(float(os.path.basename(f)[:-6]) for f in glob.glob(os.path.join(directory, "*.press")))
    out = []
    for p in marks:
        before = [f for f in frames if f <= p]
        if not before:
            continue
        img = cv2.imread(os.path.join(directory, f"{before[-1]:.3f}.png"))
        c = count_marks(img)
        out.append((p, before[-1], c, classify(c)))
    return out


def frames_grpc(seconds, serial="emulator-5554"):
    """(monotonic ts, frame) from the emulator's gRPC screenshot stream (read only)."""
    import time
    from core import emu_grpc
    client = emu_grpc.get_client(serial)
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        img = client.screenshot()
        yield time.monotonic(), img


def frames_video(path):
    """(video ts, frame) from a screen recording."""
    cap = cv2.VideoCapture(str(path))
    while True:
        ok, img = cap.read()
        if not ok:
            break
        yield cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0, img
    cap.release()


def track(frames, save=None, out=print):
    """[(clear ts, labels, marked, tap seen)] for every auto-fire clear in
    `frames` ((ts, 900x1600 frame) pairs): the label count on the last frame
    before the bar reset, and whether the Fire button looked pressed during
    that tick (None until FIRE_REF_FRAMES frames have set the idle button)."""
    import numpy as np
    from features import hold_phase
    fx1, fy1, fx2, fy2 = FIRE_ROI
    ref_frames, ref, pressed, prev, rows = [], None, False, None, []
    for ts, img in frames:
        if img is None or img.shape[:2] != (1600, 900):
            continue
        button = img[fy1:fy2, fx1:fx2].astype(np.float32)
        if ref is None:
            ref_frames.append(button)
            if len(ref_frames) >= FIRE_REF_FRAMES:
                ref = np.median(np.stack(ref_frames), axis=0)
        elif float(np.abs(button - ref).mean()) > FIRE_DIFF:
            pressed = True
        fill = hold_phase.read_fill(img)
        if prev is not None and fill is not None and prev[1] is not None and fill < prev[1] - 0.5:
            n = count_labels(prev[2])
            tap = pressed if ref is not None else None
            rows.append((prev[0], n, labels_marked(n), tap))
            out(f"{prev[0]:12.3f} clear {len(rows) - 1:4d}: {n:2d} label(s) "
                f"{'marked  ' if labels_marked(n) else 'unmarked'} tap {'-' if tap is None else 'yes' if tap else 'no'}")
            if save:
                x1, y1, x2, y2 = LABEL_ROI
                cv2.imwrite(os.path.join(save, f"clear{len(rows) - 1:04d}_{n}.png"), prev[2][y1:y2, x1:x2])
            pressed = False
        prev = (ts, fill, img)
    if rows:
        marked = sum(1 for r in rows if r[2])
        tapped = [r for r in rows if r[3] is not None]
        gaps = sorted(b[0] - a[0] for a, b in zip(rows, rows[1:]))
        out(f"\n{len(rows)} clears, {marked} marked ({marked / len(rows):.0%})"
            + (f"; tap seen on {sum(1 for r in tapped if r[3])}/{len(tapped)} ticks, "
               f"marked without a tap {sum(1 for r in tapped if r[2] and not r[3])}, "
               f"tapped but unmarked {sum(1 for r in tapped if r[3] and not r[2])}" if tapped else "")
            + (f"; median clear gap {gaps[len(gaps) // 2] * 1000:.0f} ms" if gaps else ""))
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("count")
    c.add_argument("frames", nargs="+")
    p = sub.add_parser("presses")
    p.add_argument("directory")
    lab = sub.add_parser("labels")
    lab.add_argument("frames", nargs="+")
    tr = sub.add_parser("track")
    tr.add_argument("source", choices=("grpc", "video"))
    tr.add_argument("arg", help="seconds (grpc) or the clip (video)")
    tr.add_argument("--save", help="directory for each scored pre-clear field")
    args = ap.parse_args(argv)
    if args.cmd == "labels":
        for f in args.frames:
            n = count_labels(cv2.imread(f))
            print(f"{n:3d} {'marked' if labels_marked(n) else 'unmarked':9s} {f}")
        return
    if args.cmd == "track":
        if args.save:
            os.makedirs(args.save, exist_ok=True)
        frames = frames_grpc(float(args.arg)) if args.source == "grpc" else frames_video(args.arg)
        track(frames, args.save)
        return
    if args.cmd == "count":
        for f in args.frames:
            n = count_marks(cv2.imread(f))
            print(f"{n:3d} {classify(n):9s} {f}")
        return
    res = presses(args.directory)
    for ts, fts, n, cls in res:
        print(f"press {ts:.3f}  frame -{ts - fts:.2f}s  {n:3d}  {cls}")
    counts = Counter("unmarked" if r[3] == "unmarked" else "marked" for r in res)
    gaps = [b[0] - a[0] for a, b in zip(res, res[1:])]
    if res:
        print(f"\n{len(res)} presses, mean gap {sum(gaps) / max(1, len(gaps)):.2f} s: "
              f"marked {counts['marked']} ({counts['marked'] / len(res):.0%}), "
              f"unmarked {counts['unmarked']} ({counts['unmarked'] / len(res):.0%})")


if __name__ == "__main__":
    sys.exit(main())
