"""Score the star detector (features/catcher.py) on the labelled star sets.

Usage:
    python tools/eval_catcher.py                       # catcher.STAR
    python tools/eval_catcher.py --spec '{"tol_px": 25}'   # STAR with overrides
    python tools/eval_catcher.py --sweep               # grid in SWEEP below
    python tools/eval_catcher.py --raw DIR             # also count hits on
                                                       # unlabelled sets in DIR

Dataset: tests/data/stars/ (see labels.json "_meta"). Each set is three
frames of the mine; stored as crops of the star field with every pixel that
cannot pass a gold spec (sat < 80 or val < 160) blacked out, which leaves
the detector's result unchanged. Sets with a "frames" key reference full
frames elsewhere (the tests/data/catcher fixtures). Labels are star centres
in frame 2; "dt" is the burst's frame spacing (from the near-miss log line).
A sweep over the full grid takes a few minutes.

A detection (aimed with lead 0, so at the frame-2 position) within MATCH_PX
of a labelled star is a true positive; one near an "optional" point (a star
only partly visible, a super star) is ignored; any other is a false
positive. Recall = found stars / labelled stars.
"""
import argparse
import glob
import itertools
import json
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from features import catcher  # noqa: E402

DATA = os.path.join(ROOT, "tests", "data", "stars")
MATCH_PX = 60

# --sweep grid (keys are spec overrides; see catcher.moving_targets)
SWEEP = {
    "hue": [(15, 34), (16, 34), (18, 34)],
    "core_hue": [(24, 34)],
    "core_min": [0, 400],
    "val": [200],
    "cluster": [60, 70, 80],
    "area": [(400, 9000), (400, 12000)],
    "target_area": [2000, 2500],
    "tol_px": [30, 35, 40, 45],
    "tol_rel": [0.35, 0.6],
    "area_ratio": [(0.3, 3.3)],
    "speed": [(40, 200)],
    "static_drop": [True],
    "edge_pairs": [True],
    "skip_crate": [True],
}


def load(data=DATA):
    """{name: {"frames": [3 BGR 900x1600], "times": [0, dt, 2dt], label...}}"""
    with open(os.path.join(data, "labels.json"), encoding="utf-8") as fh:
        doc = json.load(fh)
    ox, oy = doc["_meta"]["origin"]
    w, h = doc["_meta"]["size"]
    sets = {}
    for name, lab in doc["sets"].items():
        frames = []
        for i in range(3):
            if lab.get("frames"):   # full frames elsewhere (path relative to the data folder)
                frames.append(cv2.imread(os.path.join(data, f"{lab['frames']}_{i}.png")))
                continue
            crop = cv2.imread(os.path.join(data, f"{name}_{i}.png"))
            full = np.zeros((h, w, 3), np.uint8)
            hud = os.path.join(data, f"{name}_hud_{i}.png")
            if os.path.exists(hud):   # HUD strip kept in colour: lets the screen guard run
                strip = cv2.imread(hud)
                full[640:640 + strip.shape[0], 760:760 + strip.shape[1]] = strip
                lab = dict(lab, guard=True)
            view = full[oy:oy + crop.shape[0], ox:ox + crop.shape[1]]
            view[crop.any(axis=2)] = crop[crop.any(axis=2)]
            frames.append(full)
        dt = float(lab.get("dt") or 0.43)
        sets[name] = dict(lab, frames=frames, times=[0.0, dt, 2 * dt])
    return sets


def load_raw(folder, default_dt=0.43):
    """Unlabelled sets <name>_0..2.png in a folder (e.g. temp/catch_debug)."""
    sets = {}
    for f in sorted(glob.glob(os.path.join(folder, "*_0.png"))):
        base = f[:-6]
        frames = [cv2.imread(f"{base}_{i}.png") for i in range(3)]
        if any(x is None for x in frames):
            continue
        sets[os.path.basename(base)] = {"frames": frames, "times": [0.0, default_dt, 2 * default_dt],
                                        "stars": None, "optional": []}
    return sets


_BLOB_KEYS = ("hue", "core_hue", "not_hue", "sat", "val", "cluster", "cluster_min", "static_drop", "field")


