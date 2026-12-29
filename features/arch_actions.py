"""Enact an Archaeology plan: set the stat split and buy upgrade rows
(config/arch_plan.py, docs/ARCH_PLAN.md).

This is the acting half of features/archaeology.py, which reads the same
screens and whose geometry, navigation and readers are reused here. Nothing
is tapped that was not identified in the frame being looked at:

  * a row's buy button is at (BUY_X, panel top + BUY_DY), and its mean red
    says whether the row can be afforded (lit 144-161, dark 78-93 on the
    frames of 2026-12-25; the same LIT_MIN_RED as features/targets.py);
  * a stat's minus and plus sit at (MINUS_X|PLUS_X, stat base + STAT_BUTTON_DY),
    where the bases are the "Stat Points" line top plus 0, 200, ... 800;
  * every tap is verified by reading the level box or the stat value again.
    A tap that changes nothing stops the work on that row or stat instead of
    being repeated, so a wrong button or a dialog can cost at most one tap.

The result of a run is saved to temp/archaeology/apply_latest.json (and a
timestamped copy), which also carries the balances and the time of the next
worthwhile check: `due()` reads it for the accrual tick.
"""
import math
import shutil
import time
from pathlib import Path

from config import arch_plan
from core import stuck_guard
from config.json_store import atomic_write_json
from features import archaeology as arch
from features import ui_nav

OUT_DIR = arch.OUT_DIR

# Buy button: x 658-801, y top+39 to top+128 on the 900x1600 frames.
BUY_X, BUY_DY = 730, 83
BUY_BOX = (685, 45, 780, 120)      # (dx1, dy1, dx2, dy2) around the button, for the lit test
LIT_MIN_RED = 125
# config/arch_plan.CURRENCIES -> the keys features/archaeology.read_header
# returns. Gems are deliberately absent: the Archaeology header does not show
# them, so their balance is unknown rather than zero.
BALANCE_KEYS = {"common": "common", "rare": "rare", "epic": "epic",
                "legendary": "legendary", "mythic": "slot5"}                  # lit buy/minus 144-166, dark 78-93 (frames 2026-12-25)

# Stat panels: minus and plus beside the value box, 200 px apart down the list.
MINUS_X, PLUS_X, STAT_BUTTON_DY = 190, 310, 157
STAT_BUTTON_BOX = (-16, -14, 16, 14)
STAT_PITCH = arch.STAT_PITCH

# Upgrade costs grow by a fixed factor per level: cost(level n) = base x g^(n-1)
# (game wiki, read 2026-12-25). A plan gives one `amount` for a row's whole
# remaining ladder, so the per-level costs have to be recovered from it.
COST_GROWTH = 1.2                  # fragment rows
GEM_COST_GROWTH = 1.05             # gem rows
AFFORD_TOLERANCE = 1e-9            # relative, for the ladder's own float error

BUY_WAIT_S = 2.5                   # how long a bought level may take to show
# First live run, 2026-12-25 20:21: a tap 3 px from the centre of a lit buy
# button, on a list still for 1.5 s, bought nothing (row 22 still 5/10 on an
# agent-job capture afterwards, neighbours untouched). The press was the adb
# minimum of 100 ms. So a row that does not take is tried once more with a
# longer press, and the frames are kept either way: without them there is
# nothing to tell "the press was too short" from "something opened".
# The Archaeology buy buttons do not take the adb minimum press (100 ms):
# the first live run on 2026-12-25 20:21 pressed a lit button with 222 epic
# against a cost of 19 and bought nothing, and the 21:16 run bought on the
# 320 ms retry after the normal press had again done nothing
# (temp/archaeology/apply_frames/20261225_211639/note.json). So the proven
# hold is now the first press, and the retry is longer still. The stat +/-
# buttons are not affected: the 21:34 run moved a point on one plain press.
# A prestige resets the game to floor 1 and the menus are unreachable while
# it happens, so a tick that lands in the seconds after one reads a page in
# transition. Live 2026-12-26: the 00:18:24 tick came 18 s after a prestige
# and read both fragment balances as '?', and the 00:49:26 tick came 14 s
# after one and failed with "Archaeology Upgrades list did not show". Before
# tonight the account had not prestiged for 9.9 days, so a 1800 s timer never
# collided with anything; pets cycles of 21-31 minutes sit close enough to 30
# that the tick keeps landing just after one.
PRESTIGE_QUIET_S = 150
BUY_HOLD_MS = 320
BUY_RETRY_HOLD_MS = 640
FRAMES_KEEP = 3
STAT_WAIT_S = 1.5
TAP_GAP_S = 0.25


def _poll_steps(timeout_s, step_s=TAP_GAP_S):
    """Iterate until `timeout_s` has elapsed, at most `ceil(timeout_s/step_s)+1`
    times. The count is what ends the loop when the caller's `sleep` does not
    advance the clock -- a mocked sleep in a test -- which is the same rule
    core/poll.poll_frames follows and for the same reason: without it such a
    caller spins at full speed until the real deadline passes (that spin was
    ~50000 frame allocations and 10.5 s of the 13 s of tests/test_arch_plan.py).
    With a real clock a step costs at least `step_s` plus a capture, so the
    deadline binds first and the count never does."""
    deadline = time.time() + timeout_s
    for _ in range(int(math.ceil(timeout_s / step_s)) + 1):
        if time.time() >= deadline:
            return
        yield


