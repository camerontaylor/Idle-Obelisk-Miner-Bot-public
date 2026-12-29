#!/usr/bin/env python3
"""Run part of the Python test suite: one lane, one shard.

Why this exists: `unittest discover` runs 4451 tests in one process, 9-14.5 min
on the CI runner, and a small merge waits for all of it. This splits the
modules into balanced shards that run as parallel CI jobs, and separates a
`slow` lane (the modules that cost minutes and, measured by mutation testing,
add little the `fast` lane does not already catch) so it can run nightly
instead of on every push.

Two rules the splitting keeps:

  * Every discovered module lands in exactly one shard of exactly one lane. A
    new `tests/test_*.py` that nobody added to the cost table still runs, with
    `DEFAULT_COST_S` assumed; `--check` fails if anything is lost or doubled.
  * Modules are never split. Sharding by module, not by class, keeps each
    module's own test order exactly as `discover` ran it, so a module whose
    tests share state inside the module is unaffected.

Usage:
    python tools/shard_tests.py --lane fast --shards 4 --shard 1
    python tools/shard_tests.py --lane slow            # one shard, the default
    python tools/shard_tests.py --check                # partition self-test
    python tools/shard_tests.py --lane fast --shards 4 --shard 1 --list
"""
import argparse
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"

# The slow lane. Each entry is here because it costs minutes and the audit of
# 2026-12-28/29 measured what it adds:
#   test_agent_jobs      244 s in CI, 36% of the run. Page-visit plumbing for
#                        agent jobs; nothing in it is on the bot's hot path.
#   test_star_*          the four labelled-star-set modules, 38 s together and
#                        heavily overlapping: each killed only 3-6 of the same
#                        12 mutants, all of them ones test_blob_list_parity
#                        also catches.
#   test_blob_list_parity  28 s pinning the optimised blob list against a copy
#                        of the pre-optimisation code. Kept whole, not trimmed:
#                        over 12 hand-written mutants of features/catcher.py
#                        its labelled-set and static-mask tests killed two
#                        ("area bound <= -> <", "cluster_min drop") that its
#                        3 s synthetic tests missed, so the slow pair earns
#                        its place -- just not on the merge path.
#   test_combos_grid     the only cover for features/policy/combos_legacy.py
#                        (8 mutants that test_combos misses), which
#                        docs/COMBO_ROWS_PLAN.md PR 5 deletes. Remove this
#                        module with that file.
#   test_archaeology     24 s of text and card reading over saved frames.
SLOW_LANE = frozenset({
    "test_agent_jobs",
    "test_archaeology",
    "test_blob_list_parity",
    "test_combos_grid",
    "test_star_dataset",
    "test_star_holdout",
    "test_star_sand",
    "test_stars",
})

# Rough seconds per module, only used to balance the shards: a wrong or
# missing number costs balance, never coverage. The starred ones were measured
# on this change's tree (ceres, 2026-12-29); the rest are the medians of 4 CI
# runs on windows-latest (2026-12-28). Re-measure with
# `tools/shard_tests.py --lane fast --shards 1 --shard 1 -vv` when the balance
# drifts; the four shards came out at 56/49/70/51 s with this table.
COST_S = {
    "test_agent_jobs": 156.0,      # * 222.8 before this change
    "test_targets": 13.1,          # * 54.9 before
    "test_currency_panel": 7.8,    # * 16.9 before
    "test_upgrade_rows": 6.7,      # * 15.2 before
    "test_game_data": 2.4,         # * 17.0 before
    "test_arch_plan": 2.1,         # * 20.1 before
    "test_star_levels": 1.3,       # * 6.9 before
    "test_autoplay": 61.9, "test_archaeology": 24.4,
    "test_blob_list_parity": 28.1, "test_combos_grid": 16.0,
    "test_transmute_hold": 14.5, "test_stars": 14.2, "test_overlay_guard": 10.7,
    "test_star_dataset": 9.0, "test_star_holdout": 9.0, "test_star_sand": 5.0,
    "test_workflows": 9.0, "test_floor_auto": 6.0, "test_challenges": 5.0,
    "test_verified_taps": 4.0, "test_prestige_safety": 3.0, "test_combos": 2.7,
    "test_watch_display": 1.2, "test_arbiter": 2.0, "test_policy_buy": 2.0,
}
DEFAULT_COST_S = 1.0

