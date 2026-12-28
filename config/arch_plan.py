"""The Archaeology plan: config/arch_plan.json, what the bot buys in the
Archaeology Upgrades list and which stat split it keeps (docs/ARCH_PLAN.md).

The plan is written by whoever does the maths (tools/arch_optimizer.py, an
agent, the owner); this module only stores and checks it, and
features/arch_actions.py enacts it. The file is read again whenever it
changes, no restart or reload needed. A file that does not validate is not
used: the last good plan stays active and `error()` says what is wrong, the
same contract as config/build_targets.py.

Gem rows cost a currency the rest of the bot spends too, so a plan that lists
one is refused unless it also sets `allow_gems` (owner 2026-12-25: "Gem rows
may be authorised when a specific plan is in place").
"""
import copy
import hashlib
import json
import os
import threading
import time
from pathlib import Path

from config.json_store import atomic_write_text, read_json

BASE_DIR = Path(__file__).resolve().parent.parent
PATH = None                 # tests and the dashboard preview set a path

STAT_KEYS = ("Str", "Agi", "Per", "Int", "Luck")
CURRENCIES = ("common", "rare", "epic", "legendary", "mythic", "gems")
MAX_STAT = 1000
MAX_LEVEL = 1000

# Every field of the plan: (kind, lowest, highest). `split` and `buys` have
# their own checks below.
FIELDS = {
    "enabled": ("bool", None, None),
    "dry_run": ("bool", None, None),
    "allow_gems": ("bool", None, None),
    "split": ("split", None, None),
    "remainder": ("remainder", None, None),
    "buys": ("buys", None, None),
    "max_buys_per_run": ("int", 1, 200),
    "min_interval_s": ("int", 60, 86400),
    "max_interval_s": ("int", 60, 604800),
    "note": ("text", None, None),
    "updated_at": ("text", None, None),
}
BUY_FIELDS = ("row", "level", "cost", "note")

DEFAULT_PLAN = {
    "enabled": False,       # nothing is enacted until a plan is switched on
    "dry_run": False,       # owner 2026-12-25: armed from the first run
    "allow_gems": False,
    "split": None,          # None = leave the stat points alone
    # The stat that soaks up every point the split does not name: the ones a
    # level-up just granted, and the ones the owner spent by hand since the
    # split was written (owner 2026-12-28: "any automatic stat setting process
    # [shouldn't] leave unspent points"). None = the split is the whole truth
    # and a surplus is left unspent, which is the behaviour before this field.
    "remainder": None,
    "buys": [],
    "max_buys_per_run": 25,
    "min_interval_s": 1800,     # the accrual tick never acts more often than this
    "max_interval_s": 43200,    # ... and looks at least this often while work is left
    "note": "",
}

_lock = threading.RLock()        # read-modify-write of the file, and the cache
_cache = {"stamp": None, "plan": None, "error": ""}


# --- the rows a plan may name -------------------------------------------------

def row_specs():
    """{engine row: spec} from features/archaeology.ROWS (kind, cap, ...)."""
    from features import archaeology
    return {spec["row"]: spec for spec in archaeology.ROWS}


def row_kind(row):
    spec = row_specs().get(row)
    return spec.get("kind") if spec else None


# --- validation ---------------------------------------------------------------

def _check_split(value, where):
    if value is None:
        return
    if not isinstance(value, dict):
        raise ValueError(f"{where}: expected an object with {', '.join(STAT_KEYS)}, or null")
    if sorted(value) != sorted(STAT_KEYS):
        raise ValueError(f"{where}: expected exactly {', '.join(STAT_KEYS)}")
    for key, points in value.items():
        if isinstance(points, bool) or not isinstance(points, int) or not 0 <= points <= MAX_STAT:
            raise ValueError(f"{where}.{key}: expected a whole number from 0 to {MAX_STAT}")


def _check_remainder(value, where):
    if value is None:
        return
    if value not in STAT_KEYS:
        raise ValueError(f"{where}: expected one of {', '.join(STAT_KEYS)}, or null")