MAX_LIST_SCROLLS = arch.MAX_LIST_SCROLLS
STAT_TAP_BUDGET = 400              # a whole respec is ~100 taps; a runaway loop is not
RESULTS_KEEP = 20


def _tap(tap, x, y, hold_ms=None, name=None):
    """Tap, asking for a longer press and naming the button where the
    caller's tap supports it (features/workflows passes both through to
    core/tapper, which keys the stuck guard by `name`; the test fakes need
    not take either)."""
    try:
        return tap(x, y, hold_ms=hold_ms, name=name)
    except TypeError:
        return tap(x, y)


class ApplyError(RuntimeError):
    """The plan could not be enacted safely; the run stops and says why."""


# --- reading the buttons ------------------------------------------------------

def _mean_red(img, box):
    x1, y1, x2, y2 = box
    patch = img[max(0, y1):max(0, y2), max(0, x1):max(0, x2)]
    return float(patch[:, :, 2].mean()) if patch.size else 0.0


def buy_box(top):
    dx1, dy1, dx2, dy2 = BUY_BOX
    return (dx1, top + dy1, dx2, top + dy2)


def buy_lit(img, top):
    """True when a row's buy button is lit, i.e. the cost is affordable."""
    return _mean_red(img, buy_box(top)) >= LIT_MIN_RED


def stat_base(stat_top, index):
    return stat_top + index * STAT_PITCH


def stat_button_lit(img, stat_top, index, plus):
    x = PLUS_X if plus else MINUS_X
    y = stat_base(stat_top, index) + STAT_BUTTON_DY
    dx1, dy1, dx2, dy2 = STAT_BUTTON_BOX
    return _mean_red(img, (x + dx1, y + dy1, x + dx2, y + dy2)) >= LIT_MIN_RED


# --- the stat split -----------------------------------------------------------

def _read_split(screen):
    img = screen()
    if not arch._on_arch(img) or arch.popup_open(img):
        raise ApplyError("left the Archaeology Upgrades list")
    top = arch.stat_points_top(img)
    if top is None or not arch.STAT_POINTS_TOP[0] <= top <= arch.STAT_POINTS_TOP[1]:
        raise ApplyError("the stat panels are not at the top of the list")
    split, unspent, failed = arch.read_split(img)
    if split is None or unspent is None:
        raise ApplyError(f"stat split not read ({'; '.join(failed) or 'no values'})")
    return img, top, split, unspent


def with_remainder(target, available, remainder):
    """`target` with every point it does not name added to the `remainder`
    stat, so a split written for N points still spends N + k of them.

    A plan's split is absolute, and the account's point total is not: a
    level-up grants a point, and the owner spends points by hand. Without a
    remainder both end badly. The granted point stays unspent forever, because
    the split names a total the account has already passed; and a point the
    owner put somewhere by hand is tapped back out, because that stat now
    exceeds its target (owner 2026-12-28, having just put a level's point into
    Strength: "That shouldn't be removed. And if another appears it should be
    set somewhere").

    Naming the stat is the whole mechanism. The surplus is deterministic and
    it is the plan's choice, not wherever the point happened to be dropped, so
    a hand-placed point is kept when it agrees with the plan and moved when it
    does not - both of which are the plan doing its job.

    `remainder` of None returns the target unchanged: that is the behaviour
    before this field, a surplus left unspent.
    """
    if remainder is None:
        return dict(target)
    spare = available - sum(target.values())
    if spare <= 0:          # nothing over; a shortfall is the caller's to report
        return dict(target)
    return {k: v + spare if k == remainder else v for k, v in target.items()}


