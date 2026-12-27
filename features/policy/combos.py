# features/policy/combos.py - the pure row model for bomb and drone combos
"""One row per situation (claim), with optional floor steps.

`docs/COMBO_ROWS_PLAN.md` section 3 has the model and section 11.1 the
binding interface. This module is pure: no settings import, no I/O and no
module state. Inputs are never mutated and results never share mutable state
with them.

A row has four parts:

    auto    the auto-fire bomb (plenty, exp, mega, infinity, transmuter,
            veinmorph)
    pulse   the Transmuter pulse ("transmuter" or "off")
    extra   {"clicks": n}
    drones  "leave" or a list of 1 to strategies.MAX_SUITS suits

A row also has zero or more floor steps. Each step names a floor (`from`) and
only the parts that change. For each part the step with the largest `from`
not above the current floor that names the part decides; otherwise the base
does.

The fixed rules are the ones in section 3:

1. Backup: a row bomb that is not usable falls back to Plenty, then the fullest
   usable one of Exp, Veinmorpher and Transmuter. Firing bombs are usable down
   to their last charge, others from BACKUP_RESUME charges. A backup from that
   group stays until empty or a bomb ranked before it is usable; if nothing is
   usable the most-charged bomb fires, and all-empty keeps what is applied. A
   Veinmorpher below the last vein floor never backs up, except on target_veins.
2. Mega and Infinity each name their own bomb (`pick_named`): the named bomb
   is preferred, the other fires when it is low, Founders when both are low,
   and a bomb that ran low comes back at DESTRUCT_RESUME times the minimum.
   Unknown counts keep the applied bomb; only with nothing applied does the
   named bomb fire.
3. Unknown stock, or paused: keep what is applied.
4. On a guessed floor a part that is the same in every step is used; a part
   that depends on the floor keeps what is applied (auto) or is off (pulse);
   an extra that depends on it sends the most clicks any step names (owner
   2026-12-27). Suits always change only on an exact floor.
5. `pulse` is off while the auto-fire slot shows the Transmuter, and while
   the Transmuter's own count is unknown, below `stocks.start` without a
   running hold, or zero: `hold_bands.stocked` (the old rule; unread counts
   as none and no pulse starts).
6. `extra` needs the pulse: clicks are 0 whenever the pulse is off.
"""
from dataclasses import dataclass

from config import strategies
from features import bomb_policy as bp
from features.policy import hold_bands
from game.bombs import BOMB_NAMES

ROWS = ("star", "target_ore", "target_veins", "other")
AUTO_CHOICES = ("plenty", "exp", "mega", "infinity", "transmuter", "veinmorph")
PULSE_CHOICES = ("transmuter", "off")
PARTS = ("auto", "pulse", "extra", "drones")
LEAVE = "leave"
MAX_STEPS = 8
CLICKS_MAX = 12
MAX_SAVED = 20
MAX_NAME = 40
BACKUP_RESUME = 50          # a bomb that ran out is used again from this many charges
BACKUP_BOMBS = ("exp", "plenty", "transmuter", "veinmorph")
DESTRUCT = ("mega", "infinity")


class _Keep:
    """The `KEEP` sentinel: keep what is applied."""

    def __repr__(self):
        return "KEEP"


KEEP = _Keep()

ROW_LABELS = {
    "star": "Star floor",
    "target_ore": "Target ore",
    "target_veins": "Target veins",
    "other": "Everything else",
}


def clean_name(value):
    """The stored, URL-reachable saved-combo name: surrounding spaces are
    stripped, 1 to MAX_NAME characters, no leading or trailing "/" (so the
    `<path:name>` route can always reach it)."""
    if not isinstance(value, str):
        raise ValueError(f"expected 1 to {MAX_NAME} characters")
    name = value.strip()
    if not 1 <= len(name) <= MAX_NAME:
        raise ValueError(f"expected 1 to {MAX_NAME} characters")
    if name.startswith("/") or name.endswith("/"):
        raise ValueError("must not start or end with '/'")
    return name


def _bomb_name(bomb):
    return BOMB_NAMES.get(bomb, str(bomb))


@dataclass(frozen=True)
class Answer:
    """The combo decision for one check (section 11.1)."""
    row: object
    auto: object
    pulse: bool
    extra: dict
    drones: object
    backup: bool
    why: str


