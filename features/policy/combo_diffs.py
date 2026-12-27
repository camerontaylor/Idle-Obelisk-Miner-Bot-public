# features/policy/combo_diffs.py - the expected differences between the old
# controls and the combo rows (docs/COMBO_ROWS_PLAN.md PR 2).
"""Named predicates for the differences the grid test and the replay allow.

The inputs are plain dicts:

    old, new   auto, pulse, clicks and drones answers (new also raw_auto,
               the answer before a keep-what-is-applied fallback)
    ctx        preset, situation, floor, exact, claim_activity, row and row_obj

`classify(ctx, old, new, diffs)` returns `(left, hits, covered)`: the fields
still unexplained, the expected predicate names that fired and the guessed
fields covered by rule 4. Both tests/test_combos_grid.py and
tools/strategy_replay.py use it; there is one copy of the predicates.
"""

PRESTIGE_FAMILY = ("prestige", "pets", "happybot")
STAR_SITUATIONS = ("star_park", "star_follow_on", "star_follow_way")


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def part_values(row, part):
    key = "extra" if part == "clicks" else part
    values = [row[key]]
    for step in row.get("steps") or ():
        if key in step:
            values.append(step[key])
    return values


def same(values):
    return len({repr(value) for value in values}) <= 1


def guessed_covers(row, field, new, old=None, ctx=None):
    """Rule 4: a step-varying part collapses on a guessed floor."""
    if not isinstance(row, dict):
        return False
    values = part_values(row, field)
    if field == "auto":
        if not same(values):
            return new.get("raw_auto") is None
        # A part that is the same in every step is used even on a guess, but
        # the answer has to be that bomb or the rules' backup for it.
        return (new.get("raw_auto") is not None
                and ctx is not None and _expected_auto_ok(ctx, new))
    if field == "pulse":
        if not same(values):
            return new.get("pulse") is False
        # A static Transmuter pulse applies on a guess; a static off row
        # never covers a new pulse.
        return (bool(values) and all(value == "transmuter" for value in values)
                and new.get("pulse") is True)
    if field == "clicks":
        if new.get("pulse") is not True:
            # No pulse, no clicks: expected only when the guess dropped the pulse.
            return (not same(part_values(row, "pulse")) and new.get("clicks") == 0)
        # Owner 2026-12-27: in doubt, the most clicks any step names.
        most = max((value or {}).get("clicks", 0) for value in values)
        return new.get("clicks") == most
    if field == "drones":
        # Rule 4 and section 11.1: on a guessed floor the rows always keep
        # the suits, even when every step names the same suits.
        return new.get("drones") is None
    return False


def _resolved(ctx):
    """(auto, drones) resolved from ctx row_obj, floor and exact; or (None, None)."""
    row = ctx.get("row_obj")
    if not isinstance(row, dict):
        return None, None
    from features.policy import combos
    try:
        parts = combos.resolve(row, ctx.get("floor"), bool(ctx.get("exact")))
    except (KeyError, TypeError, ValueError):
        return None, None
    return parts.get("auto"), parts.get("drones")


def _row_suits_ok(ctx, new):
    """The new suits are the row's resolved suits; None only when it says leave."""
    from features.policy import combos
    _auto, suits = _resolved(ctx)
    new_drones = new.get("drones")
    if suits == combos.KEEP:
        return False
    if suits == combos.LEAVE:
        return new_drones is None
    if isinstance(suits, (list, tuple)):
        return new_drones is not None and tuple(new_drones) == tuple(suits)
    return False


def _expected_auto_ok(ctx, new):
    """The new auto is the row's resolved bomb, or the rules' backup for it."""
    from features.policy import combos
    resolved, _suits = _resolved(ctx)
    if resolved == combos.KEEP or not isinstance(resolved, str):
        return False
    raw = new.get("raw_auto")
    expected = raw if raw is not None else ctx.get("applied")
    if new.get("auto") != expected:
        return False
    if expected == resolved:
        return True
    if not (ctx.get("backup") or new.get("backup")):
        return False
    return _backup_expected(ctx, resolved) == expected


def _backup_expected(ctx, resolved):
    """The rule-1 backup the counts and applied bomb give for `resolved`."""
    counts = ctx.get("counts")
    if not isinstance(counts, dict):
        return None
    from features.policy import combos, facts as pf
    cfg = ctx.get("cfg") if isinstance(ctx.get("cfg"), dict) else {}
    try:
        f = pf.Facts(floor=ctx.get("floor"), floor_exact=bool(ctx.get("exact")),
                     applied=ctx.get("applied"), counts=dict(counts),
                     cfg=dict(cfg), stocks=pf.Stocks.from_cfg(cfg))
    except (TypeError, ValueError):
        return None
    below = ctx.get("row") != "target_veins" and combos._below_last_vein(f)
    chosen, _why = combos._backup_choice(resolved, ctx.get("applied"), f, below)
    return chosen