def apply_split(screen, tap, sleep, target, log, cancelled=None, dry_run=False, record=None,
                remainder=None):
    """Tap the stat minus and plus buttons until the split matches `target`.
    Points are freed first, then spent, so the plan never needs more points
    than the account has. `remainder` names the stat that takes every point
    `target` does not name, so a level-up never leaves one unspent. `record`
    is filled as the taps happen, so a run cut short still reports what it
    changed. Returns that record; raises ApplyError only when the screen is
    not the one expected."""
    record = record if record is not None else {}
    # The asked-for target goes in before the read, so a read that raises
    # still leaves a record saying what was wanted.
    record.update({"target": dict(target), "taps": 0, "changed": False,
                   "skipped": None, "failed": record.get("failed") or []})
    img, top, split, unspent = _read_split(screen)
    record.update({"before": dict(split), "unspent_before": unspent,
                   "after": dict(split), "unspent_after": unspent})
    available = sum(split.values()) + unspent
    # Read the points first, then decide the target: the surplus is only
    # knowable once the account's own total is on screen.
    asked, target = dict(target), with_remainder(target, available, remainder)
    record["target"] = dict(target)
    if remainder is not None:
        record["remainder"] = remainder
        record["asked"] = asked
        record["spare"] = sum(target.values()) - sum(asked.values())
    if target == split:
        record["skipped"] = "already set"
        return record
    if sum(target.values()) > available:
        record["skipped"] = f"plan wants {sum(target.values())} points, the account has {available}"
        record["failed"].append(record["skipped"])
        return record
    # Down first: a plus is dead until the minus taps have freed the points.
    order = ([(k, -1) for k in arch.STAT_KEYS if target[k] < split[k]]
             + [(k, +1) for k in arch.STAT_KEYS if target[k] > split[k]])
    if dry_run:
        record["skipped"] = "dry run"
        record["failed"] = []
        record["plan"] = [{"stat": k, "from": split[k], "to": target[k]} for k, _d in order]
        log(f"[ARCHPLAN] dry run: stats {split} -> {target}")
        return record
    # One tap moves one point, so a plan that moves Perception 18 -> 0 is
    # 18 taps on one button and the click-loop detector reads it as a stuck
    # click (it fired twice on the 16:32 run of 2026-12-26). The repetition
    # is the design: the loop is bounded by STAT_TAP_BUDGET and every tap is
    # confirmed by re-reading the split. The buy taps stay watched, because
    # that is where a press that changes nothing can repeat.
    with stuck_guard.scope("arch_split"):
        for key, step in order:
            index = arch.STAT_KEYS.index(key)
            x = PLUS_X if step > 0 else MINUS_X
            while split[key] != target[key]:
                if cancelled and cancelled():
                    raise ApplyError("cancelled")
                if record["taps"] >= STAT_TAP_BUDGET:
                    record["failed"].append(f"stat {key}: tap budget spent")
                    break
                if not stat_button_lit(img, top, index, step > 0):
                    record["failed"].append(
                        f"stat {key}: the {'plus' if step > 0 else 'minus'} button is dark at {split[key]}")
                    break
                tap(x, stat_base(top, index) + STAT_BUTTON_DY)
                record["taps"] += 1
                want = split[key] + step
                moved = False
                for _ in _poll_steps(STAT_WAIT_S):
                    sleep(TAP_GAP_S)
                    img, top, now_split, unspent = _read_split(screen)
                    if now_split[key] == want:
                        split, moved = now_split, True
                        break
                    if now_split != split:          # something else moved: re-plan from what is there
                        split = now_split
                        break
                record["after"], record["unspent_after"] = dict(split), unspent
                record["changed"] = record["after"] != record["before"]
                if not moved:
                    record["failed"].append(f"stat {key}: a tap at {split[key]} changed nothing")
                    break
    record["after"], record["unspent_after"] = dict(split), unspent
    record["changed"] = record["after"] != record["before"]
    if record["after"] != target and not record["failed"]:
        record["failed"].append(f"stats ended at {record['after']}, not {target}")
    log(f"[ARCHPLAN] stats {record['before']} -> {record['after']} in {record['taps']} tap(s)"
        + (f"; {len(record['failed'])} problem(s)" if record["failed"] else ""))
    return record


# --- buying rows --------------------------------------------------------------

def _rows_by_id(img):
    """{engine row: the row as read} for every identified panel in the frame,
    whether or not its level box could be read."""
    return {r["row"]: r for r in arch.read_rows(img) if r.get("row") is not None}


FRAMES_PER_ATTEMPT = 8          # each attempt keeps its own, so neither crowds the other out


def _wait_for_level(screen, sleep, row, want, cap, cancelled, frames=None, label=""):
    """True once the row shows `want`, or vanished because `want` is its cap
    (a maxed row is hidden; a row still on screen whose level cannot be read
    is never counted as bought). None when the frame is no longer the
    Upgrades list: a popup or anything else the reader does not know, which
    must stop the plan rather than let it tap on across a dialog.
    `frames` collects this attempt's frames; the frame that decides the
    outcome is always kept, however many were taken before it."""
    for _ in _poll_steps(BUY_WAIT_S):
        sleep(TAP_GAP_S)
        if cancelled and cancelled():
            raise ApplyError("cancelled")
        img = screen()

        def keep(why):
            if frames is not None:
                if len(frames) >= FRAMES_PER_ATTEMPT:
                    frames.pop(len(frames) - 1)     # the deciding frame wins the last slot
                frames.append((f"{label}_{len(frames):02d}{why}", img))

        left = not (arch._on_arch(img) and arch._upgrades_visible(img)) or arch.popup_open(img)
        if left:
            keep("_left")
            return None
        rows = _rows_by_id(img)
        bought = False
        if row in rows:
            level = rows[row].get("level")
            bought = level is not None and level >= want
        elif cap is not None and want >= cap:
            bought = True           # bought to the cap: the game hides the row
        keep("_bought" if bought else "")
        if bought:
            return True
    return False


def _walk(screen, swipe, sleep, cancelled, visit):
    """Walk the Upgrades list from where it stands to its end, calling
    `visit(img, rows)` on each frame. `visit` returns True to stay where it is
    (the frame changed and must be looked at again), False to scroll on, or
    "stop" when there is nothing left to look for, so a plan whose rows are
    all near the top costs no further drags. Returns the number of scrolls."""
    scrolls = 0
    while True:
        if cancelled and cancelled():
            raise ApplyError("cancelled")
        img = screen()
        if not arch._on_arch(img) or arch.popup_open(img):
            raise ApplyError("left the Archaeology Upgrades list")
        answer = visit(img, sorted(arch.read_rows(img), key=lambda r: r["top"]))
        if answer == "stop":
            return scrolls
        if answer:
            continue
        if scrolls >= MAX_LIST_SCROLLS:
            return scrolls
        sig = arch._signature(img)
        swipe("up", arch.LIST_SCROLL_AREA, arch.SCROLL_DISTANCE, arch.SCROLL_MS)
        scrolls += 1
        if arch._signature(arch._settled(screen, sleep, cancelled)) == sig:
            return scrolls          # the end of the list