def _check_cost(value, where):
    if value is None:
        return
    if not isinstance(value, dict) or sorted(value) not in (["amount", "currency"],
                                                            ["amount", "currency", "from_level"]):
        raise ValueError(f'{where}: expected {{"currency": ..., "amount": n}} '
                         'with an optional "from_level"')
    if value["currency"] not in CURRENCIES:
        raise ValueError(f"{where}.currency: expected one of {', '.join(CURRENCIES)}")
    amount = value["amount"]
    if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not 0 < amount < 1e12:
        raise ValueError(f"{where}.amount: expected a positive number")
    # The level `amount` was costed from. Without it a partial buy makes the
    # estimate wrong: `to_go` shrinks while `amount` still covers the whole
    # original ladder, so the remaining levels are each priced too high.
    from_level = value.get("from_level")
    if from_level is not None and (isinstance(from_level, bool)
                                   or not isinstance(from_level, int) or from_level < 0):
        raise ValueError(f"{where}.from_level: expected a whole number of 0 or more")


def _check_buys(buys, allow_gems, where):
    if not isinstance(buys, list):
        raise ValueError(f"{where}: expected a list")
    specs, seen = row_specs(), set()
    for i, buy in enumerate(buys):
        at = f"{where}[{i}]"
        if not isinstance(buy, dict):
            raise ValueError(f"{at}: expected an object")
        row = buy.get("row")
        if isinstance(row, bool) or not isinstance(row, int) or row not in specs:
            raise ValueError(f"{at}.row: unknown upgrade row {row!r} "
                             f"(known: {', '.join(str(r) for r in sorted(specs))})")
        if row in seen:
            raise ValueError(f"{at}: row {row} is listed twice; change its level instead")
        seen.add(row)
        for key in buy:
            if key not in BUY_FIELDS:
                raise ValueError(f"{at}.{key}: unknown field (known: {', '.join(BUY_FIELDS)})")
        level, cap = buy.get("level"), specs[row].get("cap")
        if isinstance(level, bool) or not isinstance(level, int) or not 1 <= level <= MAX_LEVEL:
            raise ValueError(f"{at}.level: expected a whole number from 1 to {MAX_LEVEL}")
        if cap is not None and level > cap:
            raise ValueError(f"{at}.level: row {row} caps at {cap}")
        if specs[row].get("kind") == "gem" and not allow_gems:
            raise ValueError(f"{at}: row {row} is a gem row; set allow_gems to authorise spending gems")
        _check_cost(buy.get("cost"), f"{at}.cost")
        if "note" in buy and not isinstance(buy["note"], str):
            raise ValueError(f"{at}.note: expected text")


def validate(plan):
    """The checked plan (sparse, as written), or ValueError naming the field."""
    if not isinstance(plan, dict):
        raise ValueError("plan: expected an object")
    for key, value in plan.items():
        if key not in FIELDS:
            raise ValueError(f"plan.{key}: unknown field (known: {', '.join(FIELDS)})")
        kind, low, high = FIELDS[key]
        where = f"plan.{key}"
        if kind == "bool" and not isinstance(value, bool):
            raise ValueError(f"{where}: expected true or false")
        if kind == "int":
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ValueError(f"{where}: expected a whole number from {low} to {high}")
        if kind == "text" and not isinstance(value, str):
            raise ValueError(f"{where}: expected text")
        if kind == "split":
            _check_split(value, where)
        elif kind == "remainder":
            _check_remainder(value, where)
    _check_buys(plan.get("buys", []), bool(plan.get("allow_gems", False)), "plan.buys")
    full = with_defaults(plan)
    # A remainder is the stat the leftover points go to, so there has to be a
    # split for them to be left over FROM. Without one the plan does not touch
    # the stats at all and the field would quietly do nothing.
    if full["remainder"] is not None and full["split"] is None:
        raise ValueError("plan.remainder: there is no plan.split for the points to be left over from")
    if full["min_interval_s"] > full["max_interval_s"]:
        raise ValueError("plan.min_interval_s: must not be longer than max_interval_s")
    return copy.deepcopy(plan)