def _naming_ok(ctx, old, new):
    old_auto, new_auto = old.get("auto"), new.get("auto")
    if (old_auto not in ("mega", "infinity") or new_auto not in ("mega", "infinity")
            or old_auto == new_auto):
        return False
    resolved, _suits = _resolved(ctx)
    if resolved != new_auto:
        return False
    counts = ctx.get("counts")
    if not isinstance(counts, dict):
        return False
    values = {name: counts.get(name) for name in ("mega", "infinity")}
    if any(value is not None and not _number(value) for value in values.values()):
        return False
    new_count = values[new_auto]
    if not _number(new_count) or new_count <= 0:
        return False
    if new.get("raw_auto") not in (None, new_auto):
        return False
    # The old pick kept an applied Mega/Infinity above the minimum and chose
    # by its own order on equal counts; ask the old function instead of
    # copying the rule here.
    from features import bomb_policy as bp
    cfg = ctx.get("cfg") if isinstance(ctx.get("cfg"), dict) else {}
    minimum = ctx.get("destruct_min", cfg.get("destruct_min", 50))
    try:
        minimum = int(minimum)
    except (TypeError, ValueError):
        minimum = 50
    return bp.pick_destruct(ctx.get("applied"), values, minimum) == old_auto


def _unknown_stock_ok(ctx, new):
    """Rule 3: the row's bomb stock is unknown, so the applied bomb stays."""
    resolved, _suits = _resolved(ctx)
    if not isinstance(resolved, str):
        return False
    counts = ctx.get("counts")
    if not isinstance(counts, dict) or counts.get(resolved) is not None:
        return False
    return (new.get("raw_auto") is None
            and new.get("auto") == ctx.get("applied")
            and not new.get("backup"))


def _expected_row_ok(ctx, new):
    return _expected_auto_ok(ctx, new) and _row_suits_ok(ctx, new)


def classify(ctx, old, new, diffs):
    """Covered difference fields and the names of the predicates that fired."""
    left = set(diffs)
    hits = []

    def cover(name, fields):
        dropped = [field for field in fields if field in left]
        if not dropped:
            return False
        left.difference_update(dropped)
        hits.append(name)
        return True

    if _naming_ok(ctx, old, new):
        cover("naming", ("auto",))
    if _unknown_stock_ok(ctx, new):
        cover("unknown_stock", ("auto",))
    old_drones, new_drones = old.get("drones"), new.get("drones")
    if (old_drones and new_drones and "frogger" in old_drones
            and tuple("veinseeker" if s == "frogger" else s for s in old_drones) == tuple(new_drones)
            and _row_suits_ok(ctx, new)):
        cover("frogger", ("drones",))
    if (old_drones is None and new_drones is not None
            and ctx.get("exact") is True and ctx.get("applied_exact") is False
            and _row_suits_ok(ctx, new)):
        # The old suit rows' conditions require a known, exact auto-fire slot
        # (drones._condition_holds); the rows do not read the slot, so on an
        # exact floor their suits are used regardless (section 4 mapping).
        cover("unknown_slot", ("drones",))
    if (ctx.get("claim_activity") in ("star_park", "star_follow")
            and ctx.get("row") == "other"
            and old_drones and "starburst" in old_drones
            and new_drones and "starburst" not in new_drones
            and _row_suits_ok(ctx, new)):
        # While the miner moves from one star floor to the next the old star
        # flag is still set: the old suits keep Starburst, the rows use the
        # "everything else" row (plan PR 2, expected differences).
        cover("star_while_moving", ("drones",))
    star_situation = (ctx.get("situation") in STAR_SITUATIONS
                      or ctx.get("claim_activity") in ("star_park", "star_follow"))
    floor = ctx.get("floor") if isinstance(ctx.get("floor"), int) else None
    if (ctx.get("preset") in PRESTIGE_FAMILY and star_situation
            and floor is not None and 19 <= floor <= 21
            and old.get("auto") == "veinmorph" and new.get("auto") == "plenty"
            and _expected_row_ok(ctx, new)):
        cover("prestige_star_19_21", ("auto", "drones"))
    if (old.get("activity") == "vein_spend"
            and ctx.get("claim_activity") == "climb"
            and old.get("auto") == "veinmorph"
            and _expected_row_ok(ctx, new)):
        # Only the old Veinmorpher pick from the vein_spend activity: a
        # destruct or off answer is another rule and must stay unexplained.
        cover("vein_spend_claim", ("auto", "drones"))
    if (old.get("activity") == "target_farm"
            and ctx.get("claim_activity") in ("star_park", "star_follow")
            and ctx.get("row") == "star"
            and _expected_row_ok(ctx, new)):
        cover("target_star", ("auto", "drones"))
    covered = []
    if not ctx.get("exact"):
        for field in ("auto", "pulse", "clicks", "drones"):
            if field in left and guessed_covers(
                    ctx.get("row_obj"), field, new, old, ctx):
                left.discard(field)
                covered.append(field)
    if covered:
        hits.append("guessed")
    return left, hits, covered
