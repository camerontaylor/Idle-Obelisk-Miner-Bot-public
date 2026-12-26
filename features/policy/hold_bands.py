# features/policy/hold_bands.py - which transmute hold mode on which floor
"""The transmute hold's floor bands (docs/INVERTED_HOLD.md section 4,
coordinator 2026-12-12). Pure: no settings import, no state, no I/O.

`TRANSMUTE_HOLD` stays the master switch (off turns every band off).
`TRANSMUTE_HOLD_BANDS` is text "from:mode,...", e.g. "60:long,1:transmute+pulse":
per read floor the band with the highest from-floor <= floor wins; below
every band the hold is off. With no bands set the legacy pair applies:
`TRANSMUTE_HOLD` from `TRANSMUTE_HOLD_MIN_FLOOR` (a deprecated alias; 0 means
any known floor, i.e. from floor 1). So the live values (long, 60, no bands)
resolve to exactly "60:long" (which now reads as "60:pulse": `RETIRED`).

`hold_mode_for` is the one resolver: the bomb table
(features/policy/autofire.py `_transmute_hold` / `hand`), the legacy chain
(floors.transmute_hold_here -> bomb_policy.transmute_hold_pick), the drone
and Chain rows and the worker all ask it.
"""

MODES = ("pulse", "alternate", "inverted")   # internal mode ids (TRANSMUTE_HOLD except off)
# Owner 2026-12-26: "Remove long as a mechanism, for simplicity. Just pulse
# now." The continuous hold is gone; a saved "long" (master switch or a band)
# reads as "pulse" so no stored configuration fails validation at load.
RETIRED = {"long": "pulse"}
# Owner 2026-12-13: the mode with the Transmuter on auto-fire and the hand bomb
# pulsed is called "transmute+pulse" wherever the owner sees it (settings, the
# bands text, logs, the dashboard). The code keeps the id "inverted"; the old
# name stays accepted as input.
LABELS = {"inverted": "transmute+pulse"}
ALIASES = {label: mode for mode, label in LABELS.items()}
OFF = "off"
FLOOR_MIN, FLOOR_MAX = 1, 999
# The bomb each mode puts on the auto-fire slot (the other one is the hand).
SLOT_BOMB = {"pulse": "plenty", "alternate": "plenty", "inverted": "transmuter"}


def canon(mode):
    """A mode as written in the settings -> its internal id ("transmute+pulse"
    -> "inverted", the retired "long" -> "pulse"); anything else lower-cased
    and stripped."""
    value = str(mode or "").strip().lower()
    value = ALIASES.get(value, value)
    return RETIRED.get(value, value)


def label(mode):
    """The owner's name for an internal mode id ("inverted" -> "transmute+pulse")."""
    return LABELS.get(mode, mode)


def rename_text(text):
    """TRANSMUTE_HOLD_BANDS with each old mode name replaced by the owner's
    name (a saved "60:pulse,1:inverted" -> "60:pulse,1:transmute+pulse").
    Only those tokens change: order, spacing and every other band stay as
    written. Text that does not parse comes back unchanged, for validation
    to report."""
    if not isinstance(text, str):
        return text
    try:
        parse(text)
    except ValueError:
        return text
    parts = []
    for part in text.split(","):
        floor_s, sep, mode = part.partition(":")
        name = mode.strip().lower()
        if sep and name in LABELS:
            mode = mode.replace(mode.strip(), LABELS[name])
        parts.append(floor_s + sep + mode)
    return ",".join(parts)


def parse(text):
    """((from_floor, mode), ...) sorted by from-floor, highest first. Raises
    ValueError on anything malformed: a mode outside MODES (off included), a
    from-floor outside 1..999 or repeated. The retired "long" is accepted and
    read as "pulse" (`RETIRED`)."""
    if text is None:
        return ()
    if not isinstance(text, str):
        raise ValueError("expected text like '60:pulse,1:transmute+pulse'")
    bands, seen = [], set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        floor_s, sep, mode = part.partition(":")
        if not sep:
            raise ValueError(f"band {part!r}: expected from:mode")
        floor_s, mode = floor_s.strip(), canon(mode)
        try:
            floor = int(floor_s)
        except ValueError:
            raise ValueError(f"band {part!r}: from-floor {floor_s!r} is not a whole number") from None
        if not FLOOR_MIN <= floor <= FLOOR_MAX:
            raise ValueError(f"band {part!r}: from-floor must be {FLOOR_MIN}..{FLOOR_MAX}")
        if mode not in MODES:
            raise ValueError(f"band {part!r}: mode must be one of {', '.join(label(m) for m in MODES)}")
        if floor in seen:
            raise ValueError(f"band {part!r}: from-floor {floor} appears twice")
        seen.add(floor)
        bands.append((floor, mode))
    return tuple(sorted(bands, reverse=True))


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def effective(cfg):
    """The bands in force for `cfg` ({"transmute_hold", "transmute_hold_bands",
    "transmute_hold_min_floor"}, the beliefs cfg keys). Master switch off or
    unknown: none. A malformed band text (validation keeps it out; a hand
    edit may not) fails closed: none."""
    master = canon(cfg.get("transmute_hold", OFF) or OFF)
    if master not in MODES:
        return ()
    text = str(cfg.get("transmute_hold_bands", "") or "").strip()
    if text:
        try:
            return parse(text)
        except ValueError:
            return ()
    return ((max(FLOOR_MIN, _int(cfg.get("transmute_hold_min_floor"), 0)), master),)


