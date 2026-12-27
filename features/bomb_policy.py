# features/bomb_policy.py - the auto-fire policy as pure functions
"""One home for the auto-fire rules, shared by the table
(features/policy/autofire.py) and the floors.py wrappers it still calls
(farm_bomb, hunt_bomb, pick_destruct, delve_on, grainbow_hunting,
exp_min_floor take their inputs from this module's memory).

`wanted()` and the helpers only it uses (`deep_early`, `early_or_exp`,
`contract_hold`, `deep_pick`, `deep_category`, `transmute_hold_pick`,
`exp_after_gain`, `exp_over_vein`, `_exp_due`) are the legacy chain's pure
rules. Since phase 3c nothing in the bot calls them: they stay as the
reference the table's tests compare against (`tests/test_arbiter.py`,
`tests/test_mine_holds.py`) and go with the post-3c cleanup.

Pure: every input is an argument (counts, the applied bomb, settings), no
state, no settings module, no clock. The owner policy behind each rule is
documented on the floors.py wrappers.
"""
EARLY = ("plenty", "transmuter")
DESTRUCT = ("mega", "infinity")
EXCESS = "excess"          # tier count / resource_min standing for BOMB_EXCESS
EXP_FLOOR_TIERS = ((0, 38), (300, 19), (EXCESS, 1))  # Exp charges >= c: fire from floor f
EXP_TIER_HYST = 200       # keep firing until the stock is this far below the tier
DESTRUCT_RESUME = 3       # back from Founders at this many times BOMB_DESTRUCT_MIN


def buffered(count, on, buf):
    """Owner 2026-12-07, standard for every bomb that fires while it has
    charges: start only with `buf` charges (BOMB_EXCESS_RANGE, the excess
    hysteresis), once on keep going down to 0. Stops the on/off churn of
    single refilled charges (the Veinmorpher on floor 54, 2026-12-06 23:56)."""
    return count > 0 if on else count >= buf


def exp_over_vein(exp_count, vein_count, applied, ex, ex_range):
    """Watcher 2026-12-09: Exp sat at its cap (~2200) for over an hour while
    the Veinmorpher held the one auto-fire slot (star preference) - both
    stocks grow faster than one slot spends them. True when the Exp Bomb
    should take the slot instead of the Veinmorpher: Exp in excess (`ex`,
    down to `ex` - `ex_range` once firing) and the Veinmorpher not in excess.
    Owner 2026-12-09 17:45: with both in excess the Veinmorpher has priority
    (was: the fuller); Exp gets the slot back once the Veinmorpher's excess is
    spent (`ex` - `ex_range`)."""
    if exp_count is None:
        return False
    exp_on, vein_on = applied == "exp", applied == "veinmorph"
    if exp_count < (ex - ex_range if exp_on else ex):
        return False
    return vein_count is None or vein_count < (ex - ex_range if vein_on else ex)


def vein_farm(count, applied, ex_range):
    """Owner 2026-12-07: while a target farms its veins, the Veinmorpher on
    auto-fire whenever it has the standard buffer (buffered); None while the
    count is unknown (keep what is applied)."""
    if count is None:
        return None
    return buffered(count, applied == "veinmorph", ex_range)


def exp_min_floor(count, tiers, hyst, ex, ex_range):
    """Shallowest floor the Exp Bomb may fire on with `count` charges; `hyst`
    (while it fires) lowers each tier, the excess tier by `ex_range`."""
    floor = 10 ** 6
    for c, f in tiers:
        need = ex - (ex_range if hyst else 0) if c == EXCESS else c - hyst
        if count >= need:
            floor = min(floor, f)
    return floor


def early_count(applied, early):
    """Charges of the resource bomb on auto-fire, else the larger stock."""
    if applied in EARLY and early.get(applied) is not None:
        return early[applied]
    known = [v for v in early.values() if v is not None]
    return max(known) if known else None


def delve_next(enabled, live, early, ex, ex_range):
    """Deep Delve live: switched on and the larger resource stock at `ex`
    (down to ex - ex_range once live); unchanged while no count is known."""
    if not enabled:
        return False
    known = [v for v in early.values() if v is not None]
    if known:
        return max(known) >= (ex - ex_range if live else ex)
    return live