def scan_rows(screen, swipe, sleep, wanted, cancelled=None):
    """One pass down the list without a tap: {row: (level, cap, affordable)}
    for the planned rows that are in it."""
    found = {}

    def visit(img, rows):
        for r in rows:
            row = r.get("row")          # a locked row carries no "row" key at all
            if row in wanted and row not in found and r.get("level") is not None:
                found[row] = (r["level"], r.get("max"), buy_lit(img, r["top"]))
        return "stop" if len(found) == len(wanted) else False

    _walk(screen, swipe, sleep, cancelled, visit)
    return found


def have(balances, currency):
    """What the Upgrades header says is in the purse for a plan currency, or
    None when it cannot say. The header names the fifth tier `slot5`, so a
    plain balances[currency] reads 0 for mythic and the accrual gate then
    believes a mythic row can never be afforded; gems are not in the header
    at all, and None keeps them out of the estimate instead of reading 0."""
    key = BALANCE_KEYS.get(currency)
    if key is None:
        return None
    value = (balances or {}).get(key)
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def growth(row, specs=None):
    """The cost factor per level for a row: gem rows climb more slowly than
    fragment rows. An unknown row is assumed to be a fragment row, which is
    the steeper of the two, so the estimate stays on the cautious side."""
    try:
        spec = (arch_plan.row_specs() if specs is None else specs).get(row) or {}
    except Exception:              # noqa: BLE001 - an estimate never fails a run
        return COST_GROWTH
    return GEM_COST_GROWTH if spec.get("kind") == "gem" else COST_GROWTH


def level_costs(amount, to_go, factor, from_level=None, to_level=None):
    """Split a plan's single `amount` into what each of the `to_go` levels
    actually costs, cheapest first.

    An even split (`amount / to_go`, up to 2026-12-26) answers the wrong
    question. The allocator only ever asks "can I afford the next single
    level", and on a x1.2 ladder the average is nowhere near that level's
    price: row 30's 1040 legendary over five levels averages 208, while
    level 16 really costs about 140 and level 20 about 290. The row was
    refused at 123 legendary on 2026-12-26 02:35 though its button was
    nearly within reach. Overstating the next level only ever delays a buy,
    so this never mis-bought - it just waited longer than it had to.

    `from_level` is the level `amount` was costed from, and without it a
    partial buy quietly makes the estimate worse rather than better (CRQ on
    PR #188). `amount` covers the whole ladder the plan was written for; once
    some of it is bought, `to_go` shrinks but `amount` does not, so the SAME
    total is spread over FEWER levels and every remaining level is priced too
    high. Row 30's 1040 over five levels, after three are bought, prices the
    fourth at about 473 instead of 240 - nearly double, and the row then
    waits for fragments it does not need. With `from_level` the full original
    ladder is rebuilt and the bought levels are dropped off the front, which
    is the ladder the game is actually charging.

    The error was always in the safe direction - over-stating delays a buy
    and never mis-buys - which is exactly why it could sit there unnoticed."""
    if to_go <= 0:
        return []
    amount = float(amount)
    planned = to_go
    if from_level is not None and to_level is not None and to_level > from_level:
        planned = max(to_go, to_level - from_level)
    if factor <= 1.0:              # no growth: the even split is correct
        return [amount / planned] * to_go
    first = amount * (factor - 1.0) / (factor ** planned - 1.0)
    ladder = [first * factor ** i for i in range(planned)]
    return ladder[planned - to_go:]


def affordable_levels(ladder, pocket):
    """How many levels off the front of `ladder` fit in `pocket`, and what
    they take. Levels are bought cheapest first, so this is a running sum.

    The comparison carries a relative tolerance because `level_costs` builds
    the ladder by multiplication: three levels for 90 sum to
    90.00000000000001, and a strict test then refused the third level on a
    pocket of exactly 90 where the old even split allowed it (CodeRabbit on
    PR #178). An exact fit has to count as affordable; a pocket genuinely
    under the cost still does not."""
    taken, spent = 0, 0.0
    slack = abs(pocket) * AFFORD_TOLERANCE
    for step in ladder:
        if spent + step > pocket + slack:
            break
        spent += step
        taken += 1
    return taken, spent