def with_defaults(plan):
    """Every field filled in."""
    out = copy.deepcopy(DEFAULT_PLAN)
    out.update(copy.deepcopy(plan))
    return out


def revision(plan):
    """A short hash of what the plan asks for and when. The accrual check runs
    again as soon as this changes, however long it meant to wait: arming a dry
    run or shortening an interval must not be held back by the deadline the
    previous run worked out (review of PR #157)."""
    wanted = {k: with_defaults(plan)[k] for k in
              ("enabled", "dry_run", "allow_gems", "split", "remainder", "buys",
               "min_interval_s", "max_interval_s")}
    text = json.dumps(wanted, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode()).hexdigest()[:12]


# --- file -----------------------------------------------------------------------

def path():
    """The file, or None in a test process that set no PATH (tests must neither
    read nor write the live plan)."""
    if PATH is not None:
        return Path(PATH)
    return None if os.environ.get("OBELISK_NO_DEVICE") else BASE_DIR / "config" / "arch_plan.json"


def _stamp(file):
    try:
        st = file.stat()
        return (str(file), st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        return (str(file), None, None)


def load():
    """The plan as written (sparse: defaults left out). Raises ValueError only
    when no plan was ever read; see error()."""
    file = path()
    if file is None:
        return copy.deepcopy(DEFAULT_PLAN)
    with _lock:
        stamp = _stamp(file)
        if stamp != _cache["stamp"]:
            try:
                if stamp[1] is None:
                    plan = validate(DEFAULT_PLAN)
                else:
                    data = read_json(file)
                    if not isinstance(data, dict) or "plan" not in data:
                        raise ValueError('expected {"plan": {...}}')
                    plan = validate(data["plan"])
                _cache.update(plan=plan, error="")
            except (OSError, ValueError) as exc:
                if _cache["stamp"] is not None and _cache["stamp"][0] != stamp[0]:
                    _cache["plan"] = None       # another file: nothing good to keep
                _cache["error"] = f"arch_plan.json is not used: {exc}"
            _cache["stamp"] = stamp
        if _cache["plan"] is None:
            raise ValueError(_cache["error"])
        return copy.deepcopy(_cache["plan"])


def current():
    """The plan with every field filled in, or the defaults when none loads."""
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


def _text(plan):
    """The file: one buy per line, so an edit or a move is one line."""
    head = {k: v for k, v in plan.items() if k != "buys"}
    lines = ",\n".join("      " + json.dumps(b, ensure_ascii=False, allow_nan=False)
                       for b in plan.get("buys", []))
    body = json.dumps(head, ensure_ascii=False, allow_nan=False, indent=4)[1:-1].rstrip().rstrip(",")
    return ('{\n  "help": "docs/ARCH_PLAN.md",\n  "plan": {'
            + body + (",\n" if body.strip() else "\n")
            + '    "buys": [\n' + lines + ("\n" if lines else "") + "    ]\n  }\n}\n")


def save(plan):
    """Validate and write the whole plan."""
    file = path()
    if file is None:
        raise RuntimeError("no arch_plan.json in a test process (set arch_plan.PATH)")
    plan = validate(plan)
    plan["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    with _lock:
        atomic_write_text(file, _text(plan))
        _cache["stamp"] = None
    return load()


def update(changes):
    """Set fields of the plan; None puts a field back to its default."""
    if not isinstance(changes, dict):
        raise ValueError("expected {field: value}")
    with _lock:
        plan = load()
        if _cache["error"] and path() is not None:
            raise ValueError(_cache["error"])    # saving would discard the hand edit
        for key, value in changes.items():
            if key not in FIELDS:
                raise ValueError(f"plan.{key}: unknown field (known: {', '.join(FIELDS)})")
            if value is None and key != "split":
                plan.pop(key, None)
            else:
                plan[key] = value
        return save(plan)


def ensure_file():
    """Write the default plan when there is no file yet, so there is one to edit."""
    file = path()
    with _lock:
        if file is not None and not file.exists():
            save(copy.deepcopy(DEFAULT_PLAN))