def target_banks_charges(saving):
    """Does an armed build target bank the Plenty / Transmuter charges for its
    own farming? No, never, since owner 2026-12-27: "Regarding the changing of
    the megabomb. Replace those positions with plenty."

    Raising BOMB_DESTRUCT_FLOOR from 60 to 90 took the destruct row out of
    reach on floors 60-89, and with an armed target reserving the resource
    bombs and the Exp Gain gate closed, nothing was left to fire: the live bot
    logged `off (nothing applies and no bomb can fire here: off)` on floors
    87-89 while the shadow answered `plenty` (2026-12-27 12:02-12:10). The
    reservation is a charge-preserving rule, and the owner retired that whole
    class on 2026-12-26 ("Income now exceeds possible expenditure (at auto
    rates). For all bombs.") and already struck the stock thresholds on
    2026-12-16 ("remove the charge saving").

    `targets.saving()` still reports "target <name> armed" - the dashboard and
    the journal show why a bomb slot looks the way it does - so the rule lives
    here, in one named predicate the table (autofire._resource_eligible,
    facts.plenty_fires_here, guards._fallback_ok) and the legacy shadow
    (legacy_autofire._plenty_first_ok, resource_rest below) all ask, instead of
    five copies of the same `startswith` drifting apart."""
    return False


def resource_rest(parked, resource_bombs, resource_min, saving, delve, early, applied, ex, ex_range):
    """'early' or 'off' for when the Exp Bomb is not wanted. `delve` is a
    callable (evaluated only where the legacy code evaluated it)."""
    if parked or not resource_bombs:
        return "off"
    if delve() and not target_banks_charges(saving):
        known = [v for v in early.values() if v is not None]
        if not known:
            return "early"
        return "early" if buffered(max(known), applied in EARLY, ex_range) else "off"
    if saving and (resource_min is None or target_banks_charges(saving)):
        return "off"
    if resource_min is None:
        return "early"
    count = early_count(applied, early)
    if count is None:
        return "early" if applied in EARLY else "off"
    start = ex if resource_min == EXCESS else int(resource_min)
    return "early" if count >= start - (ex_range if applied in EARLY else 0) else "off"