def _whole(value, label):
    """An integer, refusing bools and non-integers."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label}: expected a whole number")
    return value


def _choice(value, choices, label):
    if not isinstance(value, str) or value not in choices:
        raise ValueError(f"{label}: expected one of {', '.join(choices)}")
    return value


def _extra(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label}: expected an object with clicks")
    unknown = set(value) - {"clicks"}
    if unknown:
        raise ValueError(f"{label}: unknown key {sorted(unknown)[0]!r}")
    if "clicks" not in value:
        raise ValueError(f"{label}: clicks is required")
    clicks = _whole(value["clicks"], f"{label}.clicks")
    if not 0 <= clicks <= CLICKS_MAX:
        raise ValueError(f"{label}.clicks: expected 0 to {CLICKS_MAX}")
    return {"clicks": clicks}


def _drones(value, label):
    if isinstance(value, str):
        if value == LEAVE:
            return LEAVE
        raise ValueError(f"{label}: expected {LEAVE!r} or a list of suits")
    if not isinstance(value, list):
        raise ValueError(f"{label}: expected {LEAVE!r} or a list of suits")
    if not 1 <= len(value) <= strategies.MAX_SUITS:
        raise ValueError(f"{label}: expected 1 to {strategies.MAX_SUITS} suits")
    out = []
    for name in value:
        if not isinstance(name, str) or name not in strategies.SUITS:
            raise ValueError(f"{label}: unknown suit {name!r}")
        out.append(name)
    if len(set(out)) != len(out):
        raise ValueError(f"{label}: suits must be different")
    return out


def _part(part, value, label):
    if part == "auto":
        return _choice(value, AUTO_CHOICES, label)
    if part == "pulse":
        return _choice(value, PULSE_CHOICES, label)
    if part == "extra":
        return _extra(value, label)
    if part == "drones":
        return _drones(value, label)
    raise ValueError(f"{label}: unknown part {part!r}")


def validate_row(value):
    """A normalised deep copy of one row, or ValueError naming the part."""
    if not isinstance(value, dict):
        raise ValueError("row: expected an object")
    unknown = set(value) - (set(PARTS) | {"steps"})
    if unknown:
        raise ValueError(f"row: unknown key {sorted(unknown)[0]!r}")
    for part in PARTS:
        if part not in value:
            raise ValueError(f"{part}: required")
    out = {part: _part(part, value[part], part) for part in PARTS}
    steps = value.get("steps", [])
    if not isinstance(steps, list):
        raise ValueError("steps: expected a list")
    if len(steps) > MAX_STEPS:
        raise ValueError(f"steps: expected at most {MAX_STEPS}")
    seen = set()
    clean_steps = []
    for index, step in enumerate(steps):
        label = f"steps[{index}]"
        if not isinstance(step, dict):
            raise ValueError(f"{label}: expected an object")
        unknown = set(step) - (set(PARTS) | {"from"})
        if unknown:
            raise ValueError(f"{label}: unknown key {sorted(unknown)[0]!r}")
        if "from" not in step:
            raise ValueError(f"{label}.from: required")
        start = _whole(step["from"], f"{label}.from")
        if not 1 <= start <= 999:
            raise ValueError(f"{label}.from: expected 1 to 999")
        if start in seen:
            raise ValueError(f"{label}.from: floor {start} is repeated")
        seen.add(start)
        named = [part for part in PARTS if part in step]
        if not named:
            raise ValueError(f"{label}: expected at least one of {', '.join(PARTS)}")
        clean = {"from": start}
        for part in named:
            clean[part] = _part(part, step[part], f"{label}.{part}")
        clean_steps.append(clean)
    clean_steps.sort(key=lambda step: step["from"])
    out["steps"] = clean_steps
    return out


def _claim_value(claim, key):
    if isinstance(claim, dict):
        return claim.get(key)
    return getattr(claim, key, None)


def _floor_int(value):
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int) else None


def row_for(claim, facts):
    """The row name for this claim and facts (section 3 and 11.1)."""
    activity = _claim_value(claim, "activity")
    claim_floor = _claim_value(claim, "floor")
    if activity in ("star_park", "star_follow"):
        here = _floor_int(facts.floor)
        target = _floor_int(claim_floor)
        on_floor = (claim_floor == "hold"
                    or (here is not None and target is not None and here == target))
        if on_floor:
            return "star"
        return "other"
    if activity == "target_farm":
        return "target_veins" if facts.target_veins else "target_ore"
    return "other"


def _copy_part(part, value):
    if part == "extra":
        return {"clicks": value["clicks"]}
    if part == "drones":
        return list(value) if isinstance(value, (list, tuple)) else value
    return value


def resolve(row, floor, exact):
    """The four parts of `row` at `floor` (section 3 and 11.1)."""
    steps = sorted(row.get("steps") or (), key=lambda step: step["from"])
    base = {part: _copy_part(part, row[part]) for part in PARTS}
    if exact:
        number = _floor_int(floor)
        if number is None:
            return base
        chosen = {part: _copy_part(part, base[part]) for part in PARTS}
        for step in steps:
            if step["from"] <= number:
                for part in PARTS:
                    if part in step:
                        chosen[part] = _copy_part(part, step[part])
        return chosen
    out = {}
    for part in PARTS:
        if part == "drones":
            out[part] = KEEP
            continue
        base_value = _copy_part(part, row[part])
        values = [base_value]
        for step in steps:
            if part in step:
                values.append(_copy_part(part, step[part]))
        if all(base_value == value for value in values[1:]):
            out[part] = base_value
        elif part == "pulse":
            out[part] = "off"
        elif part == "extra":
            # Owner 2026-12-27: "Do send pulse clicks if in doubt."
            out[part] = max(values, key=lambda value: value["clicks"])
        else:
            out[part] = KEEP
    return out


def pick_named(want, applied, counts, minimum):
    """Mega or Infinity as named (fixed rule 2), with hysteresis."""
    named = want if want in DESTRUCT else DESTRUCT[0]
    other = DESTRUCT[1] if named == DESTRUCT[0] else DESTRUCT[0]
    try:
        mn = int(minimum)
    except (TypeError, ValueError):
        mn = 0
    resume = mn * bp.DESTRUCT_RESUME
    table = counts if isinstance(counts, dict) else {}
    n = table.get(named)
    if n is None:
        return named if applied in (None, "") else applied
    need = resume if applied in (other, "founders") else mn
    if n >= need:
        return named
    o = table.get(other)
    if o is None:
        return named if applied in (None, "") else applied
    other_need = resume if applied == "founders" else mn
    if o >= other_need:
        return other
    return "founders"


def _usable(bomb, count, applied):
    """Not empty: 0 charges is empty when firing; otherwise BACKUP_RESUME."""
    if count is None:
        return False
    return count > 0 if applied == bomb else count >= BACKUP_RESUME


def pulse_stocked(facts):
    """Rule 5: the Transmuter has a usable stock for a hold pulse.

    Unknown stock, zero, or below `stocks.start` without a running hold is
    not usable (`hold_bands.stocked`, the old rule)."""
    start = facts.stocks.start if facts.stocks is not None else 0
    return hold_bands.stocked(facts.count("transmuter"), start, facts.hold_running)


def _below_last_vein(facts):
    """Floors deeper than the deepest floor with minable veins."""
    last = facts.cfg.get("veins_last_floor")
    if not last or not facts.floor_exact or facts.floor is None:
        return False
    try:
        return int(facts.floor) > int(last)
    except (TypeError, ValueError):
        return False


def _fullest(facts, applied=None, exclude=()):
    """A stock of Exp, Veinmorpher and Transmuter, keeping the applied one
    while it is allowed and not empty (rule 1: it stays until empty)."""
    candidates = [bomb for bomb in ("exp", "veinmorph", "transmuter")
                  if bomb not in exclude]
    if applied in candidates:
        count = facts.count(applied)
        if count is not None and count > 0:
            return applied
    usable = [bomb for bomb in candidates
              if _usable(bomb, facts.count(bomb), applied)]
    if not usable:
        return None
    return max(usable, key=lambda bomb: facts.count(bomb) or 0)


def _backup_choice(want, applied, facts, below_veins):
    """(bomb or None, reason) for fixed rule 1."""
    exclude = ("veinmorph",) if below_veins else ()
    want_count = facts.count(want)
    if below_veins and want == "veinmorph":
        reason = f"the {_bomb_name('veinmorph')} is below the last vein floor"
    elif want_count == 0:
        reason = f"the {_bomb_name(want)} is empty"
    else:
        reason = f"the {_bomb_name(want)} is not usable"
    plenty = facts.count("plenty")
    if want != "plenty" and _usable("plenty", plenty, applied):
        return "plenty", reason
    choice = _fullest(facts, applied, exclude)
    if choice is not None:
        if want == "plenty":
            return choice, reason
        if plenty == 0:
            tail = f"the {_bomb_name('plenty')} has none either"
        elif plenty is None:
            tail = f"the {_bomb_name('plenty')} stock is unknown"
        else:
            tail = f"the {_bomb_name('plenty')} is not usable"
        return choice, f"{reason} and {tail}"
    pool = [bomb for bomb in ("exp", "plenty", "transmuter", "veinmorph")
            if bomb not in exclude]
    known = [(facts.count(bomb), bomb) for bomb in pool
             if facts.count(bomb) is not None]
    most = max((count for count, _ in known), default=0)
    if most <= 0:
        if want == "plenty":
            return None, (f"the {_bomb_name('plenty')} is empty"
                          if want_count == 0 else reason)
        return None, f"{reason} and no other stock is known"
    tied = [bomb for count, bomb in known if count == most]
    if applied in tied:
        chosen = applied
    else:
        chosen = next(bomb for bomb in BACKUP_BOMBS if bomb in tied)
    if want == "plenty":
        return chosen, reason
    return chosen, f"{reason}; the {_bomb_name(chosen)} has the most charges"


def decide(facts, claim, rows, forced=None, paused=False):
    """The combo decision for this claim, facts and rows (section 11.1)."""
    if forced:
        return Answer(row=None, auto=forced, pulse=False, extra={"clicks": 0},
                      drones=None, backup=False,
                      why=f"Prestige: {_bomb_name(forced)} (forced)")
    name = row_for(claim, facts)
    row = rows[name]
    if paused or facts.paused:
        return Answer(row=name, auto=None, pulse=False, extra={"clicks": 0},
                      drones=None, backup=False,
                      why="Paused: keeping what is applied")
    parts = resolve(row, facts.floor, facts.floor_exact)
    want_auto = parts["auto"]
    resolved_drones = parts["drones"]
    drones = (None if resolved_drones is KEEP or resolved_drones == LEAVE
              else tuple(resolved_drones))
    applied = facts.applied
    final_auto = None
    backup = False
    note = ""
    if want_auto is KEEP:
        final_auto = None
    elif want_auto in DESTRUCT:
        minimum = facts.cfg.get("destruct_min", 50)
        counts = {bomb: facts.count(bomb) for bomb in DESTRUCT}
        final_auto = pick_named(want_auto, applied, counts, minimum)
    elif want_auto in BACKUP_BOMBS:
        below_veins = name != "target_veins" and _below_last_vein(facts)
        count = facts.count(want_auto)
        if want_auto == "veinmorph" and below_veins:
            chosen, note = _backup_choice(want_auto, applied, facts, below_veins)
            final_auto = chosen
            backup = chosen is not None and chosen != want_auto
        elif count is None:
            final_auto = None
            note = "stock unknown"
        elif not _usable(want_auto, count, applied):
            chosen, note = _backup_choice(want_auto, applied, facts, below_veins)
            final_auto = chosen
            backup = chosen is not None and chosen != want_auto
        else:
            final_auto = want_auto
    else:
        final_auto = want_auto
    slot = final_auto if final_auto is not None else applied
    pulse = (parts["pulse"] == "transmuter" and slot != "transmuter"
             and pulse_stocked(facts))
    extra = ({"clicks": parts["extra"]["clicks"]} if pulse
             else {"clicks": 0})
    if note:
        if final_auto is None:
            why = f"{ROW_LABELS[name]}: keeping what is applied, {note}"
        else:
            why = f"{ROW_LABELS[name]}: {_bomb_name(final_auto)}, {note}"
    elif final_auto is None:
        if want_auto is KEEP:
            why = f"{ROW_LABELS[name]}: keeping what is applied (floor is a guess)"
        else:
            why = f"{ROW_LABELS[name]}: keeping what is applied (stock unknown)"
    else:
        why = f"{ROW_LABELS[name]}: {_bomb_name(final_auto)}"
    return Answer(row=name, auto=final_auto, pulse=pulse, extra=extra,
                  drones=drones, backup=backup, why=why)
