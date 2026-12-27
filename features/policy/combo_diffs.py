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
        if not same(values) and new.get("raw_auto") is None:
            return True
        # A part that is the same in every step is used even on a guess; the
        # old table's guard 1 kept the applied bomb instead.
        return (same(values) and old is not None and ctx is not None
                and new.get("raw_auto") is not None
                and old.get("auto") == ctx.get("applied")
                and old.get("auto") != new.get("auto"))
    if field == "pulse":
        if not same(values) and new.get("pulse") is False:
            return True
        # The old hold needed an exact floor; a static row pulse applies.
        return (same(values) and old is not None
                and old.get("pulse") is False and new.get("pulse") is True)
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
    return bool(ctx.get("backup") or new.get("backup"))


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
    old_count, new_count = counts.get(old_auto), counts.get(new_auto)
    if not isinstance(old_count, (int, float)) or isinstance(old_count, bool):
        return False
    if not isinstance(new_count, (int, float)) or isinstance(new_count, bool):
        return False
    if new_count <= 0 or old_count <= new_count:
        return False
    return new.get("raw_auto") in (None, new_auto)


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
