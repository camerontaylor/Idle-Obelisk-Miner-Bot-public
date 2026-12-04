"""Turn a flight-recorder incident bundle into a regression test (experiment).

docs/DEVELOPMENT_NOTES.md, "Incident -> test". Never touches ADB: the frames
replay through core/replay.

  python tools/incident_to_test.py <bundle_dir> <target> [--slot wf_scr]
         [--name NAME] [--frames N] [--loop-last]
  python tools/incident_to_test.py --bless NAME        # accept new behaviour

`target` is `module:function` (a function taking (screen, tap, sleep, log))
or `workflow:<slug>` (the workflow's step list from config/config_workflows.py
through features.workflows._run_workflow, with replay IO, no real sleeping).

It writes tests/data/incidents/<name>/ (case.json: target, frames, times and
the scalar config.app_state fields of the bundle; frames/NN.png: the bundle
frames of the slot, uncropped; golden.json: the observed result, taps and
workflow log lines, match scores masked) and tests/test_incident_<name>.py, which replays the case
and compares with the golden. When the code changes on purpose, run `--bless`.

Frames: for a workflow target the frames of the slot captured since the last
"[WF:<slug>] starting" line of the bundle's log (the run that failed), at most
the last N; for a function the last N (default 10). The frames are copied
unmodified (the code under test is template matching at fixed pixels, so no
crop or rescale is safe). Over 3 MB in total warns. The frame sets here are
small; git ignores *.json and *_scr.*, so add the data with `git add -f`.

Replayed taps are exact: workflow jitter is forced to 0. `--loop-last` repeats
the last frame when the frames run out (a retry after the bundle ended then
sees the screen as it was at the end).
"""
import argparse
import copy
import importlib
import json
import re
import shutil
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DATA = ROOT / "tests" / "data" / "incidents"
MAX_BYTES = 3 * 1024 * 1024
DEFAULT_FUNCTION_FRAMES = 10
_SCALARS = (bool, int, float, str, type(None))


# ---------------------------------------------------------------------------
# building a case from a bundle
# ---------------------------------------------------------------------------

def _slug_name(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _scalar_state(path):
    """Scalar and simple list/dict fields of the bundle's state.json."""
    try:
        snap = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in snap.items() if isinstance(v, _SCALARS + (list, dict))}


