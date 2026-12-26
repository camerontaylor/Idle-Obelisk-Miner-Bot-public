#!/usr/bin/env python3
"""Measure a Digsite recording: does tapping a crosshair cost stamina?

Reads a folder made by tools/digsite_record.py and, for every frame, the
stamina, the stage and the crosshairs on the grid
(features/arch_crosshairs.py). Prints the two numbers the question turns on:
the stamina reading before the first tap and after the last, with their
timestamps, and the stamina spent per second while crosshairs were being
tapped against while they were not.

    uv run python tools/digsite_measure.py temp/digsite_record/<folder>

Stamina is 1 per hit, so a fall in the reading counts hits. The primary
number is `extra_per_second_while_tapping`: the free-hit premise predicts the
two rates are the same, and any excess while tapping is what one tap costs.

That identity does not run backwards. If the premise holds the taps are
invisible in stamina precisely because they are free, so the tap rate cannot
also be read off the same number -- only a non-zero difference makes the tap
rate observable, and `tap_rate_from_stamina` is therefore None when the taps
look free. Do not read a "the dig runs at 1/s" conclusion out of the idle
rate and a "taps are free" conclusion out of the same figure at once.

`stretches` reports each run of consecutive tapping or idle intervals on its
own - the owner's protocol gives six - with the stamina and both clocks at its
start and end. `paired` then compares tapping stretch 1 against idle stretch 1,
2 against 2 and so on: three paired differences survive drift that a single
pooled difference does not, because drift falls on both halves of a pair but on
only one arm of a pool. `all_agree_on_sign` false means the pairs contradict
each other and the pooled number never meant anything.

A stretch's rate still reads a few percent low, because the first interval of a
tapping block has no vanish in it yet and so is not counted. Like every other
residual in this tool that direction is towards "free".

`TAP_GAP_S` counts the seconds just after a crosshair goes as "tapping", so a
few idle seconds land in the tapping bucket at every boundary. That can only
dilute the excess towards zero -- it biases towards "the taps are free", which
is the answer under test, so the bias runs the wrong way. The `strict` block
reports the same figures counting an interval as tapping only when a crosshair
went away inside it and as idle only when none went away within `TAP_GAP_S`,
discarding the rest. The strict pass tests the whole interval against each
window, not just its end, because a gap in readable frames (a tooltip, a frame
off the Digsite) can produce one interval that spans a boundary. If the two
passes disagree, the conclusion depends on the windowing and neither number
should be reported as the answer.

A dig that empties restarts at full stamina. A rise in the reading is that
restart, never a refund, and counting it as a gain would subtract from real
spending: an aggregate over a restart can report the clean answer "taps are
free" from data that says the opposite, which is the one failure mode where
a measurement is worse than none, because it carries a number. Only falls
are counted, and the restarts are reported so a reader can see they happened.
"""
import argparse
import json
import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features import arch_crosshairs as ch     # noqa: E402

# A frame counts as "tapping" when a crosshair went away since the frame
# before, which is what a landed tap looks like from the outside.
TAP_GAP_S = 3.0               # a tap's effect is credited to this much of the recording
# A rise to at least this share of the maximum (or a stage that went
# backwards) is a dig restarting; anything smaller is a mid-dig gain.
RESTART_FRACTION = 0.9


def rows(folder: Path):
    """One dict per recorded frame, in order."""
    index = folder / "frames.jsonl"
    if not index.exists():
        raise SystemExit(f"no frames.jsonl in {folder}")
    out = []
    for line in index.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        img = cv2.imread(str(folder / row["file"]))
        state = ch.read_state(img)
        cells = {(c.col, c.row) for c in ch.find(img)} if img is not None else set()
        out.append({"file": row["file"], "t": row["t"], "wall": row.get("wall"),
                    "digsite": bool(state["stamina"] is not None), "cells": cells,
                    **{k: state[k] for k in ("stage", "stamina", "stamina_max")}})
    return out