def allocate(wanted, order, found, max_buys, costs=None, balances=None):
    """How many levels of each row this run may buy, handing out both budgets
    in plan order: the run budget (review of PR #157) and the fragments
    themselves. `costs` is {row: (currency, amount[, from_level])} from the plan, `amount`
    being what the row's remaining levels are expected to take altogether.

    The fragment budget is what makes the plan's order bind. Without it the
    allowance only limited how many taps each row got, and the buying pass
    walks the list top to bottom, so on 2026-12-25 21:22 row 20 (last in the
    plan) spent 230 of the 308 epic on one level and row 21, which the plan
    put ahead of it and which would have maxed the row, was left at "cost not
    affordable". The lit button is still the only thing that spends: these
    costs are estimates, so a high one only delays a row to a later run and a
    low one only returns the old behaviour.

    Returns ({row: levels}, {row: why not})."""
    allowance, why, left = {}, {}, max_buys
    purse = {}
    for row in order:
        if row not in found:
            why[row] = "row not found in the list"
            continue
        level, _cap, lit = found[row]
        to_go = wanted[row] - level
        if to_go <= 0:
            why[row] = "already at the planned level"
            continue
        if not lit:
            why[row] = "cost not affordable"
            continue
        if left <= 0:
            why[row] = "run budget spent"
            continue
        room, ladder, currency = to_go, None, None
        cost = (costs or {}).get(row)
        if cost:
            # (currency, amount) or (currency, amount, from_level): the third
            # field is optional so a caller that never part-bought a ladder -
            # and every test written before 2026-12-26 - keeps working.
            currency, amount = cost[0], cost[1]
            from_level = cost[2] if len(cost) > 2 else None
            if currency not in purse:
                purse[currency] = have(balances, currency)
            pocket = purse[currency]
            if pocket is not None and amount and amount > 0:
                ladder = level_costs(amount, to_go, growth(row), from_level, wanted[row])
                room, _spent = affordable_levels(ladder, pocket)
                if room <= 0:
                    why[row] = "the fragments are spoken for by a row higher up the plan"
                    continue
        allowance[row] = take = min(room, left)
        left -= take
        if ladder is not None:
            purse[currency] = max(0.0, purse[currency] - sum(ladder[:take]))
    return allowance, why


def apply_buys(screen, tap, swipe, sleep, wanted, log, cancelled=None, dry_run=False,
               max_buys=25, order=None, records=None, out_dir=None, costs=None,
               balances=None):
    """Buy the planned rows: one pass to see what is there and affordable,
    the run budget handed out in plan order, then one pass that buys. `wanted`
    is {engine row: level}, `order` the plan's own order. `records` is filled
    as the work happens, so a run cut short still reports what it did.
    Returns [{row, from, to, bought, stopped}]."""
    specs = arch_plan.row_specs()
    order = list(order or sorted(wanted))
    records = records if records is not None else {}

    def record(row, level=None):
        rec = records.get(row)
        if rec is None:
            rec = records[row] = {"row": row, "from": level, "to": wanted[row],
                                  "bought": 0, "stopped": None}
        elif rec["from"] is None:
            rec["from"] = level
        return rec

    found = scan_rows(screen, swipe, sleep, wanted, cancelled)
    for row, (level, _cap, _lit) in found.items():
        record(row, level)
    allowance, why = allocate(wanted, order, found, max_buys, costs, balances)
    for row, reason in why.items():
        record(row)["stopped"] = reason
    if dry_run:
        for row, levels in allowance.items():
            record(row)["stopped"] = "dry run"
            log(f"[ARCHPLAN] dry run: would buy {levels} level(s) of row {row} "
                f"from {found[row][0]}")
    scrolls = 0
    if allowance and not dry_run:
        arch._scroll_to_top(screen, swipe, sleep, cancelled)
        bought_total = [0]

        def visit(img, rows):
            for r in rows:
                # read_rows gives a locked row as {"top", "locked_stage",
                # "text"} with no "row" key, and an unidentified one with
                # row None, so this must ask rather than index. The walk
                # only reaches them when a planned row below got no
                # allowance: before 2026-12-25 23:08 it always stopped at
                # the last affordable row and the locked rows stayed unseen.
                row = r.get("row")
                if row is None or row not in allowance or r.get("level") is None:
                    continue
                rec = record(row, r["level"])
                if rec["bought"] >= allowance[row]:
                    continue
                if not buy_lit(img, r["top"]):
                    rec["stopped"] = "cost not affordable"      # the balance ran out while buying
                    allowance.pop(row)
                    continue
                frames, ok, tries = [(f"row{row}_before", img)], None, 0
                for attempt, hold in enumerate((BUY_HOLD_MS, BUY_RETRY_HOLD_MS)):
                    own = []
                    tries = attempt + 1
                    _tap(tap, BUY_X, r["top"] + BUY_DY, hold, name=f"arch_buy_row{row}")
                    ok = _wait_for_level(screen, sleep, row, r["level"] + 1,
                                         specs.get(row, {}).get("cap"), cancelled, own,
                                         f"row{row}_try{tries}")
                    frames += own
                    if ok is not False:
                        break
                    log(f"[ARCHPLAN] row {row}: a {hold} ms press at level "
                        f"{r['level']} changed nothing")
                if ok is None:
                    save_frames(frames, f"row {row}: the screen was not the Upgrades list after the "
                                        f"buy press at level {r['level']}", out_dir=out_dir, log=log)
                    raise ApplyError(f"left the Archaeology Upgrades list after buying row {row}")
                if not ok:
                    rec["stopped"] = f"a tap at level {r['level']} changed nothing"
                    allowance.pop(row)
                    save_frames(frames, f"row {row}: two presses at level {r['level']} did nothing",
                                out_dir=out_dir, log=log)
                    log(f"[ARCHPLAN] row {row}: buy did not take at level {r['level']}, left alone")
                    continue
                if tries > 1:
                    # The longer press is what bought it: keep the evidence,
                    # it is the answer to the first live run (review of #166).
                    save_frames(frames, f"row {row}: the {BUY_RETRY_HOLD_MS} ms press bought level "
                                        f"{r['level'] + 1} after the {BUY_HOLD_MS} ms one did not",
                                out_dir=out_dir, log=log)
                    log(f"[ARCHPLAN] row {row}: the longer press bought level {r['level'] + 1}")
                rec["bought"] += 1
                bought_total[0] += 1
                if rec["bought"] >= allowance[row]:
                    allowance.pop(row)
                return True         # the list may have shifted: look at a fresh frame
            return False if allowance else "stop"

        scrolls = _walk(screen, swipe, sleep, cancelled, visit)
    for row in wanted:
        if row not in records:
            records[row] = {"row": row, "from": None, "to": wanted[row], "bought": 0,
                            "stopped": "row not found in the list"}
    out = sorted(records.values(), key=lambda r: r["row"])
    moved = ", ".join(f"row {r['row']} +{r['bought']}" for r in out if r["bought"])
    log(f"[ARCHPLAN] bought {sum(r['bought'] for r in out)} level(s) over {scrolls} scroll(s): "
        f"{moved or 'none'}")
    return out


