"""Replay saved frames through a feature function; taps are recorded, not sent.

Experiment (docs/DEVELOPMENT_NOTES.md, "Flight recorder & replay"). Never
touches ADB: core/screen_cache and core/tapper are redirected by core/replay.
Files the feature writes go to a scratch directory (settings.TEMP_DIR).

Examples:
  # a function taking (screen, tap, sleep, log), frames from an incident bundle
  python tools/replay.py features.floors.manage_autofire temp/incidents/20261204_231500123_manual

  # the Grainbow protocol on fixture frames in this order (hold= is recorded too)
  G=tests/data/grainbow; C=tests/data/floors/autofire_on_mega.png
  python tools/replay.py features.floors.grainbow_mark $G/paused_0.png $G/paused_1.png \\
      $G/paused_2.png $G/paused_0.png $G/paused_0.png $G/paused_0.png $C $C $C $C --hold

  # a worker check that captures through core/screen_cache itself
  python tools/replay.py features.star_catcher.check_once <bundle> --no-io \\
      --state star_catcher_enabled=true --state game_running=true

Prints the result, every recorded input and the frames used as JSON.
"""
import argparse
import importlib
import json
import os
import sys
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _resolve(dotted):
    module, _, name = dotted.rpartition(".")
    return getattr(importlib.import_module(module), name)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("function", help="dotted path, e.g. features.floors.grainbow_mark")
    ap.add_argument("frames", nargs="+", help="incident bundle, directory of PNGs, or PNG files (in order)")
    ap.add_argument("--slot", help="only frames of this capture slot (required for a bundle with several "
                                   "slots) / name part (directory)")
    ap.add_argument("--loop-last", action="store_true", help="repeat the last frame instead of stopping")
    ap.add_argument("--no-io", action="store_true", help="call without (screen, tap, sleep, log)")
    ap.add_argument("--hold", action="store_true", help="also pass hold=(x, y, ms)")
    ap.add_argument("--state", action="append", default=[], metavar="NAME=JSON",
                    help="set config.app_state.NAME for the replay (JSON value)")
    args = ap.parse_args(argv)

    from core import replay
    import config.app_state as state

    if len(args.frames) == 1:
        try:
            source = replay.FrameSource.from_path(args.frames[0], slot=args.slot, loop_last=args.loop_last)
        except ValueError as exc:      # several slots in a bundle: --slot is required
            ap.error(str(exc))
    else:
        source = replay.FrameSource(args.frames, loop_last=args.loop_last)
    if not len(source):
        ap.error("no frames found")
    func = _resolve(args.function)
    patches = []
    for item in args.state:
        name, _, raw = item.partition("=")
        patches.append(mock.patch.object(state, name, json.loads(raw), create=True))
    for p in patches:
        p.start()
    try:
        out = replay.run(func, source, pass_io=not args.no_io, with_hold=args.hold)
    finally:
        for p in reversed(patches):
            p.stop()
    out["result"] = repr(out["result"]) if not isinstance(out["result"], (str, int, float, bool, type(None))) \
        else out["result"]
    print(json.dumps(out, indent=1, default=repr))
    return 0


if __name__ == "__main__":
    sys.exit(main())
