#!/usr/bin/env python3
"""tools/ci_shard.py - one shard of the Python suite, for CI.

    python -B tools/ci_shard.py SHARD TOTAL          # run shard SHARD of TOTAL (1-based)
    python -B tools/ci_shard.py SHARD TOTAL --list   # print its test files, run nothing

The test files are split so that every file is in exactly one shard and the
shards carry about the same number of test methods (`def test_` per file; no
timing table to keep). Each file is loaded the way `unittest discover -s tests`
loads it, so a shard run and a full run see the same module names.
"""
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_TEST_DEF = re.compile(r"^\s*(?:async\s+)?def test_", re.MULTILINE)


def weigh(tests_dir):
    """{file name: number of test methods} for every tests/test_*.py."""
    return {p.name: len(_TEST_DEF.findall(p.read_text(encoding="utf-8", errors="replace")))
            for p in sorted(Path(tests_dir).glob("test_*.py"))}


def split(weights, total):
    """`total` lists of file names: heaviest file first, each into the lightest
    shard so far. Depends only on the names and weights, so every shard job
    computes the same split."""
    if total < 1:
        raise ValueError("total must be at least 1")
    shards = [[] for _ in range(total)]
    loads = [0] * total
    for name in sorted(weights, key=lambda n: (-weights[n], n)):
        i = loads.index(min(loads))
        shards[i].append(name)
        loads[i] += max(weights[name], 1)
    return [sorted(s) for s in shards]


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    shard, total = int(args[0]), int(args[1])
    if not 1 <= shard <= total:
        print(f"shard {shard} is outside 1..{total}", file=sys.stderr)
        return 2
    os.chdir(ROOT)
    files = split(weigh("tests"), total)[shard - 1]
    if "--list" in argv:
        print("\n".join(files))
        return 0
    sys.path.insert(0, str(ROOT))            # as `python -m unittest` from the root
    os.environ.setdefault("OBELISK_NO_DEVICE", "1")
    loader = unittest.TestLoader()
    suite = unittest.TestSuite(loader.discover("tests", pattern=name) for name in files)
    print(f"shard {shard}/{total}: {len(files)} files, {suite.countTestCases()} tests", flush=True)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