def _workflow_start(bundle, slug):
    """Timestamp of the last '[WF:<slug>] starting' log line, or None."""
    start = None
    try:
        for line in (bundle / "log.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if f"[WF:{slug}] starting" in str(row.get("msg", "")):
                start = float(row["ts"])
    except OSError:
        pass
    return start


def build(bundle, target, slot=None, name=None, frames=None, loop_last=False):
    bundle = Path(bundle)
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    rows = manifest.get("frames", [])
    slots = sorted({r.get("slot") for r in rows})
    slot = slot or ("wf_scr" if target.startswith("workflow:") and "wf_scr" in slots else None)
    if slot is None:
        if len(slots) != 1:
            raise SystemExit(f"bundle holds several slots {slots}: choose one with --slot")
        slot = slots[0]
    picked = [r for r in rows if r.get("slot") == slot]
    start = None
    if target.startswith("workflow:"):
        start = _workflow_start(bundle, target.split(":", 1)[1])
        if start is not None:
            picked = [r for r in picked if float(r["ts"]) >= start]
    limit = frames if frames else (None if start is not None else DEFAULT_FUNCTION_FRAMES)
    if limit:
        picked = picked[-limit:]
    if not picked:
        raise SystemExit(f"no frames of slot {slot!r} in {bundle}")
    name = _slug_name(name or f"{target.split(':', 1)[-1]}_{manifest.get('time', bundle.name)}")
    out = DATA / name
    if out.exists():
        shutil.rmtree(out)
    (out / "frames").mkdir(parents=True)
    files = []
    for i, r in enumerate(picked):
        dest = f"frames/f{i:02d}.png"
        shutil.copyfile(bundle / r["file"], out / dest)
        files.append({"file": dest, "ts": float(r["ts"])})
    size = sum((out / f["file"]).stat().st_size for f in files)
    if size > MAX_BYTES:
        print(f"WARNING: frames total {size / 1e6:.1f} MB (> {MAX_BYTES / 1e6:.0f} MB): "
              f"use --frames N to keep fewer", file=sys.stderr)
    case = {"name": name, "target": target, "slot": slot, "loop_last": bool(loop_last),
            "source": {"bundle": bundle.name, "reason": manifest.get("reason"),
                       "detail": manifest.get("detail"), "workflow_start": start},
            "frames": files, "state": _scalar_state(bundle / "state.json")}
    (out / "case.json").write_text(json.dumps(case, indent=1), encoding="utf-8")
    golden = observe(out)
    (out / "golden.json").write_text(json.dumps(golden, indent=1), encoding="utf-8")
    test = ROOT / "tests" / f"test_incident_{name}.py"
    test.write_text(TEST_TEMPLATE.format(name=name, source=bundle.name, target=target,
                                         reason=manifest.get("reason")), encoding="utf-8")
    print(f"case   {out.relative_to(ROOT)}  ({len(files)} frame(s), {size / 1e3:.0f} KB)")
    print(f"test   {test.relative_to(ROOT)}")
    print(f"golden result={golden['result']!r} taps={golden['taps']} exhausted={golden['exhausted']}")
    print("add with: git add -f tests/data/incidents/%s tests/test_incident_%s.py" % (name, name))
    return out


# ---------------------------------------------------------------------------
# running a case
# ---------------------------------------------------------------------------

def _state_patches(state_fields):
    import config.app_state as state
    patches = []
    for key, value in state_fields.items():
        if not hasattr(state, key):
            continue
        current = getattr(state, key)
        # only plain values; a lock or object the snapshot stored as its repr is not restorable
        if type(current) not in _SCALARS + (list, dict) or \
                isinstance(current, (bool, int, float)) != isinstance(value, (bool, int, float)):
            continue
        patches.append(mock.patch.object(state, key, copy.deepcopy(value)))
    return patches


def _resolve(path):
    module, _, func = path.partition(":")
    return getattr(importlib.import_module(module), func)


def observe(case_dir):
    """Replay the case and return what happened as a JSON-friendly dict."""
    from core import replay, screen_cache, tapper
    import config.settings as s

    case_dir = Path(case_dir)
    case = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
    source = replay.FrameSource([str(case_dir / f["file"]) for f in case["frames"]],
                                loop_last=case.get("loop_last", False),
                                times=[f["ts"] for f in case["frames"]])
    target = case["target"]

    def _no_adb(*_a, **_k):
        raise AssertionError("ADB must not be called during a replay")

    patches = _state_patches(case.get("state", {}))
    patches += [mock.patch.object(screen_cache, "adb", _no_adb), mock.patch.object(tapper, "adb", _no_adb),
                mock.patch.object(s, "WORKFLOWS_TAP_JITTER_PX", 0)]
    wf_log = []
    if target.startswith("workflow:"):
        from features import workflows
        import config.config_workflows as cfg_wf
        slug = target.split(":", 1)[1]
        wf = copy.deepcopy(cfg_wf.WORKFLOWS[slug])
        patches += [mock.patch.object(workflows, "bot_log", lambda msg, level="TXT": wf_log.append(str(msg))),
                    mock.patch.object(workflows, "is_game_running", lambda *a, **k: True)]
    for p in patches:
        p.start()
    try:
        with replay.Replay(source) as rp:
            if target.startswith("workflow:"):
                patches_rt = [mock.patch.object(workflows, "_interruptible_sleep", rp.sleep)]
                for p in patches_rt:
                    p.start()
                workflows._cancel_evt.clear()
                workflows._stop_evt.clear()
                exhausted = False
                try:
                    result = workflows._run_workflow(slug, wf, manual=True)
                except replay.FramesExhausted as exc:
                    result, exhausted = f"frames exhausted: {exc}", True
                finally:
                    for p in reversed(patches_rt):
                        p.stop()
                out = {"result": result, "taps": [list(t) for t in rp.taps], "exhausted": exhausted,
                       "frames_used": list(rp.source.used), "virtual_s": round(rp.clock, 3)}
                # FramesExhausted raised inside a step is also logged as a step failure
                out["wf_log"] = [re.sub(r"score=[0-9.]+", "score=*", m) for m in wf_log if m.startswith("[WF")]
            else:
                exhausted = False
                try:
                    result = _resolve(target)(rp.screen, rp.tap, rp.sleep, rp.log)
                except replay.FramesExhausted as exc:
                    result, exhausted = f"frames exhausted: {exc}", True
                out = {"result": result if isinstance(result, _SCALARS) else repr(result),
                       "taps": [list(t) for t in rp.taps], "exhausted": exhausted,
                       "frames_used": list(rp.source.used), "virtual_s": round(rp.clock, 3),
                       "log": list(rp.logs)}
    finally:
        for p in reversed(patches):
            p.stop()
    return json.loads(json.dumps(out))


def check(name):
    """Used by the generated test: (observed, golden)."""
    case_dir = DATA / name
    golden = json.loads((case_dir / "golden.json").read_text(encoding="utf-8"))
    return observe(case_dir), golden


def bless(name):
    case_dir = DATA / name
    golden = observe(case_dir)
    (case_dir / "golden.json").write_text(json.dumps(golden, indent=1), encoding="utf-8")
    print(f"blessed {case_dir.relative_to(ROOT)}/golden.json: result={golden['result']!r} taps={golden['taps']}")


TEST_TEMPLATE = '''"""Incident regression test, generated by tools/incident_to_test.py.

Source bundle {source} ({reason}); target {target}.
Replays the saved frames through the real code (no ADB) and compares the
result, taps and workflow log lines with tests/data/incidents/{name}/golden.json.
When the behaviour changed on purpose, review the diff below and re-bless:
    python tools/incident_to_test.py --bless {name}
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import incident_to_test  # noqa: E402


class Incident_{name}(unittest.TestCase):
    def test_replay_matches_golden(self):
        observed, golden = incident_to_test.check("{name}")
        self.assertEqual(
            observed, golden,
            "\\nObserved behaviour differs from the golden. If the change is intended, re-bless:\\n"
            "  python tools/incident_to_test.py --bless {name}\\n"
            "observed:\\n" + json.dumps(observed, indent=1))


if __name__ == "__main__":
    unittest.main()
'''


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("bundle", nargs="?", help="incident bundle directory (temp/incidents/<ts>_<reason>)")
    ap.add_argument("target", nargs="?", help="module:function or workflow:<slug>")
    ap.add_argument("--slot", help="capture slot to replay (default wf_scr for workflows)")
    ap.add_argument("--name", help="case name (default from target and bundle time)")
    ap.add_argument("--frames", type=int, help="keep only the last N frames")
    ap.add_argument("--loop-last", action="store_true", help="repeat the last frame when the frames run out")
    ap.add_argument("--bless", metavar="NAME", help="re-record golden.json of an existing case")
    args = ap.parse_args(argv)
    if args.bless:
        bless(args.bless)
        return 0
    if not args.bundle or not args.target:
        ap.error("bundle and target are required (or --bless NAME)")
    build(args.bundle, args.target, args.slot, args.name, args.frames, args.loop_last)
    return 0


if __name__ == "__main__":
    sys.exit(main())
