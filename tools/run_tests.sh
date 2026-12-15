#!/bin/bash
# tools/run_tests.sh - the Python suite on a host that also runs the bot and
# the emulator (saturn). A plain full run used every core and slowed the
# emulator (2026-12-06: bot captures 0.18 -> 0.23 s, scrcpy lag). Here:
#   macOS: `taskpolicy -c utility` (low priority; TEST_CLAMP=background keeps it
#   on the efficiency cores: ~11 min instead of ~90 s);
#   elsewhere: nice 19.
#   both under nice 19; OpenCV limited to TEST_THREADS threads (default 7 of
#   saturn's 10 cores, owner 2026-12-06). Prefer named test files.
# Extra arguments go to unittest (default: discover -s tests).
cd "$(dirname "$0")/.." || exit 1
# Development hosts have no emulator: any ADB call in a test fails at once
# (core/adb_helper.adb) instead of reaching a device.
export OBELISK_NO_DEVICE=1
# The project interpreter: `uv run` uses this checkout's .venv, built from
# uv.lock (pyproject.toml) if it is missing or stale; PYTHON overrides it.
if [ -n "$PYTHON" ]; then
    PY=("$PYTHON")
elif command -v uv >/dev/null 2>&1; then
    PY=(uv run --frozen --quiet python)
else
    PY=(python3)
fi
[ $# -gt 0 ] || set -- discover -s tests
RUN=(nice -n 19)
command -v taskpolicy >/dev/null 2>&1 && RUN=(taskpolicy -c "${TEST_CLAMP:-utility}" nice -n 19)
exec "${RUN[@]}" "${PY[@]}" -B -c '
import os, sys, unittest
sys.path.insert(1, "tests")   # named modules (tests.test_x) import sibling test helpers, as under discover
import cv2
cv2.setNumThreads(int(os.environ.get("TEST_THREADS", "7")))
unittest.main(module=None, argv=["unittest"] + sys.argv[1:])
' "$@"
