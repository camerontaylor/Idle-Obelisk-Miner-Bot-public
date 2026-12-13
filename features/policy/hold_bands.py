# features/policy/hold_bands.py - which transmute hold mode on which floor
"""The transmute hold's floor bands (docs/INVERTED_HOLD.md section 4,
coordinator 2026-12-12). Pure: no settings import, no state, no I/O.

`TRANSMUTE_HOLD` stays the master switch (off turns every band off).
`TRANSMUTE_HOLD_BANDS` is text "from:mode,...", e.g. "60:long,1:inverted":
per read floor the band with the highest from-floor <= floor wins; below
every band the hold is off. With no bands set the legacy pair applies:
`TRANSMUTE_HOLD` from `TRANSMUTE_HOLD_MIN_FLOOR` (a deprecated alias; 0 means
any known floor, i.e. from floor 1). So the live values (long, 60, no bands)
resolve to exactly "60:long".

`hold_mode_for` is the one resolver: the bomb table
(features/policy/autofire.py `_transmute_hold` / `hand`), the legacy chain
(floors.transmute_hold_here -> bomb_policy.transmute_hold_pick), the drone
and Chain rows and the worker all ask it.
"""

MODES = ("long", "pulse", "alternate", "inverted")   # TRANSMUTE_HOLD choices except off
OFF = "off"
FLOOR_MIN, FLOOR_MAX = 1, 999
# The bomb each mode puts on the auto-fire slot (the other one is the hand).
SLOT_BOMB = {"long": "plenty", "pulse": "plenty", "alternate": "plenty", "inverted": "transmuter"}


def parse(text):
    """((from_floor, mode), ...) sorted by from-floor, highest first. Raises
    ValueError on anything malformed: a mode outside MODES (off included), a
    from-floor outside 1..999 or repeated."""
    if text is None:
        return ()
    if not isinstance(text, str):
        raise ValueError("expected text like '60:long,1:inverted'")
    bands, seen = [], set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        floor_s, sep, mode = part.partition(":")
        if not sep:
            raise ValueError(f"band {part!r}: expected from:mode")
        floor_s, mode = floor_s.strip(), mode.strip().lower()
        try:
            floor = int(floor_s)
        except ValueError:
            raise ValueError(f"band {part!r}: from-floor {floor_s!r} is not a whole number") from None
        if not FLOOR_MIN <= floor <= FLOOR_MAX:
            raise ValueError(f"band {part!r}: from-floor must be {FLOOR_MIN}..{FLOOR_MAX}")
        if mode not in MODES:
            raise ValueError(f"band {part!r}: mode must be one of {', '.join(MODES)}")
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
    master = str(cfg.get("transmute_hold", OFF) or OFF).strip().lower()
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
    """"off" | "long" | "pulse" | "alternate" | "inverted" for the floor.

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
    def ok(count):
        return stocked(count, start, running)

    if not ok(transmuter):
        return None
    choice = hand_choice(choice)
    if pick == "veinmorph" and choice in ("veinmorph", "auto"):
        return "veinmorph" if ok(vein) else None
    if pick in RESOURCE_PICKS or (forced and pick not in (None, "pulse")):
        if choice == "veinmorph":
            return "veinmorph" if ok(vein) else None
        return "plenty" if ok(plenty) else None
    return None