def _blobs(s, spec):
    """frame_blobs of a set, cached per colour/cluster settings (the area
    filter is applied afterwards, as in catcher._blob_list)."""
    key = repr([(k, spec.get(k)) for k in _BLOB_KEYS])
    cache = s.setdefault("_cache", {})
    if key not in cache:
        cache[key] = catcher.frame_blobs(s["frames"], dict(spec, area=(0, 10 ** 9)))
    lo, hi = spec["area"]
    return [[b for b in f if lo <= b[2] <= hi] for f in cache[key]]


def detect(s, spec):
    if s.get("guard") and not catcher.burst_on_mine(s["frames"]):
        return []
    return catcher.moving_targets(s["frames"], spec, lead=0.0, exclude=catcher.STAR_EXCLUDE, times=s["times"],
                                  blobs=_blobs(s, spec))


def _near(p, pts, r=MATCH_PX):
    return any((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 <= r * r for q in pts)


def evaluate(sets, spec):
    """Counts and per-set detail for one spec."""
    tp = fn = fp = 0
    fps, misses = [], []
    neg_sets = neg_fp_sets = 0
    for name, s in sets.items():
        hits = detect(s, spec)
        stars = s["stars"] or []
        found = [q for q in stars if _near(q, hits)]
        tp += len(found)
        missed = [q for q in stars if q not in found]
        fn += len(missed)
        if missed:
            misses.append((name, missed))
        bad = [p for p in hits if not _near(p, stars) and not _near(p, s.get("optional", []))]
        fp += len(bad)
        if bad:
            fps.append((name, bad))
        if not stars:
            neg_sets += 1
            neg_fp_sets += bool(bad)
    stars = tp + fn
    return {"tp": tp, "fn": fn, "fp": fp, "stars": stars,
            "recall": tp / stars if stars else 1.0,
            "precision": tp / (tp + fp) if tp + fp else 1.0,
            "neg_sets": neg_sets, "neg_fp_sets": neg_fp_sets, "fps": fps, "misses": misses}


def make_spec(overrides=None, base=None):
    spec = dict(base or catcher.STAR)
    for k, v in (overrides or {}).items():
        spec[k] = tuple(v) if isinstance(v, list) else v
    return spec


def _line(r):
    return (f"recall {r['tp']}/{r['stars']} = {r['recall']:.2f}  precision {r['precision']:.2f}  "
            f"FP {r['fp']} (negative sets with FP {r['neg_fp_sets']}/{r['neg_sets']})")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--spec", default="{}", help="JSON overrides for catcher.STAR")
    ap.add_argument("--sweep", action="store_true", help="grid search over SWEEP (plus --spec)")
    ap.add_argument("--raw", help="folder of unlabelled sets: count hits per set")
    ap.add_argument("--data", default=DATA)
    a = ap.parse_args(argv)
    sets = load(a.data)
    over = json.loads(a.spec)
    if a.sweep:
        rows = []
        keys = list(SWEEP)
        for combo in itertools.product(*(SWEEP[k] for k in keys)):
            o = dict(over, **dict(zip(keys, combo)))
            r = evaluate(sets, make_spec(o))
            rows.append((r["fp"], -r["tp"], o, r))
        rows.sort(key=lambda x: (x[0] > 0, x[1], x[0]))
        for _fp, _tp, o, r in rows[:25]:
            print(_line(r), json.dumps(o))
        return 0
    spec = make_spec(over)
    r = evaluate(sets, spec)
    print(f"{len(sets)} sets: " + _line(r))
    for name, pts in r["misses"]:
        print("  missed", name, pts)
    for name, pts in r["fps"]:
        print("  FALSE POSITIVE", name, pts)
    if a.raw:
        raw = load_raw(a.raw)
        hits = {n: detect(s, spec) for n, s in raw.items()}
        hit = {n: h for n, h in hits.items() if h}
        print(f"raw {a.raw}: {len(hit)}/{len(raw)} sets with hits")
        for n, h in hit.items():
            print("  hit", n, h)
    return 0


if __name__ == "__main__":
    sys.exit(main())
