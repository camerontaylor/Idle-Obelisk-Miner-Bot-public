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

The guard list does not change a bomb for a bomb's own reason; it only keeps
or switches off, as the design says.
"""
from features.policy import facts

KEEP_SKIP = (None, "pulse")


def _keep(f):
    return f.applied if f.applied not in KEEP_SKIP else None


def apply(f, bomb, reason):
    """(bomb, reason) after guards 1, 2, 3 and 6."""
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
