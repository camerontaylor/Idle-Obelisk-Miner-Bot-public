"""Build images/floors/profiles.json from a labelled floor sweep.

Usage:
    python tools/build_floor_profiles.py SWEEP_DIR [--out images/floors/profiles.json]
    python tools/build_floor_profiles.py SWEEP_DIR --check

SWEEP_DIR holds full 900x1600 mine frames named fNN_K.png (NN = floor,
K = sample number), e.g. the 2026-12-03 sweep: three frames per floor 1-44,
taken 4, 9 and 14 s after tapping the floor in Floor Select, bomb panel open.
Frames that are not on the mine (a menu was open) or that still show the
floor-change banner are skipped. Floor 1 has no "up" arrow, so the mine
check is skipped there.

--check prints a leave-one-out test instead of writing: each frame is
matched against the profiles of all other frames, and the floor, the ore
pair and the confident pair decisions are counted.
"""
import argparse
import json
import os
import re
import sys

import cv2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from features import detect_floor as df  # noqa: E402

NAME = re.compile(r"^f(\d{2,3})_(\d+)\.png$")


def load(sweep_dir):
    sigs, skipped = {}, []
    for name in sorted(os.listdir(sweep_dir)):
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


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("sweep_dir")
    ap.add_argument("--out", default=os.path.join("images", "floors", "profiles.json"))
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    sigs, skipped = load(args.sweep_dir)
    for name, why in skipped:
        print(f"skipped {name}: {why}")
    if args.check:
        check(sigs)
        return
    data = df.profiles_json(sigs)
    data["source"] = os.path.basename(os.path.normpath(args.sweep_dir))
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))
    print(f"wrote {args.out}: {len(sigs)} floors, {sum(len(v) for v in sigs.values())} samples")


if __name__ == "__main__":
    main()
