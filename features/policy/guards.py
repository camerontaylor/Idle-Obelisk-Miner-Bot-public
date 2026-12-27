# features/policy/guards.py - the guards that run after the bomb table
"""Guards 1 to 4 and 6 of docs/ARCHITECTURE_PROPOSAL.md section 7.8, for the
auto-fire bomb (guard 5 is the fixed drone toggles, phase 4).

They run after every table, in every strategy, and each returns the bomb and
the reason the journal records:

1. Guessed floor. A row that depends on the floor may only keep the current
   state or switch off. Owner 2026-12-12 (commit 5e5218c): switching off is
   not safer, so the applied bomb is kept. Exceptions: target farming (its
   floor move is the evidence), Grainbow hunting known to be on, a strategy
   whose Exp rule allows a guessed floor (`bombs.exp.floor_estimate_ok`,
   Happy-Bot), the 3x Experience buff row (owner g/h, floor-independent), and
   resource bombs switched off by the step setting (the off is that setting,
   not a guess).
2. Destructive bombs need an exact floor.
3. An `unknown` stock keeps what is applied. It never counts as empty. The
   eligibility rules already do this per bomb; this is the final net.
   Founders has no tracked stock at all (`facts.UNTRACKED`), so this guard
   never rejects it.
4. The screen is the truth for the slot: the stock hysteresis in
   features/policy/facts.py starts from the bomb that is firing, not from a
   remembered count.
6. Paused: nothing actuates, so the applied bomb stays.
7. Exp floor (owner 2026-12-12, live `68ce27a`): no Exp Bomb below
   `EXP_MIN_FLOOR` (0 = no limit) or the preset's own `bombs.exp.min_floor`
   (platinize), whichever is higher (`exp_floor_limit`; live's
   `floors.exp_floor_min()` uses the same max), after every row that can pick
   it (the 3x buff, the star and value rows). An Exp pick below the floor
   becomes the Veinmorpher when its row qualifies, else the resource bomb
   when the resource rule itself would fire one (live `exp_floor_early_ok`,
   `0d58b78` + `dbcab11`: not while a target saves, not below the charge
   threshold; parking is no reason), else off. Under DEEP_RESOURCE_BOMBS
   `plenty` the fallback is Plenty alone (live `bp.resource_fallback`).
   The prestige's forced bomb is exempt (row 1 is an input). It runs last and
   therefore wins over guard 1's "guessed floor keeps applied": it only ever
   moves *away* from Exp, and the owner's rule says a guessed floor uses the
   guess. An *unknown* floor (no read and no guess) keeps the table's answer,
   which is guard 1's own rule: the arbiter no longer overrides it (audit B1).

The guard list does not change a bomb for a bomb's own reason; it only keeps
or switches off, as the design says (guard 7 is the owner's exception: it
substitutes the next choice instead).
"""
from features import bomb_policy as bp
from features.policy import facts

KEEP_SKIP = (None, "pulse")


def _keep(f):
    return f.applied if f.applied not in KEEP_SKIP else None


def apply(f, bomb, reason):
    """(bomb, reason) after guards 1, 2, 3 and 6, then guard 7 (the Exp
    floor), which runs on whatever those produced so it also replaces an Exp
    they kept."""
    return _exp_floor(f, *_keep_or_off(f, bomb, reason))


def _keep_or_off(f, bomb, reason):
    """Guards 1, 2, 3 and 6: keep or switch off, never change a bomb for a
    bomb's own reason."""
    # Guard 6: nothing actuates while paused.
    if f.paused:
        keep = _keep(f)
        return keep, f"guard 6 (paused): kept {keep or 'as is'} ({reason})"
    # Guard 2: a destructive bomb may only fire on an exact floor.
    if bomb in ("mega", "infinity", "founders") and not f.floor_exact:
        keep = _keep(f)
        return keep, f"guard 2 (exact floor): {bomb} needs an exact floor, kept {keep or 'as is'}"
    # Guard 1: an uncertain floor keeps the applied bomb.
    if not f.floor_exact:
        if f.activity == "target_farm" or f.hunting is True:
            return bomb, reason
        if bomb == "exp" and f.exp.get("floor_estimate_ok"):
            return bomb, reason
        if bomb == "exp" and f.exp_buff and not f.prestige \
                and bool(f.cfg.get("exp_buff_autofire", True)):
            # The 3x buff row (owner g/h) does not read the floor; the live
            # buff rule fires on a guessed floor too (3b, 2026-12-12).
            return bomb, reason
        if bomb == "off" and f.applied in facts.EARLY and not f.resource_bombs:
            return bomb, reason
        keep = _keep(f)
        return keep, f"guard 1 (uncertain floor): kept {keep or 'as is'} ({reason})"
    # Guard 3: a bomb with an unknown stock is never started; it may only be
    # kept when it is already the applied bomb. Founders has no tracked stock
    # (review follow-up 1, F1), so it is never rejected here.
    if bomb not in (None, "off") and bomb not in facts.UNTRACKED \
            and bomb != f.applied and f.level(bomb) == facts.UNKNOWN:
        keep = _keep(f)
        return keep, f"guard 3 (unknown stock): {bomb} stock not read, kept {keep or 'as is'}"
    return bomb, reason


def exp_floor_limit(f):
    """Guard 7's limit: the owner's `EXP_MIN_FLOOR` (`cfg`) and the preset's
    own `bombs.exp.min_floor` (platinize), whichever is higher. The arbiter
    folds it here rather than patching the table's answer afterwards (audit
    B1): live's `floors.exp_floor_min()` uses the same max."""
    return max(facts._int(f.cfg.get("exp_min_floor"), 0),
               facts._int(f.exp.get("min_floor"), 0))


