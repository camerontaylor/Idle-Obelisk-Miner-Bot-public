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


def guessed_covers(row, field, new):
    """Rule 4: a step-varying part collapses on a guessed floor."""
    values = part_values(row, field)
    if field == "auto":
        return not same(values) and new.get("raw_auto") is None
    if field == "pulse":
        return not same(values) and new.get("pulse") is False
    if field == "clicks":
        return not same(values) and new.get("clicks") == 0
    if field == "drones":
        return not same(values) and new.get("drones") is None
    return False


def classify(ctx, old, new, diffs):
    """Covered difference fields and the names of the predicates that fired."""
    left = set(diffs)
    hits = []
    destruct = ("mega", "infinity")
    if old.get("auto") in destruct and new.get("auto") in destruct:
        left.discard("auto")
        hits.append("naming")
    old_drones, new_drones = old.get("drones"), new.get("drones")
    if (old_drones and new_drones and "frogger" in old_drones
            and tuple("veinseeker" if s == "frogger" else s for s in old_drones) == tuple(new_drones)):
        left.discard("drones")
        hits.append("frogger")
    if (ctx.get("claim_activity") in ("star_park", "star_follow")
            and ctx.get("row") == "other"
            and old_drones and "starburst" in old_drones
            and new_drones and "starburst" not in new_drones):
        # While the miner moves from one star floor to the next the old star
        # flag is still set: the old suits keep Starburst, the rows use the
        # "everything else" row (plan PR 2, expected differences).
        left.discard("drones")
        hits.append("star_while_moving")
    star_situation = (ctx.get("situation") in STAR_SITUATIONS
                      or ctx.get("claim_activity") in ("star_park", "star_follow"))
    floor = ctx.get("floor") if isinstance(ctx.get("floor"), int) else None
    if (ctx.get("preset") in PRESTIGE_FAMILY and star_situation
            and floor is not None and 19 <= floor <= 21
            and old.get("auto") == "veinmorph" and new.get("auto") == "plenty"):
        left.discard("auto")
        left.discard("drones")
        hits.append("prestige_star_19_21")
    if old.get("activity") == "vein_spend" and ctx.get("claim_activity") == "climb":
        left.clear()
        hits.append("vein_spend_claim")
    if (old.get("activity") == "target_farm"
            and ctx.get("claim_activity") in ("star_park", "star_follow")
            and ctx.get("row") == "star"):
        left.clear()
        hits.append("target_star")
    covered = []
    if not ctx.get("exact"):
        for field in ("auto", "pulse", "clicks", "drones"):
            if field in left and guessed_covers(ctx.get("row_obj"), field, new):
                left.discard(field)
                covered.append(field)
    if covered:
        hits.append("guessed")
    return left, hits, covered
