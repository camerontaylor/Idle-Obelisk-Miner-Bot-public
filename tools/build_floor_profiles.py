"""Build images/floors/profiles.npz from a labelled floor sweep.

Usage:
    python tools/build_floor_profiles.py SWEEP_DIR [SWEEP_DIR ...] [--crops temp/floor_samples] [--banners] [--out images/floors/profiles.npz]
    python tools/build_floor_profiles.py SWEEP_DIR [SWEEP_DIR ...] [--crops DIR] --check

Floors 45+ are collected passively by the bot in temp/floor_new/ (same
naming: fNNN_<unix time>.png and fNNN_banner.png); pass that directory after
the 2026-12-03 sweep to ship them.

SWEEP_DIR holds full 900x1600 mine frames named fNN_K.png (NN = floor,
K = sample number), e.g. the 2026-12-03 sweep: three frames per floor 1-44,
taken 4, 9 and 14 s after tapping the floor in Floor Select, bomb panel open.
Frames that are not on the mine (a menu was open) or that still show the
floor-change banner are skipped. Floor 1 has no "up" arrow, so the mine
check is skipped there.

--banners also writes images/floors/banners.npz from the fNN_banner.png
frames (the "Floor NN" box and the ore-split row per floor, half size), the
reference detect_floor.banner_diff() compares live banners with.

--crops DIR adds the samples the bot learned live (temp/floor_samples/:
fNNN_<date>_<time>_<source>.png, already the ROI crop at SAMPLE_SCALE, taken
after a Floor Select read, a floor tap or a contract read), so a shipped
profile carries them too. Once shipped they duplicate the install's learned
profiles; detect_floor.match() takes each floor's closest sample, so the
duplicates are harmless.

--check prints a leave-one-out test instead of writing: each frame is
matched against the profiles of all other frames, and the floor, the ore
pair and the confident pair decisions are counted.
"""
import argparse
import os
import re
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from features import detect_floor as df  # noqa: E402

NAME = re.compile(r"^f(\d{2,3})_(\d+)\.png$")


def load(sweep_dirs):
    sigs, skipped = {}, []
    for sweep_dir, name in ((d, n) for d in sweep_dirs for n in sorted(os.listdir(d))):
        m = NAME.match(name)
        if not m:
            continue
        floor = int(m.group(1))
        img = cv2.imread(os.path.join(sweep_dir, name))
        if img is None:
            skipped.append((name, "unreadable"))
            continue
        if floor != 1 and not df._on_mine(img):
            skipped.append((name, "not on the mine"))
            continue
        if df.banner_visible(img):
            skipped.append((name, "banner visible"))
            continue
        sig = df.signature(df.crop(img))
        if sig is not None:
            sigs.setdefault(floor, []).append(sig)
    return sigs, skipped


CROP_NAME = re.compile(r"^f(\d{3})_\d{8}_\d{6}_[a-z]+\.png$")


def load_crops(crop_dirs, sigs=None):
    """Add learned samples (ROI crops at SAMPLE_SCALE) to `sigs`. A directory
    named twice is read once: a duplicate sample would match itself in the
    --check leave-one-out test."""
    sigs = {} if sigs is None else sigs
    skipped = []
    dirs = list(dict.fromkeys(os.path.realpath(d) for d in crop_dirs))
    for crop_dir, name in ((d, n) for d in dirs for n in sorted(os.listdir(d))):
        m = CROP_NAME.match(name)
        if not m:
            continue
        part = cv2.imread(os.path.join(crop_dir, name))
        sig = df.signature(part) if part is not None else None
        if sig is None:
            skipped.append((name, "unreadable"))
            continue
        sigs.setdefault(int(m.group(1)), []).append(sig)
    return sigs, skipped


def check(sigs):
    max_dist = 0.35
    margin = 0.05
    n = top1 = pair = conf = conf_wrong = 0
    for floor, own in sigs.items():
        for i, sig in enumerate(own):
            others = {f: [x for j, x in enumerate(v) if not (f == floor and j == i)] for f, v in sigs.items()}
            ranked = df.match(sig, others)
            n += 1
            top1 += ranked[0][1] == floor
            pairs = {}
            for d, f in ranked:
                pairs.setdefault(df.pair_of(f), d)
            order = sorted((d, p) for p, d in pairs.items())
            pair += order[0][1] == df.pair_of(floor)
            if order[0][0] <= max_dist and order[1][0] - order[0][0] >= margin:
                conf += 1
                if order[0][1] != df.pair_of(floor):
                    conf_wrong += 1
                    print(f"  confident miss: floor {floor} #{i} -> pair {df.pair_floors(order[0][1])} "
                          f"({order[0][0]:.3f}, own {pairs.get(df.pair_of(floor), 1):.3f})")
    print(f"{n} frames: floor right {top1}, pair right {pair}, "
          f"confident pair decisions {conf} ({conf_wrong} wrong)")


def write_banners(sweep_dirs, out):
    floors, box, split = [], [], []
    for sweep_dir, name in ((d, n) for d in sweep_dirs for n in sorted(os.listdir(d))):
        m = re.match(r"^f(\d{2,3})_banner\.png$", name)
        img = cv2.imread(os.path.join(sweep_dir, name)) if m else None
        if img is None:
            continue
        if int(m.group(1)) in floors or df.read_banner(img) != int(m.group(1)):
            print(f"skipped {name}: no readable banner")
            continue
        b, sp = df._banner_parts(img, *df._banner_word(img)[1:])
        floors.append(int(m.group(1)))
        box.append(b)
        split.append(sp)
    np.savez_compressed(out, floors=np.array(floors, np.int16), box=np.array(box, np.uint8),
                        split=np.array(split, np.uint8))
    print(f"wrote {out}: {len(floors)} banners")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sweep_dir", nargs="+", help="sweep directories, e.g. ~/scratch/floor_samples temp/floor_new")
    ap.add_argument("--out", default=os.path.join("images", "floors", "profiles.npz"))
    ap.add_argument("--crops", action="append", default=[],
                    help="learned sample crops to add, e.g. temp/floor_samples (repeatable)")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--banners", action="store_true")
    args = ap.parse_args()
    sigs, skipped = load(args.sweep_dir)
    sigs, crop_skipped = load_crops(args.crops, sigs)
    skipped += crop_skipped
    for name, why in skipped:
        print(f"skipped {name}: {why}")
    if args.check:
        check(sigs)
        return
    df.write_npz_profiles(args.out, sigs)
    if args.banners:
        write_banners(args.sweep_dir, os.path.join(os.path.dirname(args.out), "banners.npz"))
    print(f"wrote {args.out}: {len(sigs)} floors, {sum(len(v) for v in sigs.values())} samples")


if __name__ == "__main__":
    main()
