"""The named Archaeology stat builds: config/arch_builds.json.

Two builds, because the account has two things worth optimising for and they
pull apart (docs/ARCHAEOLOGY.md):

  farming  the split that earns the most of the fragment tier still being
           spent - at level 65 that is mythic, the only currency any
           remaining upgrade row costs
  depth    the split most likely to enter a stage past the highest one
           reached, which is what unlocks new rows

The plan (config/arch_plan.py) holds ONE split: what the bot keeps the stats
at. These are the candidates it is set to, so a build is not policy and this
file is not the plan. Keeping them apart also means a new field here can never
invalidate the plan: a plan with an unknown field is refused whole and the bot
stops setting stats and buying rows, which is what adding `remainder` to the
file before its code was deployed would have done (2026-12-28).

Written by features/arch_search.py (the optimiser, run from the dashboard), by
an agent, or by hand; read by the dashboard's Archaeology tab and
web/arch_api.py. Same contract as config/arch_plan.py and
config/build_targets.py: the file is re-read whenever it changes, and a file
that does not validate is not used - the last good one stays and error() says
what is wrong.
"""
import copy
import json
import os
import threading
import time
from pathlib import Path

from config.arch_plan import MAX_STAT, STAT_KEYS, check_split
from config.json_store import atomic_write_text, read_json

BASE_DIR = Path(__file__).resolve().parent.parent
PATH = None                 # tests and the dashboard preview set a path

# The builds the dashboard has a button for. A fixed set, not free names: the
# tab's two buttons and the optimiser's two targets are the whole point of the
# file, and a typo should say so instead of adding a third build nothing reads.
BUILD_NAMES = ("farming", "depth")

# What the optimiser target of each build is (tools/arch_optimizer.py --target).
# `mythic` is the tier still being spent and `reach` is a new highest stage.
BUILD_TARGETS = {"farming": "mythic", "depth": "reach"}

BUILD_FIELDS = ("split", "target", "rates", "points", "note", "source", "updated_at")

DEFAULT_BUILD = {
    "split": None,          # None = no build worked out yet; the button is off
    "target": None,         # the optimiser target it won on
    "rates": {},            # per-minute rates it was measured at, for display
    "points": None,         # the stat points it was worked out for
    "note": "",
    "source": "",           # who wrote it: "search", "agent", "hand"
}

_lock = threading.RLock()
_cache = {"stamp": None, "builds": None, "error": ""}


# --- validation ---------------------------------------------------------------

def _check_rates(value, where):
    if not isinstance(value, dict):
        raise ValueError(f"{where}: expected an object of {{name: number}}")
    for key, rate in value.items():
        if isinstance(rate, bool) or not isinstance(rate, (int, float)):
            raise ValueError(f"{where}.{key}: expected a number")


def _check_build(build, where):
    if not isinstance(build, dict):
        raise ValueError(f"{where}: expected an object")
    for key in build:
        if key not in BUILD_FIELDS:
            raise ValueError(f"{where}.{key}: unknown field "
                             f"(known: {', '.join(BUILD_FIELDS)})")
    check_split(build.get("split"), f"{where}.split")
    if "rates" in build:
        _check_rates(build["rates"], f"{where}.rates")
    points = build.get("points")
    if points is not None and (isinstance(points, bool) or not isinstance(points, int)
                               or not 0 <= points <= MAX_STAT * len(STAT_KEYS)):
        raise ValueError(f"{where}.points: expected a whole number of 0 or more")
    for key in ("target", "note", "source", "updated_at"):
        if build.get(key) is not None and not isinstance(build[key], str):
            raise ValueError(f"{where}.{key}: expected text")


def validate(builds):
    """The checked builds (sparse, as written), or ValueError naming the field."""
    if not isinstance(builds, dict):
        raise ValueError("builds: expected an object")
    for name, build in builds.items():
        if name not in BUILD_NAMES:
            raise ValueError(f"builds.{name}: unknown build "
                             f"(known: {', '.join(BUILD_NAMES)})")
        _check_build(build, f"builds.{name}")
    return copy.deepcopy(builds)


def with_defaults(builds):
    """Every build and every field of it filled in."""
    out = {}
    for name in BUILD_NAMES:
        build = copy.deepcopy(DEFAULT_BUILD)
        build["target"] = BUILD_TARGETS[name]
        build.update(copy.deepcopy(builds.get(name, {})))
        out[name] = build
    return out


# --- file -----------------------------------------------------------------------

def path():
    """The file, or None in a test process that set no PATH (tests must neither
    read nor write the live builds)."""
    if PATH is not None:
        return Path(PATH)
    return None if os.environ.get("OBELISK_NO_DEVICE") else BASE_DIR / "config" / "arch_builds.json"


def _stamp(file):
    try:
        st = file.stat()
        return (str(file), st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        return (str(file), None, None)


def load():
    """The builds as written (sparse). Raises ValueError only when none ever
    read; see error()."""
    file = path()
    if file is None:
        return {}
    with _lock:
        stamp = _stamp(file)
        if stamp != _cache["stamp"]:
            try:
                if stamp[1] is None:
                    builds = {}                 # no file yet: no build worked out
                else:
                    data = read_json(file)
                    if not isinstance(data, dict) or "builds" not in data:
                        raise ValueError('expected {"builds": {...}}')
                    builds = validate(data["builds"])
                _cache.update(builds=builds, error="")
            except (OSError, ValueError) as exc:
                if _cache["stamp"] is not None and _cache["stamp"][0] != stamp[0]:
                    _cache["builds"] = None     # another file: nothing good to keep
                _cache["error"] = f"arch_builds.json is not used: {exc}"
            _cache["stamp"] = stamp
        if _cache["builds"] is None:
            raise ValueError(_cache["error"])
        return copy.deepcopy(_cache["builds"])


def current():
    """Every build with every field filled in, or the defaults when none loads."""
    try:
        return with_defaults(load())
    except ValueError:
        return with_defaults({})


def error():
    """Why the file on disk is not in use, or ""."""
    try:
        load()
    except ValueError:
        pass
    return _cache["error"] if path() is not None else ""


def _text(builds):
    return ('{\n  "help": "docs/ARCH_PLAN.md",\n  "builds": '
            + json.dumps(builds, ensure_ascii=False, allow_nan=False, indent=4)
              .replace("\n", "\n  ")
            + "\n}\n")


def save(builds):
    """Validate and write every build."""
    file = path()
    if file is None:
        raise RuntimeError("no arch_builds.json in a test process (set arch_builds.PATH)")
    builds = validate(builds)
    with _lock:
        atomic_write_text(file, _text(builds))
        _cache["stamp"] = None
    return load()


def set_build(name, build):
    """Replace one build, leaving the other alone. `build` is stamped with the
    time it was written, so the tab can say how old a split is."""
    if name not in BUILD_NAMES:
        raise ValueError(f"builds.{name}: unknown build (known: {', '.join(BUILD_NAMES)})")
    _check_build(build, f"builds.{name}")
    with _lock:
        builds = load()
        # load() hands back the last good builds when the file on disk does
        # not validate. Merging into those and saving would wipe out whatever
        # the owner was in the middle of writing, without saying so - and a
        # finished search would do it unprompted. arch_plan.update refuses for
        # the same reason (CodeRabbit #271).
        if _cache["error"]:
            raise ValueError(_cache["error"])
        build = copy.deepcopy(build)
        build["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        builds[name] = build
        return save(builds)