# --- the whole run ------------------------------------------------------------

def apply_plan(screen, tap, swipe, sleep, log, plan=None, cancelled=None, now=None, out_dir=None):
    """Enact the plan: main menu -> Archaeology -> Upgrades, set the split,
    buy the planned rows, back to the mine. Returns
    {"ok", "path", "result", "error", "ended_on"}; nothing is tapped when the
    plan is switched off."""
    when = now if now is not None else time.time()
    plan = arch_plan.with_defaults(plan if plan is not None else arch_plan.current())
    result = {"version": 1, "at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(when)), "ts": when,
              "enabled": bool(plan["enabled"]), "dry_run": bool(plan["dry_run"]),
              "revision": arch_plan.revision(plan), "split": None, "buys": [],
              "balances": {}, "failed": [], "ended_on": None, "next_due_ts": None,
              "next_due_reason": ""}
    out = {"ok": False, "path": None, "result": result, "error": None, "ended_on": None}

    def finish():
        """Every attempt leaves a record, so apply_latest.json is never an
        older run (review of PR #157)."""
        result["next_due_ts"], result["next_due_reason"] = (
            next_due(plan, result, baseline(out_dir), when)
            if result["next_due_reason"] == "" else (when + plan["max_interval_s"],
                                                     result["next_due_reason"]))
        out["path"] = str(save(result, now=when, out_dir=out_dir))
        return out

    if not plan["enabled"]:
        out["ok"] = True
        result["next_due_reason"] = "the plan is switched off"
        log("[ARCHPLAN] the plan is switched off: nothing to do")
        return finish()
    if not plan["buys"] and plan["split"] is None:
        out["ok"] = True
        result["next_due_reason"] = "the plan is empty"
        log("[ARCHPLAN] the plan asks for nothing")
        return finish()

    page = ui_nav.where(screen())
    if page != "mine":
        page = ui_nav.back_to_mine(screen, tap, sleep, log)
        if page != "mine":
            out["error"] = f"not on the mine ({page})"
            result["failed"].append(out["error"])
            result["ended_on"] = out["ended_on"] = page
            return finish()
    split_record, buy_records = {}, {}
    try:
        img = arch._open_from_menu(screen, tap, sleep, arch.ARCH_TILE_TPL, arch._on_arch,
                                   "Archaeology", cancelled)
        img, ok = arch._poll(screen, sleep, lambda i: arch._on_arch(i) and arch._upgrades_visible(i),
                             1.5, cancelled=cancelled)
        if not ok:
            m = arch._find(img, arch.UPGRADES_TAB_TPL, arch.UPGRADES_TAB_ROI)
            if not (arch._on_arch(img) and m["found"]):
                raise ApplyError("Archaeology Upgrades tab not found")
            tap(m["cx"], m["cy"])
            img, ok = arch._poll(screen, sleep, lambda i: arch._on_arch(i) and arch._upgrades_visible(i),
                                 2.0, cancelled=cancelled)
        if not ok:
            # The list keeps its scroll position between visits, and an
            # over-scrolled list shows no rows at all - the tab is drawn, the
            # body is empty, and `_upgrades_visible` is correctly false. The
            # page is then perfectly healthy and the only thing wrong is
            # where it is parked, so scroll to the top and look again before
            # giving up. Until this, `_scroll_to_top` ran only AFTER the
            # check, so the one state the bot could not recover from was the
            # one it had caused itself: a `scroll_capture` agent job ends at
            # the bottom of the list, and five consecutive arch_apply runs failed
            # on 2026-12-26 from 18:47 with "Upgrades list did not show"
            # while a capture of the same screen showed the page open and
            # fine. Scrolling is cheap and idempotent; the failure it
            # replaces cost 40 minutes earlier the same day.
            arch._scroll_to_top(screen, swipe, sleep, cancelled)
            img, ok = arch._poll(screen, sleep,
                                 lambda i: arch._on_arch(i) and arch._upgrades_visible(i),
                                 2.0, cancelled=cancelled)
            if not ok:
                raise ApplyError("Archaeology Upgrades list did not show, even at the top")
        img = arch._scroll_to_top(screen, swipe, sleep, cancelled)
        balances, bal_failed = arch.read_header(img)
        result["balances"], result["failed"] = balances, list(bal_failed)
        if plan["split"] is not None:
            result["split"] = split_record
            apply_split(screen, tap, sleep, plan["split"], log, cancelled=cancelled,
                        dry_run=plan["dry_run"], record=split_record,
                        remainder=plan["remainder"])
        if plan["buys"]:
            wanted = {b["row"]: b["level"] for b in plan["buys"]}
            costs = {b["row"]: (b["cost"]["currency"], b["cost"]["amount"],
                                b["cost"].get("from_level"))
                     for b in plan["buys"] if b.get("cost")}
            apply_buys(screen, tap, swipe, sleep, wanted, log, cancelled=cancelled,
                       dry_run=plan["dry_run"], max_buys=plan["max_buys_per_run"],
                       order=[b["row"] for b in plan["buys"]], records=buy_records,
                       costs=costs, balances=balances,
                       out_dir=out_dir)
            img = screen()
            if arch._on_arch(img) and not arch.popup_open(img):
                after, after_failed = arch.read_header(img)
                if after:
                    result["balances"] = after      # what is left after the buying
                result["failed"] += list(after_failed)
        out["ok"] = True
    except Exception as exc:
        out["error"] = str(exc) if isinstance(exc, ApplyError) else f"{type(exc).__name__}: {exc}"
        result["failed"].append(f"aborted: {out['error']}")
    finally:
        # Whatever happened, the result keeps the work that was done.
        result["buys"] = sorted(buy_records.values(), key=lambda r: r["row"])
        result["failed"] += list(split_record.get("failed") or [])
        try:
            page = ui_nav.where(screen())
            if page != "mine":
                page = ui_nav.back_to_mine(screen, tap, sleep, log)
        except Exception as exc:
            page = f"unknown ({type(exc).__name__}: {exc})"
        out["ended_on"] = result["ended_on"] = page
        if page != "mine":
            log(f"[ARCHPLAN] did not get back to the mine (ended on {page})")
    return finish()