def _stretches(marks):
    """One row per run of consecutive intervals of the same kind.

    The owner's protocol is 30 s tapping, 30 s idle, three times, so this
    should come back as six tapping/idle rows (plus short `dropped` rows at the
    boundaries and a `restart` row wherever the dig refilled). Each row carries
    the stamina and both clocks at its start and end, which is the reading that
    cannot be reconstructed afterwards from a pooled total - hence building it
    before the recording rather than after (stakeholder, 2026-12-26)."""
    out = []
    for mark in marks:
        counted = mark["strict_kind"] == mark["kind"]
        if out and out[-1]["kind"] == mark["kind"]:
            row = out[-1]
            row["t_end"] = mark["after"]["t"]
            row["wall_end"] = mark["after"]["wall"]
            row["stamina_end"] = mark["after"]["stamina"]
            row["stamina_spent"] += mark["drop"]
            row["seconds"] += mark["step"]
        else:
            out.append({"kind": mark["kind"],
                        "t_start": mark["before"]["t"], "t_end": mark["after"]["t"],
                        "wall_start": mark["before"]["wall"],
                        "wall_end": mark["after"]["wall"],
                        "stamina_start": mark["before"]["stamina"],
                        "stamina_end": mark["after"]["stamina"],
                        "stage_start": mark["before"]["stage"],
                        "stamina_spent": mark["drop"], "seconds": mark["step"],
                        "counted_spent": 0, "counted_seconds": 0.0})
            row = out[-1]
        if counted:
            row["counted_spent"] += mark["drop"]
            row["counted_seconds"] += mark["step"]
    for row in out:
        row["seconds"] = round(row["seconds"], 2)
        row["counted_seconds"] = round(row["counted_seconds"], 2)
        # The rate comes from the intervals the strict pass accepts, so a
        # stretch's own figure carries neither the boundary smear nor drift.
        row["per_second"] = (round(row["counted_spent"] / row["counted_seconds"], 3)
                             if row["counted_seconds"] else None)
        for key in ("t_start", "t_end"):
            row[key] = round(row[key], 2)
    return out