def exp_floor_blocks(f, bomb):
    """Guard 7's trigger: an Exp pick below `exp_floor_limit` on a known
    floor (a guess counts: the owner's rule; an unknown floor keeps the
    table's answer, guard 1). The prestige's forced bomb is an input and a
    paused bot changes nothing, so both are exempt."""
    if bomb != "exp" or f.forced or f.paused:
        return False
    limit = exp_floor_limit(f)
    if not limit:
        return False
    return f.floor is not None and int(f.floor) < limit


def exp_floor_substitute(f, bomb, reason):
    """Guard 7's own answer for a blocked pick: the Veinmorpher when its row
    qualifies, else the resource bomb (`_exp_floor_pick`), else off - the
    owner's rule, unchanged (`bomb_policy.exp_floor_block`). It is public so
    the auto-fire table can run it *before* the transmute hold rows (audit B4,
    corrected by review follow-up N3), where the hold reshapes the substitute
    and `hand` follows it. A substitute whose stock was not read keeps the
    applied bomb (guard 3's rule)."""
    limit = exp_floor_limit(f)
    pick = _exp_floor_pick(f)
    unread = _unread_stock(f, pick)
    if unread:
        # Guard 3's rule for the substitute: never name a bomb whose stock was
        # not read. The actuation would keep the slot, so the journal must say
        # so too instead of naming the unread pick.
        keep = _keep(f)
        return keep, (f"guard 7 (Exp floor): no Exp Bomb below floor {limit} "
                      f"(floor {int(f.floor)}), {unread}, kept {keep or 'as is'}")
    return pick, (f"guard 7 (Exp floor): no Exp Bomb below floor {limit} "
                  f"(floor {int(f.floor)}), {pick}")


def _exp_floor(f, bomb, reason):
    """Guard 7 (owner 2026-12-12, live `68ce27a`): no Exp Bomb below
    `EXP_MIN_FLOOR` or the preset's own minimum (0 = no limit). The pick
    becomes the Veinmorpher when its row qualifies, else the resource bomb
    (`_exp_floor_pick`), else off - the same shape as
    `bomb_policy.exp_floor_block`. The prestige's forced bomb is an input, so
    it is exempt; a guessed floor uses the guess (the owner's rule), which is
    why this runs after guard 1 and wins over its "kept as is". An unknown
    floor keeps the table's answer: that is guard 1's rule, and the arbiter no
    longer overrides it (`unknown_blocks`). This is the net for a caller that
    applies the guards directly; the auto-fire table runs the same substitute
    before its hold rows (`exp_floor_substitute`)."""
    if not exp_floor_blocks(f, bomb):
        return bomb, reason
    return exp_floor_substitute(f, bomb, reason)


def _exp_floor_pick(f):
    """Guard 7's substitute in live's order (`bomb_policy.exp_floor_block`):
    the Veinmorpher when its row would fire, else the resource fallback when
    the resource rule would fire one, else off. `bp.resource_fallback` names
    the concrete "plenty" under DEEP_RESOURCE_BOMBS `plenty` (never the
    Transmuter); otherwise the category "early" (the larger stock)."""
    if _vein_row(f):
        return "veinmorph"
    if not _fallback_ok(f):
        # Owner 2026-12-15: never off while another bomb can fire; the
        # table's fallback without Exp (the bomb this guard blocks).
        from features.policy import autofire
        return autofire.fallback_pick(f, exclude=("exp",)) or "off"
    return bp.resource_fallback(f.cfg.get("deep_resource_bombs"))


def _fallback_ok(f):
    """live `floors.exp_floor_early_ok(None, ...)` (`0d58b78` and `dbcab11`):
    may the Exp floor block fall back to a resource bomb? Only where the
    resource rule itself would fire one - not below the charge threshold
    (`resource_min`; an armed target no longer holds charges back, owner
    2026-12-27). Parking is no reason to stop: live
    passes `parked=None`, because on a star floor the deep pick fires resource
    bombs."""
    if not f.resource_bombs:
        return False
    return bp.resource_rest(None, True, f.cfg.get("resource_min"), f.saving,
                            lambda: f.delve_live,
                            {name: f.count(name) for name in facts.EARLY},
                            f.applied, f.stocks.excess, f.stocks.band) == "early"


def _unread_stock(f, pick):
    """'<bomb> stock not read' when guard 3 would reject the substitute, else
    "". A concrete bomb (Plenty under DEEP_RESOURCE_BOMBS `plenty` included) is
    rejected unless it is already applied (guard 3); the category "early" is
    rejected when no resource bomb's stock is known, because the actuation
    would have nothing to pick."""
    if pick == "early":
        return "" if any(f.level(name) != facts.UNKNOWN for name in facts.EARLY) \
            else "resource stocks not read"
    if pick in (None, "off") or pick in facts.UNTRACKED or pick == f.applied:
        return ""
    return "" if f.level(pick) != facts.UNKNOWN else f"{pick} stock not read"


def _vein_row(f):
    """The Veinmorpher's own row would fire here (`_vein_eligible`): its stock
    is there and the floor allows it. Guard 1's guessed-floor rule is kept: on
    a guessed floor only an applied Veinmorpher qualifies."""
    from features.policy import autofire
    return autofire._vein_eligible(f, None)