# --- when to look again -------------------------------------------------------

def _pending(plan, result):
    """The planned buys that are not finished, newest levels first known."""
    bought = {r["row"]: r for r in result.get("buys", [])}
    out = []
    for buy in plan.get("buys", []):
        rec = bought.get(buy["row"])
        if rec is None:
            out.append((buy, None))
            continue
        level = rec["from"] + rec["bought"] if rec["from"] is not None else None
        if level is None or level < buy["level"]:
            out.append((buy, level))
    return out


def next_due(plan, result, prev, now):
    """(timestamp, why) of the next worthwhile check: when the cheapest
    unfinished buy can be afforded, from the income measured between this run
    and the one before. Always between min_interval_s and max_interval_s."""
    plan = arch_plan.with_defaults(plan)
    low, high = plan["min_interval_s"], plan["max_interval_s"]
    pending = _pending(plan, result)
    if not pending and plan["split"] is None:
        return now + high, "nothing left in the plan"
    if not pending:
        return now + high, "every planned buy is done"
    balances, rates = result.get("balances") or {}, _rates(prev, result)
    # Why no estimate, said precisely: "no income measured yet" was printed on
    # 2026-12-26 02:35 for a plan that plainly had costs, which sent the reader
    # looking at the plan instead of at the failed run before it.
    best, why, priced, weighed = None, "", 0, 0
    for buy, _level in pending:
        cost = buy.get("cost")
        if not cost:
            continue
        pocket = have(balances, cost["currency"])
        if pocket is None:              # gems are not in the Archaeology header
            continue
        priced += 1
        short = float(cost["amount"]) - pocket
        if short <= 0:
            best, why = 0.0, f"row {buy['row']} is affordable now"
            break
        rate = rates.get(BALANCE_KEYS.get(cost["currency"], cost["currency"]))
        if not rate or rate <= 0:
            continue
        weighed += 1
        wait = short / rate
        if best is None or wait < best:
            best, why = wait, (f"row {buy['row']} needs {short:.4g} more {cost['currency']} "
                               f"at {rate * 3600:.3g}/h")
    if best is None:
        return now + min(max(low, 3600), high), why or _no_estimate(priced, weighed)
    return now + min(max(low, best), high), why


def _no_estimate(priced, weighed):
    """Why there is no arrival estimate, as one of two distinct reasons
    rather than the old "or" that covered both and told the reader nothing."""
    if priced == 0:
        return "no planned row has a cost this run could price"
    if weighed == 0:
        return ("no income measured yet: no earlier run read the balances, "
                "or none of them rose")
    return "no planned row is close enough to time"


def _rates(prev, result):
    """{currency: per second} from the balances of the previous run and this
    one. Only rises count: a buy spends the balance."""
    if not prev or prev.get("ts") is None or not prev.get("balances"):
        return {}
    dt = float(result.get("ts", 0)) - float(prev["ts"])
    if dt < 300:                    # too short to measure anything useful
        return {}
    out = {}
    for key, value in (result.get("balances") or {}).items():
        before = prev["balances"].get(key)
        try:
            gain = float(value) - float(before)
        except (TypeError, ValueError):
            continue
        if gain > 0:
            out[key] = gain / dt
    return out