# How many parallel jobs each lane runs as. The workflow reads these numbers
# from `--check`, so the two cannot drift apart.
LANES = {"fast": 4, "slow": 1}


def discover_modules():
    """Every tests/test_*.py, as `discover` would find it."""
    return sorted(p.stem for p in TESTS.glob("test_*.py"))


def lane_of(module):
    return "slow" if module in SLOW_LANE else "fast"


def split(modules, shards):
    """Modules into `shards` buckets, the dearest first into the cheapest
    bucket so far. Deterministic: the input order breaks every tie."""
    buckets = [[] for _ in range(shards)]
    loads = [0.0] * shards
    for m in sorted(modules, key=lambda m: (-COST_S.get(m, DEFAULT_COST_S), m)):
        i = min(range(shards), key=lambda i: (loads[i], i))
        buckets[i].append(m)
        loads[i] += COST_S.get(m, DEFAULT_COST_S)
    return [sorted(b) for b in buckets], loads


def plan(lane, shards):
    modules = [m for m in discover_modules() if lane == "all" or lane_of(m) == lane]
    return split(modules, shards)


def check():
    """Every discovered module is in exactly one shard of exactly one lane."""
    found = discover_modules()
    seen = []
    for lane, shards in LANES.items():
        buckets, _ = plan(lane, shards)
        for b in buckets:
            seen.extend(b)
    missing = sorted(set(found) - set(seen))
    doubled = sorted({m for m in seen if seen.count(m) > 1})
    unknown = sorted(m for m in found if m not in COST_S)
    print(f"modules discovered: {len(found)}   placed: {len(seen)}")
    if unknown:
        print(f"no recorded cost (assumed {DEFAULT_COST_S}s): {', '.join(unknown)}")
    for lane, shards in LANES.items():
        buckets, loads = plan(lane, shards)
        for i, (b, load) in enumerate(zip(buckets, loads), 1):
            print(f"  {lane} {i}/{shards}: {load:6.1f}s  {len(b):3d} modules")
    if missing:
        print(f"MISSING from every shard: {', '.join(missing)}")
    if doubled:
        print(f"IN MORE THAN ONE SHARD: {', '.join(doubled)}")
    return 0 if not missing and not doubled else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lane", default="all", choices=("fast", "slow", "all"))
    ap.add_argument("--shards", type=int, default=1)
    ap.add_argument("--shard", type=int, default=1, help="1-based")
    ap.add_argument("--list", action="store_true", help="print the modules, run nothing")
    ap.add_argument("--check", action="store_true", help="partition self-test")
    ap.add_argument("-v", "--verbose", action="count", default=1)
    args = ap.parse_args()

    if args.check:
        return check()
    if not 1 <= args.shard <= args.shards:
        ap.error(f"--shard must be 1..{args.shards}")

    buckets, loads = plan(args.lane, args.shards)
    mine = buckets[args.shard - 1]
    print(f"lane {args.lane} shard {args.shard}/{args.shards}: {len(mine)} modules, "
          f"{loads[args.shard - 1]:.0f}s expected", flush=True)
    if args.list:
        print("\n".join(mine))
        return 0
    if not mine:
        print("nothing to run")
        return 0

    # Same as tools/run_tests.sh: tests/ on the path so a named module can
    # import its sibling helpers (test_triggers, eval_catcher).
    sys.path.insert(0, str(ROOT))
    sys.path.insert(1, str(TESTS))
    os.environ.setdefault("OBELISK_NO_DEVICE", "1")
    suite = unittest.defaultTestLoader.loadTestsFromNames([f"tests.{m}" for m in mine])
    result = unittest.TextTestRunner(verbosity=args.verbose).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