def deep_early(enabled, applied, early, mn):
    """Mine holds (owner 2026-12-05, features/mine_holds.py): on the destruct
    floors a resource bomb replaces Mega / Infinity while the larger resource
    stock is at least `mn` (down to half of it once a resource bomb fires)."""
    if not enabled:
        return False
    known = [v for v in early.values() if v is not None]
    if not known:
        return applied in EARLY
    return max(known) >= (mn // 2 if applied in EARLY else mn)


def early_or_exp(early, applied, exp_count, ex_range):
    """Owner 2026-12-09: "raise Exp bomb priority over the Transmuter" - the
    Transmuter adds little ore (only its secondary chance of a Plenty proc
    applies), and with boosted bomb supply every stock is in surplus. Where
    'early' would put the Transmuter on auto-fire (it is the fuller early
    stock, or already applied), the Exp Bomb goes instead while it has
    charges (buffered: from `ex_range`, once on down to 0). Plenty stays."""
    if exp_count is None or not buffered(exp_count, applied == "exp", ex_range):
        return "early"
    if applied in EARLY:
        pick = applied
    else:
        plenty, trans = early.get("plenty"), early.get("transmuter")
        pick = "transmuter" if (trans if trans is not None else -1) > (plenty if plenty is not None else -1) \
            else "plenty"
    return "exp" if pick == "transmuter" else "early"


def _exp_due(floor, exp_count, applied, tiers, ex, ex_range):
    """The Exp Bomb's own rule: enough charges (buffered) and a floor at
    least the stock's tier floor."""
    hyst = EXP_TIER_HYST if applied == "exp" else 0
    enough = buffered(exp_count, applied == "exp", ex_range)   # was EXP_START_MIN 100
    return enough and floor >= exp_min_floor(exp_count, tiers, hyst, ex, ex_range)


def wanted(floor, exp_count, applied, early, *, tiers, resource_bombs, resource_min, saving, delve,
           prefer, parked, ex, ex_range, destruct_floor, contract=False, deep_resource=False,
           exp_first=False):
    """'exp', 'early', 'destruct', 'off', or None when nothing is known.
    `contract`: a contract floor hold runs (owner 2026-12-05: on a contract
    floor Plenty / Transmuter in excess replace Mega / Infinity).
    `deep_resource`: see deep_early().
    `exp_first` (prestige runs, owner 2026-12-10: "Exp bomb should start
    spending once exp buff had been purchased"): while the Exp Bomb's own
    rule wants it, the destruct floor does not apply, so a climb past
    BOMB_DESTRUCT_FLOOR keeps it firing (Deep Delve and contracts still
    decide as on shallower floors; the Exp Gain hold is
    the table's value rows, applied afterwards)."""
    rest = resource_rest(parked, resource_bombs, resource_min, saving, delve, early, applied, ex, ex_range)
    if contract and rest == "early":
        return "early"
    exp_past_destruct = exp_first and floor is not None and exp_count is not None \
        and _exp_due(floor, exp_count, applied, tiers, ex, ex_range)
    if not parked and floor is not None and floor >= destruct_floor and not exp_past_destruct:
        # `deep_resource` (deep_early()): mine holds clear these floors, the
        # resource bomb marks the rocks; Mega / Infinity when the stock is low
        return "early" if deep_resource else "destruct"
    if prefer and rest == "early":
        return early_or_exp(early, applied, exp_count, ex_range)
    if floor is None or exp_count is None:
        if applied is not None:
            if applied in DESTRUCT + ("founders",):
                return "destruct"
            return applied if applied in ("exp", "off") else rest
        return None
    if _exp_due(floor, exp_count, applied, tiers, ex, ex_range):
        return "exp"
    return early_or_exp(early, applied, exp_count, ex_range) if rest == "early" else rest


def contract_hold(want, *, hold, delve, farming, parked):
    """Owner 2026-12-11: a Deep Delve jump held the contract floor while
    Plenty (2647) and the Transmuter were in excess, but the Veinmorpher
    (in excess, 12-06 rule) and then the Exp Bomb (exp_after_gain) took the
    slot, so the resource stock never fell and Deep Delve never ended.
    During a contract floor hold (`hold`) with Deep Delve live (`delve`:
    the larger resource stock in excess), the resource bomb keeps the
    slot ('early') over the Exp Bomb and the Veinmorpher (owner 2026-12-11
    ~19:20, architecture review c: "the resource bomb keeps the contract
    floor ... Veinseeker excess should pre-empt the next contract hold
    itself, not play inside it"; floor priority "veinmorph" does that by
    following star floors while the Veinmorpher is in excess, which also
    stops Deep Delve). Destructive bombs and a target farming its floor keep
    their own choice. A named resource bomb (Plenty / Transmuter) stays.
    Returns the bomb and whether the rule applies (the hold is on)."""
    if not hold or not delve or farming or parked or want == "destruct" \
            or want in ("mega", "infinity", "founders"):
        return want, False
    return (want if want in EARLY + ("early",) else "early"), True


# Owner 2026-12-11, deep runs: "vein > transmuter > plenty > exp are in descending
# order of value" (waste the ones on the right), BOMB_EXCESS is the avoid-waste
# threshold, and no destructive bombs while any of the four is in excess.
DEEP_VALUE = ("veinmorph", "transmuter", "plenty", "exp")
# Owner 2026-12-12 ("we want to collect super stars and gold ... confirm that
# Veinmorpher or BoP will be used"): settings DEEP_RESOURCE_BOMBS picks the
# resource bombs of the deep order and their rank.
DEEP_RESOURCE_CHOICES = {"transmuter+plenty": ("transmuter", "plenty"),
                         "plenty+transmuter": ("plenty", "transmuter"),
                         "plenty": ("plenty",)}


def deep_value(choice=None, exp=True, plenty_first=False):
    """The deep order for a DEEP_RESOURCE_BOMBS choice (unknown = the default);
    `exp` False (below EXP_MIN_FLOOR) leaves the Exp Bomb out, so an Exp stock
    in excess cannot outrank an available resource bomb there. `plenty_first`
    (PLENTY_FIRST, owner 2026-12-13): the Veinmorpher moves to just after
    Plenty, as `deep_order` does per stock level (`deep_pick` reads this one
    order for both levels)."""
    res = DEEP_RESOURCE_CHOICES.get(str(choice or "").strip().lower(), DEEP_RESOURCE_CHOICES["transmuter+plenty"])
    order = ("veinmorph",) + res + (("exp",) if exp else ())
    if plenty_first and "plenty" in order:
        rest = [n for n in order if n != "veinmorph"]
        i = rest.index("plenty") + 1
        order = tuple(rest[:i] + ["veinmorph"] + rest[i:])
    return order


def resource_fallback(choice=None):
    """The resource pick that replaces a blocked Exp Bomb: "plenty" when
    DEEP_RESOURCE_BOMBS allows only Plenty, else "early" (the larger stock)."""
    return "plenty" if str(choice or "").strip().lower() == "plenty" else "early"


def deep_order(order, choice=None, exp=True, plenty_first=False):
    """A strategy's bomb order with the DEEP_RESOURCE_BOMBS choice applied
    (live `5bd9c50`), for the deep run's value rows: the Plenty / Transmuter
    entries of one stock level take the chosen rank, and an Exp entry is
    dropped when `exp` is False (below EXP_MIN_FLOOR, so an Exp stock in
    excess cannot outrank an available resource bomb). Every other entry,
    including a preset's generic "resource" row, is kept in its place; a
    prestige run's order is passed through untouched by `facts.build`, which
    is where live's deep pick stops too."""
    rank = DEEP_RESOURCE_CHOICES.get(str(choice or "").strip().lower(),
                                    DEEP_RESOURCE_CHOICES["transmuter+plenty"])
    out, emitted = [], set()
    for item in order or ():
        bomb, stock = (item if isinstance(item, (tuple, list)) else (item, None))[:2]
        if bomb == "exp" and not exp:
            continue
        if bomb in DEEP_RESOURCE_CHOICES["transmuter+plenty"]:
            if stock in emitted:
                continue                 # the rank emitted this level together
            emitted.add(stock)
            out.extend((name, stock) for name in rank)
        else:
            out.append((bomb, stock))
    return plenty_before_vein(out) if plenty_first else tuple(out)


def plenty_before_vein(order):
    """Owner 2026-12-13 (PLENTY_FIRST): each Veinmorpher entry moves to just
    after the Plenty entry of the same stock level, when the order has one
    later; other entries keep their places."""
    out = [tuple(item) for item in order]
    for vein in [item for item in out if item[0] == "veinmorph"]:
        i = out.index(vein)
        later = [j for j in range(i + 1, len(out)) if out[j] == ("plenty", vein[1])]
        if later:
            out.pop(i)
            out.insert(later[0], vein)       # after the Plenty entry (indices shifted by the pop)
    return tuple(out)


def deep_category(count, on, ex, ex_range):
    """'excess' (from `ex`, once firing down to `ex` - `ex_range`),
    'available' (from `ex_range`, once firing down to 0: buffered()) or
    'empty' (also when the count is unknown)."""
    if count is None:
        return "empty"
    if count >= (ex - ex_range if on else ex):
        return "excess"
    return "available" if buffered(count, on, ex_range) else "empty"


def deep_pick(want, *, counts, applied, vein_ok, vein_avail_ok, deep, ex, ex_range, order=DEEP_VALUE):
    """The auto-fire bomb of a deep run (auto_prestige off): the most
    valuable stock in excess; with none in excess, `want` from the
    destruct floor (`deep`: Mega / Infinity or the mine-holds resource
    bomb), else the most valuable available stock. The Veinmorpher only
    where `vein_ok` (up to STAR_MAX_FLOOR), when merely available also
    `vein_avail_ok` (from VEINMORPH_MIN_FLOOR). Returns (bomb, reason);
    reason "" = `want` unchanged."""
    cats = {n: deep_category(counts.get(n), applied == n, ex, ex_range) for n in order}
    ok = {n: n != "veinmorph" or vein_ok for n in order}
    # Owner 2026-12-20: an Exp stock in excess no longer outranks the rest
    # (config/strategies.py DEEP_BOMB_ORDER has no "exp excess" entry).
    rich = [n for n in order if ok[n] and cats[n] == "excess" and n != "exp"]
    if rich:
        return rich[0], f"{rich[0]} {counts[rich[0]]} in excess (>= {ex}), most valuable"
    if deep:
        return want, ""
    avail = [n for n in order if ok[n] and (cats[n] == "available" or (n == "exp" and cats[n] == "excess"))
             and (n != "veinmorph" or vein_avail_ok)]
    if avail:
        return avail[0], f"{avail[0]} {counts[avail[0]]} available, most valuable (none in excess)"
    return want, ""


def farm_bomb(early, applied, ex, ex_range, ore=False):
    """While a target farms: the Transmuter, Plenty while Plenty is in excess
    or the Transmuter is empty. `ore` (a challenge counting mined ore, owner
    2026-12-09): Plenty (ores), the Transmuter only while Plenty is empty."""
    plenty, trans = early.get("plenty"), early.get("transmuter")
    if ore:
        return "transmuter" if plenty == 0 and trans else "plenty"
    if trans == 0:
        return "plenty"
    if plenty is None:
        return "plenty" if applied == "plenty" else "transmuter"
    return "plenty" if plenty >= ex - (ex_range if applied == "plenty" else 0) else "transmuter"


def transmute_hold_pick(want, early, *, on, exact, applied, force=False, mode="pulse",
                        vein=None, hand_bomb="plenty", start=0, running=False):
    """Owner 2026-12-11: with the transmute hold on (TRANSMUTE_HOLD,
    features/transmute_hold.py), wherever the policy picks a resource bomb
    ("early", Plenty or the Transmuter) and neither stock is empty, Bomb of
    Plenty goes on auto-fire and the hold fires the Transmuter in slow mode.
    On a guessed floor only where the mode's slot bomb is already applied (the
    owner's guessed-floor rule). The Grainbow hunting exception is gone
    (PR 1 of docs/COMBO_ROWS_PLAN.md).
    `mode` is the floor's band mode (features/policy/hold_bands.py, via
    floors.transmute_hold_mode): long / pulse / alternate as above; inverted
    (docs/INVERTED_HOLD.md, off by default) puts the Transmuter on auto-fire
    and presses the hand bomb (`hand_bomb`, TRANSMUTE_HOLD_HAND_BOMB, with the
    Veinmorpher count `vein`): resource picks press Plenty (the Veinmorpher
    with veinmorph), Veinmorpher picks press the Veinmorpher with veinmorph or
    auto (hold_bands.inverted_hand, the table's own helper). `on` is false
    where the band gives no mode.
    `force` (TRANSMUTE_HOLD_FORCE, owner 2026-12-11 trial: "force on hold
    floor only"): the caller found the miner on the deep hold floor, not
    parked or farming, so any pick (Exp, Veinmorpher, destructive bombs)
    becomes the mode's slot bomb too; not an unknown pick (None) or the farm
    pulse. `start` (stocks.start, owner 2026-12-13): each hold bomb needs that
    many charges to begin, any while the hold runs (`running`: the previous
    decision carried a hold hand; hold_bands.stocked). Returns (want, reason); reason "" when
    nothing changed."""
    from features.policy import hold_bands
    slot = hold_bands.SLOT_BOMB.get(mode)
    forced = bool(force) and want not in (None, "pulse")
    if not on or slot is None:
        return want, ""
    plenty, trans = early.get("plenty"), early.get("transmuter")
    if not exact and applied != slot:
        return want, ""
    if mode == "inverted":
        bomb = hold_bands.inverted_hand(want, choice=hand_bomb, plenty=plenty, transmuter=trans,
                                        vein=vein, forced=forced, start=start,
                                        running=running)
        if bomb is None:
            # owner 2026-12-13: a short Transmuter puts the pulsed bomb on
            # auto-fire at once (the table's `_pulsed_on_auto`)
            if trans is None or hold_bands.stocked(trans, start, running):
                return want, ""
            pulsed = hold_bands.pulsed_bomb(want, choice=hand_bomb, plenty=plenty, vein=vein,
                                            forced=forced, start=start, running=running)
            if pulsed is None or pulsed == want:
                return want, ""
            return pulsed, (f"transmute+pulse: the Transmuter is short ({trans} charges), "
                            f"{pulsed} on auto-fire (picked {want})")
        if want == slot:
            return want, ""
        return slot, (f"transmute+pulse: the Transmuter on auto-fire, {bomb} pressed "
                      f"(picked {want}; {trans} / {vein if bomb == 'veinmorph' else plenty} charges)")
    if not (forced or want in ("early", "plenty", "transmuter")):
        return want, ""
    if not (hold_bands.stocked(plenty, start, running)
            and hold_bands.stocked(trans, start, running)):   # empty, short or unread: the normal rule
        return want, ""
    if want == slot:
        return want, ""
    if forced and want not in ("early", "transmuter"):
        return "plenty", (f"transmute hold forced on the hold floor over {want}: Plenty on auto-fire, "
                          f"the Transmuter held ({plenty} / {trans} charges)")
    return "plenty", f"transmute hold: Plenty on auto-fire, the Transmuter held ({plenty} / {trans} charges)"


def exp_floor_block(want, floor, min_floor, *, vein, early_ok, unknown_blocks=False,
                    resource="early"):
    """Owner 2026-12-12: no Exp Bomb below `min_floor` (EXP_MIN_FLOOR, 0 = no
    limit). Returns (want, reason): an "exp" pick below the floor becomes the
    Veinmorpher when it qualifies, else `resource` (DEEP_RESOURCE_BOMBS: the
    larger stock, or Plenty) when resource bombs are on, else "off". An
    unknown floor blocks nothing unless `unknown_blocks` (a preset minimum)
    says it does."""
    if want != "exp" or not min_floor:
        return want, ""
    if floor is None and not unknown_blocks:
        return want, ""
    if floor is not None and int(floor) >= int(min_floor):
        return want, ""
    pick = "veinmorph" if vein else resource if early_ok else "off"
    where = "floor unknown" if floor is None else f"floor {int(floor)}"
    return pick, f"Exp Bomb held below floor {int(min_floor)} ({where}): {pick}"


def star_exp(parked, floor, exp_count, applied, min_floor, ex, ex_range):
    """Owner 2026-12-06: while star hunting (parked on a star floor) from
    `min_floor` (STAR_EXP_MIN_FLOOR, 0 = never), Exp charges in excess
    (`ex`, down to `ex` - `ex_range` once firing) go on auto-fire, also while
    Grainbow hunting (instead of the Transmuter: the Grainbow run stops
    auto-fire before its own bombs). Needs an exact floor and a known count."""
    if not parked or not min_floor or floor is None or exp_count is None:
        return False
    return floor >= min_floor and exp_count >= (ex - ex_range if applied == "exp" else ex)


def hunt_bomb(early, applied, ex, ex_range):
    """While Grainbow hunting: the Transmuter while in excess, else off.

    # TODO 1b: features/floors.hunt_bomb still calls this; delete the function
    # with that caller (nothing in features/policy/ calls it any more)."""
    count = early.get("transmuter")
    if count is None:
        return "transmuter" if applied == "transmuter" else "off"
    return "transmuter" if count >= (ex - ex_range if applied == "transmuter" else ex) else "off"


def pick_destruct(applied, destruct, mn):
    """Mega or Infinity (more charges, kept until below `mn`), Founders when
    both are low, back from DESTRUCT_RESUME x `mn`."""
    cur = destruct.get(applied)
    if applied in DESTRUCT and (cur is None or cur >= mn):
        return applied
    counts = {n: destruct.get(n) for n in DESTRUCT}
    if all(v is None for v in counts.values()):
        return applied if applied == "founders" else "mega"
    best = max(DESTRUCT, key=lambda n: counts[n] if counts[n] is not None else -1)
    need = mn * DESTRUCT_RESUME if applied == "founders" else mn
    return best if counts[best] >= need else "founders"


def prefer_ranges(prefer):
    """The star preference as a list of (first, last) ranges: None, one range
    or several (owner 2026-12-09: STAR_PREFER_ZONE "virtual+cloud")."""
    if not prefer:
        return []
    if isinstance(prefer[0], (tuple, list)):
        return [tuple(r) for r in prefer]
    return [tuple(prefer)]


def in_prefer(prefer, floor):
    return floor is not None and any(a <= floor <= b for a, b in prefer_ranges(prefer))


def prefer_text(prefer):
    return "+".join(f"{a}-{b}" for a, b in prefer_ranges(prefer))


def veinmorph(floor, count, applied, cap, prefer, ex, ex_range, min_floor=0):
    """Owner 2026-12-06: the Veinmorpher Bomb on auto-fire on floors with
    veins (up to `cap`, settings STAR_MAX_FLOOR; None = no limit): always
    while its stock is in excess (`ex`, down to `ex` - `ex_range` once
    firing), otherwise only inside the star tracking preference `prefer`
    ((first, last) or None) from `ex_range` charges down to 0 (buffered). ("On floors with veins any
    hit kills an ore: the screen is always full.") True / False, or None when
    the floor is not read exactly (keep what is applied). `min_floor`
    (settings VEINMORPH_MIN_FLOOR, owner 2026-12-07: 31, Cloud veins are
    short): below that floor only in excess (owner 2026-12-09 17:55: "inefficient
    vs useless" - above `cap` it stays off, also in excess)."""
    if floor is None:
        return None
    if cap is not None and floor > cap:
        return False
    on = applied == "veinmorph"
    if count is None:
        return on
    if count <= 0:
        return False
    if count >= (ex - ex_range if on else ex):
        return True
    if min_floor and floor < min_floor:
        return False
    return in_prefer(prefer, floor) and buffered(count, on, ex_range)


def hunting(enabled, released, exact_floor, max_floor):
    """False: Grainbow hunting is gone (PR 1 of docs/COMBO_ROWS_PLAN.md).
    The fact reads False, never None, while its last reader is still here
    (plan section 6, the trap): a guessed floor must not block anything.

    # TODO 1b: features/floors.grainbow_hunting still calls this; delete the
    # function with that caller. Nothing in features/policy/ calls it (PR 1 of
    # docs/COMBO_ROWS_PLAN.md removed the rainbow activity and the hunting
    # fact)."""
    return False


def exp_after_gain(want, *, parked, farming, gain_ready, exp_count, applied, ex_range):
    """Owner 2026-12-10: "Suspend switching to veinmorpher after exp threshold
    reached unless exp bomb is depleted" (Veinmorpher income outruns its use).
    Once Exp Gain reached its target (`gain_ready`) and the Exp Bomb has
    charges (buffered: from `ex_range`, once firing down to 0), the Exp Bomb
    replaces the Veinmorpher everywhere, and the star-park "off" (Veinmorpher
    empty) too. A target farming its floor keeps its own bomb. Returns the
    bomb and whether the rule applied (the star-park Veinmorpher rule is then
    skipped)."""
    if farming or not gain_ready or exp_count is None \
            or not buffered(exp_count, applied == "exp", ex_range):
        return want, False
    if want == "veinmorph" or (parked and want in ("off", None)):
        return "exp", True
    return want, True


def exp_buff_fire(want, *, active, exp_count, applied, ex, ex_range, farming, floor, destruct_floor,
                  prestige, min_floor=0):
    """Owner 2026-12-11: while the Elixir "3x Experience" buff is on (`active`),
    the Exp Bomb goes on auto-fire whenever it has charges (buffered: from
    `ex_range`, once firing down to 0). It overrides every other choice (the
    tiers, the deep-run value order, the Veinmorpher rules, the Exp Gain hold,
    the star-park bomb, the contract hold), except:
    - a target farming its floor (`farming`) keeps its bomb;
    - on a floor at or past `destruct_floor` (or an unknown floor) outside
      prestige runs, the destructive / deep-run choice stays unless Exp is in
      excess (`ex`, down to `ex` - `ex_range` once firing). Deep runs rank Exp
      last and fire destructive bombs only when none of the four is in excess
      (owner 2026-12-11). In prestige runs (`prestige`) XP is the run's goal:
      the Exp Bomb already fires past the destruct floor there (wanted
      exp_first), and a charge is worth 3x under the buff, so it fires;
    - (owner 2026-12-18, "no more scarcity for bombs": the 2026-12-11 (g)
      exception that kept a Veinmorpher in excess is removed; the buff lifts
      Exp over the Veinmorpher too.)
    - a preset floor minimum (`min_floor`, platinize 60) blocks the buff
      below it and on an unknown floor.
    Returns (bomb, reason); reason "" = `want` unchanged."""
    if not active or farming or exp_count is None:
        return want, ""
    if min_floor and (floor is None or int(floor) < int(min_floor)):
        # A preset floor minimum (platinize) applies to the buff row too; an
        # unknown floor is below it, so the buff waits for a known floor.
        return want, ""
    on = applied == "exp"
    if not buffered(exp_count, on, ex_range):
        return want, ""
    excess = exp_count >= (ex - ex_range if on else ex)
    if not prestige and not excess and (floor is None or floor >= destruct_floor):
        return want, ""
    if want == "exp":
        return want, ""
    return "exp", f"3x Experience buff: Exp Bomb ({exp_count} charges) instead of {want}"