def since_prestige(now=None):
    """Seconds since the game last prestiged, or None when that cannot be
    answered. None means "no reason to wait", never "wait": an unreadable or
    nonsensical run state must not hold the plan back for ever.

    Three things count as unanswerable, and the last one was a real bug
    (review of PR #175). `prestiged_at` documents 0.0 as "none was seen", and
    run_tracker may raise. A timestamp in the *future* is the third: the
    elapsed time used to be clamped with max(0.0, ...), which turned a
    negative into "a prestige 0 seconds ago" and deferred — failing closed on
    nonsense, the opposite of this contract. Clock skew or a restored run
    state would have blocked the tick with nothing to explain why."""
    try:
        from features import run_tracker
        at = float(run_tracker.prestiged_at() or 0.0)
    except Exception:
        return None
    if at <= 0:
        return None
    gap = (now if now is not None else time.time()) - at
    return gap if gap >= 0 else None


def due(now=None, out_dir=None):
    """(True/False, why) for the accrual tick: has the plan work to do and is
    the time the last run worked out reached? A changed plan is always due."""
    now = time.time() if now is None else now
    plan = arch_plan.current()
    if not plan["enabled"]:
        return False, "the plan is switched off"
    if not plan["buys"] and plan["split"] is None:
        return False, "the plan is empty"
    # Before the accrual checks, because "no run yet" and "the plan changed"
    # return True unconditionally: the 00:49:26 tick was due on "the plan
    # changed" and walked straight into a game that had prestiged 14 s earlier.
    # A manual Run is not affected, since the step only consults due() on the
    # timer path.
    since = since_prestige(now)
    if since is not None and since < PRESTIGE_QUIET_S:
        return False, (f"a prestige {since:.0f}s ago: the menus are not reachable "
                       f"for {PRESTIGE_QUIET_S}s after one")
    last = previous(out_dir)
    if not last:
        return True, "no run yet"
    if last.get("revision") != arch_plan.revision(plan):
        return True, "the plan changed"
    when = last.get("next_due_ts")
    if not when:
        return True, "no time worked out by the last run"
    if now < float(when):
        left = (float(when) - now) / 60.0
        return False, f"{left:.0f} min to go ({last.get('next_due_reason', '')})".strip()
    return True, last.get("next_due_reason") or "due"


# --- the result file ----------------------------------------------------------

def _dir(out_dir=None):
    return Path(out_dir) if out_dir else OUT_DIR


def latest_path(out_dir=None):
    path = _dir(out_dir) / "apply_latest.json"
    return path if path.is_file() else None


BASELINE_SCAN = 12                 # how far back to look for a measured run


def baseline(out_dir=None):
    """The newest record that actually read the fragment balances, which is
    what an income rate has to be measured against.

    The last run is not always that record. A run that failed before the
    header could be read saves `balances: {}`, and `_rates` then has nothing
    to compare against and returns no rates at all: the 00:49 failure on
    2026-12-26 left the 02:35 run with no measurable income, so it fell back
    to a flat hour instead of timing its next look. Walking back past the
    failures costs one or two small reads and keeps the estimate alive."""
    from config.json_store import read_json
    out = _dir(out_dir)
    try:
        paths = sorted(out.glob("apply_2*.json"))[-BASELINE_SCAN:]
    except OSError:
        return previous(out_dir)
    for path in reversed(paths):
        try:
            data = read_json(path)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("balances") and data.get("ts") is not None:
            return data
    return previous(out_dir)


def previous(out_dir=None):
    """The record of the last run, or None."""
    from config.json_store import read_json
    path = latest_path(out_dir)
    if path is None:
        return None
    try:
        data = read_json(path)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def save_frames(frames, note, now=None, out_dir=None, log=None) -> Path:
    """Keep the frames of a buy that did not take, under
    temp/archaeology/apply_frames/<time>/ with a note saying what was tried.
    A diagnostic must never cost the run, so every failure here is swallowed."""
    try:
        import cv2
        root = _dir(out_dir) / "apply_frames"
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now if now is not None else time.time()))
        folder = root / stamp
        folder.mkdir(parents=True, exist_ok=True)
        for name, img in frames:
            if img is not None and getattr(img, "ndim", 0) == 3:
                cv2.imwrite(str(folder / f"{name}.png"), img)
        atomic_write_json(folder / "note.json", {"note": note, "at": stamp,
                                                 "frames": [n for n, _i in frames]})
        for old in sorted(p for p in root.iterdir() if p.is_dir())[:-FRAMES_KEEP]:
            shutil.rmtree(old, ignore_errors=True)
        if log:
            log(f"[ARCHPLAN] frames of that attempt saved: {folder}")
        return folder
    except Exception as exc:        # noqa: BLE001 - a diagnostic never fails a run
        if log:
            log(f"[ARCHPLAN] could not save the frames: {type(exc).__name__}: {exc}")
        return None


def save(result, now=None, out_dir=None) -> Path:
    out = _dir(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now if now is not None else time.time()))
    path = out / f"apply_{stamp}.json"
    atomic_write_json(path, result)
    atomic_write_json(out / "apply_latest.json", result)
    old = sorted(p for p in out.glob("apply_2*.json"))
    for gone in old[:-RESULTS_KEEP]:
        try:
            gone.unlink()
        except OSError:
            pass
    return path