def describe(bands):
    """The canonical text of `bands` ("60:long,1:inverted"; "" for none)."""
    return ",".join(f"{floor}:{mode}" for floor, mode in bands)


def mode_at(floor, bands):
    """The band mode on a known floor, OFF below every band."""
    for start, mode in bands:            # highest from-floor first
        if int(floor) >= start:
            return mode
    return OFF


def hold_mode_for(floor, exact, cfg):
    """"off" | "pulse" | "alternate" | "inverted" for the floor.

    A read floor (`exact` true, `floor` known) takes its band. A guessed or
    unknown floor keeps what is applied (the table's guard 1): it gets a mode
    only when the bands give the same one on every floor (bands of one mode
    reaching floor 1, e.g. legacy MIN_FLOOR 0), and the callers still require
    the slot to show that mode's own bomb there (`SLOT_BOMB`); otherwise
    "off", so the rule that picked keeps its bomb.
    """
    bands = effective(cfg)
    if not bands:
        return OFF
    if exact and floor is not None:
        return mode_at(floor, bands)
    if bands[-1][0] == FLOOR_MIN and len({mode for _start, mode in bands}) == 1:
        return bands[0][1]
    return OFF


HAND_CHOICES = ("auto", "plenty", "veinmorph")   # TRANSMUTE_HOLD_HAND_BOMB
RESOURCE_PICKS = ("early", "plenty", "transmuter")


def hand_choice(value):
    """TRANSMUTE_HOLD_HAND_BOMB normalised; anything unknown reads as plenty."""
    value = str(value or "plenty").strip().lower()
    return value if value in HAND_CHOICES else "plenty"


def stocked(count, start=0, running=False):
    """A hold bomb has enough charges (owner 2026-12-13): from `start`
    (stocks.start, the "available" threshold) to begin, any charge once the
    hold already runs (the stock is then spent down to 0, like any firing
    bomb). Unread counts as none."""
    return bool(count) and (running or count >= start)


def inverted_hand(pick, *, choice, plenty, transmuter, vein, forced=False, start=0, running=False):
    """The bomb pressed by hand on an inverted floor for this pick, or None
    (the inverted hold does not reshape the pick). The Transmuter goes on
    auto-fire wherever this answers a bomb (docs/INVERTED_HOLD.md 5; owner
    2026-12-12: the Veinmorpher may be the hand bomb).

    - a Veinmorpher pick (its table row qualifies) with choice veinmorph or
      auto: the Veinmorpher; with choice plenty it stays on auto-fire,
      unless the forced hold widens every pick;
    - a resource pick ("early", Plenty, the Transmuter) or a forced one:
      the Veinmorpher with choice veinmorph, else Plenty (auto included);
    - the Transmuter and the hand bomb both need charges (unread counts as
      none), else None: `start` of each to begin (stocks.start, owner
      2026-12-13), any while the hold runs (`running`, the Transmuter is the
      applied auto-fire bomb).
    """
    if not stocked(transmuter, start, running):
        return None
    return pulsed_bomb(pick, choice=choice, plenty=plenty, vein=vein, forced=forced,
                       start=start, running=running)


def pulsed_bomb(pick, *, choice, plenty, vein, forced=False, start=0, running=False):
    """The bomb transmute+pulse pulses for this pick, whatever the Transmuter
    holds, or None: `inverted_hand` without its Transmuter check. Owner
    2026-12-13: when the Transmuter runs out, this bomb goes on auto-fire at
    once (features/policy/autofire.py `_transmute_hold`)."""
    def ok(count):
        return stocked(count, start, running)

    choice = hand_choice(choice)
    if pick == "veinmorph" and choice in ("veinmorph", "auto"):
        return "veinmorph" if ok(vein) else None
    if pick in RESOURCE_PICKS or (forced and pick not in (None, "pulse")):
        if choice == "veinmorph":
            return "veinmorph" if ok(vein) else None
        return "plenty" if ok(plenty) else None
    return None