def _paired(stretches):
    """Tapping stretch 1 against idle stretch 1, 2 against 2, and so on.

    Consecutive stretches of opposite kind with nothing excluded between them,
    so the two halves of a pair are always neighbours in time. Three paired differences say much more than
    one pooled difference: drift
    from any source - a slower emulator, a different dig stage, CPU load that
    rises over the recording - falls on both halves of each pair, where in a
    pooled reading it falls on whichever arm came later. If the pairs disagree
    with each other, the pooled number never meant anything and must not be
    reported as though it did."""
    # Pair on adjacency in time, not on index. Zipping the i-th tapping
    # stretch with the i-th idle one assumes they alternate; on the owner's
    # irregular recording of 2026-12-26 (37 tapping against 33 idle) the two
    # indices drifted apart until pair 11 compared stretches a minute apart,
    # which defeats the whole point of pairing. A clean 30/30 protocol hides
    # the bug, because there the two orderings agree.
    #
    # An unusable stretch - a gain, a restart, a `dropped` run, or one with no
    # rate - is a BARRIER and not a gap to close over. Filtering those out and
    # then pairing neighbours in the filtered list re-creates the same defect
    # in a new disguise: [tap A, idle A, gain, tap B, idle B] would yield an
    # idle A / tap B comparison spanning the very interval that was excluded
    # (CodeRabbit, PR #213). Two pairs is the right answer there, not three.
    pairs = []
    prev = None
    for row in stretches:
        if (row["kind"] not in ("while_tapping", "while_idle")
                or row["per_second"] is None):
            prev = None                 # the run of neighbours ends here
            continue
        if prev is not None and prev["kind"] != row["kind"]:
            tap, idle = (prev, row) if prev["kind"] == "while_tapping" else (row, prev)
            pairs.append({"tapping_per_second": tap["per_second"],
                          "idle_per_second": idle["per_second"],
                          "extra_per_second": round(tap["per_second"] - idle["per_second"], 3),
                          "apart_s": round(abs(tap["t_start"] - idle["t_start"]), 2),
                          "tapping_from": tap["wall_start"], "idle_from": idle["wall_start"]})
        prev = row
    out = {"pairs": pairs, "count": len(pairs)}
    if pairs:
        extras = [p["extra_per_second"] for p in pairs]
        out["median_extra_per_second"] = sorted(extras)[len(extras) // 2]
        # Every pair pointing the same way is the result; a split is a warning.
        out["all_agree_on_sign"] = (all(e > 0 for e in extras)
                                    or all(e <= 0 for e in extras))
    return out


def summarise(frames):
    """The answer, as far as the frames carry it."""
    seen = [f for f in frames if f["stamina"] is not None]
    out = {"frames": len(frames), "frames_on_digsite": len(seen),
           "first": None, "last": None, "spent": 0, "elapsed_s": 0.0,
           "gone": 0, "while_tapping": {}, "while_idle": {}, "restarts": 0,
           "gains": 0, "gained": 0,
           "taps_look_free": None, "tap_rate_from_stamina": None,
           "extra_per_second_while_tapping": None, "stretches": [],
           "paired": {"pairs": [], "count": 0}}
    if len(seen) < 2:
        out["note"] = "not enough readable Digsite frames"
        return out
    out["first"] = {k: seen[0][k] for k in ("t", "wall", "stamina", "stamina_max", "stage")}
    out["last"] = {k: seen[-1][k] for k in ("t", "wall", "stamina", "stamina_max", "stage")}
    out["elapsed_s"] = round(seen[-1]["t"] - seen[0]["t"], 2)
    # When did a crosshair go away? Those moments mark the tapping stretches.
    gone_at = []
    for before, after in zip(seen, seen[1:]):
        if before["cells"] - after["cells"]:
            gone_at.append(after["t"])
    out["gone"] = len(gone_at)
    buckets = {"while_tapping": [0, 0.0], "while_idle": [0, 0.0]}
    strict = {"while_tapping": [0, 0.0], "while_idle": [0, 0.0], "dropped": [0, 0.0]}
    marks = []                            # one row per interval, for `stretches`
    for before, after in zip(seen, seen[1:]):
        step = after["t"] - before["t"]
        drop = before["stamina"] - after["stamina"]
        if drop < 0:
            # Two different things raise the reading, and calling both
            # "restart" discarded a third of one recording (2026-12-26): an
            # emptied dig refills to full and resets the stage, but **Flurry
            # returns stamina when it fires** (upgrade row 22,
            # `FlurryStaminaGain+1,FlurryCooldown-1s`, 10/10 on this account),
            # giving 35 gains of +6 or +7 in one 340 s recording with the
            # stage and the maximum unchanged. Those gains are not crosshair
            # refunds: they fell within 3 s of a crosshair disappearing 32%
            # of the time against a 35% baseline.
            refill = (after["stamina"] >= RESTART_FRACTION * (after["stamina_max"] or 0)
                      or (before["stage"] or 0) > (after["stage"] or 0))
            kind = "restart" if refill else "gain"
            out["restarts" if refill else "gains"] += 1
            out["gained"] += 0 if refill else -drop
            marks.append({"before": before, "after": after, "kind": kind,
                          "strict_kind": kind, "drop": 0, "step": step})
            continue
        out["spent"] += drop
        near = any(abs(after["t"] - g) <= TAP_GAP_S for g in gone_at)
        key = "while_tapping" if near else "while_idle"
        buckets[key][0] += drop
        buckets[key][1] += step
        # Strict pass: an interval counts as tapping only when a crosshair went
        # away inside it, as idle only when the whole interval lies outside
        # every tap window, and is discarded in between. See `strict` in the
        # docstring. `near` above tests only the interval's end, so an interval
        # that spans a window boundary - which a gap in readable frames
        # produces - would otherwise land in the strict idle baseline with
        # tap-contaminated seconds in it (CodeRabbit, PR #201).
        overlaps = any(g - TAP_GAP_S <= after["t"] and before["t"] <= g + TAP_GAP_S
                       for g in gone_at)
        if after["t"] in gone_at:
            skey = "while_tapping"
        elif not overlaps:
            skey = "while_idle"
        else:
            skey = "dropped"
        strict[skey][0] += drop
        strict[skey][1] += step
        # `key` is the loose classification and segments the recording into
        # stretches; `skey` is the strict one and supplies their rates. Using
        # the strict kind to segment would cut a tapping block into alternating
        # slivers, because only the intervals a crosshair actually vanished in
        # count as strict tapping.
        marks.append({"before": before, "after": after, "kind": key,
                      "strict_kind": skey, "drop": drop, "step": step})
    for key, (spent, seconds) in buckets.items():
        out[key] = {"stamina_spent": spent, "seconds": round(seconds, 2),
                    "per_second": round(spent / seconds, 3) if seconds else None}
    out["strict"] = {k: {"stamina_spent": spent, "seconds": round(seconds, 2),
                         "per_second": round(spent / seconds, 3) if seconds else None}
                     for k, (spent, seconds) in strict.items()}
    sa, sb = out["strict"]["while_tapping"]["per_second"], out["strict"]["while_idle"]["per_second"]
    out["strict"]["extra_per_second_while_tapping"] = (
        round(sa - sb, 3) if sa is not None and sb is not None else None)
    out["stretches"] = _stretches(marks)
    out["paired"] = _paired(out["stretches"])
    free = None
    a, b = out["while_tapping"]["per_second"], out["while_idle"]["per_second"]
    if a is not None and b is not None and b > 0:
        free = bool(abs(a - b) / b < 0.15)       # within noise of the same rate
        out["extra_per_second_while_tapping"] = round(a - b, 3)
        # A tap costs 1 stamina or nothing, so the excess is the tap rate --
        # but only when there is an excess. When the taps look free they are
        # unobservable here by construction, and a number would be invented.
        out["tap_rate_from_stamina"] = None if free else round(a - b, 3)
    out["taps_look_free"] = free
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path)
    parser.add_argument("--csv", action="store_true", help="also write frames.csv beside the frames")
    args = parser.parse_args(argv)
    frames = rows(args.folder)
    if args.csv:
        with open(args.folder / "frames.csv", "w") as out:
            out.write("file,t,wall,stage,stamina,stamina_max,crosshairs\n")
            for f in frames:
                out.write(f"{f['file']},{f['t']},{f['wall']},{f['stage']},"
                          f"{f['stamina']},{f['stamina_max']},{len(f['cells'])}\n")
    print(json.dumps(summarise(frames), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
