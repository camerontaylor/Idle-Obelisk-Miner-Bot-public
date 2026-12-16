# features/policy/buy.py - the buying table (design 7.7)
"""What Craft + Buy buys, phase 5. One pure function for the Upgrades branch:

    upgrades_action(beliefs, strategy) -> Action(action, why)

Rows, in today's order (the five conditions of `craft_and_buy`):

   1 none      - `strategy.buy.upgrades` is off (owner 2026-12-08).
   2 none      - a target collects its resources: armed (also after it gave
                 its floor to a star buff or an excess Veinmorpher) and not
                 waiting for a veins/gems cost (owner 2026-12-12, live
                 c6b654e/878cf90). A target waiting for gems/veins does not
                 stop buying.
   3 pickaxe   - a target farms a World 2+ floor (`state.target_floor` > 42):
                 the run's bars are saved for it, so only the pickaxe Buy row
                 is tapped, while its button is lit (`tap_while_lit`, at most
                 20 taps; owner 2026-12-12, live d266701).
   4 exp_gain  - Exp Gain is below its target, or the Buy All passes are used
                 up (the World 2 pass limit, its last pass waiting for the
                 climb floor): pickaxe + Exp Gain.
   5 buy_all   - otherwise.

`buy_all_spent` is the pass-limit rule. It reads `strategy.buy.buy_all_passes`
and `strategy.buy.buy_all_unlimited` (the floor mode's "every pass" answer:
pets and Happy-Bot), never the floor mode itself; phase 5 moved it out of
`features/econ.py`, whose `buy_all_spent` now delegates here.

The workflow's four condition kinds (`buy_action_none`, ..._pickaxe,
..._exp_gain, ..._buy_all) ask `decide()` from the same `craft_and_buy` pass
(2-4 evaluations: the `none` gate and then the branch it selects). Each
evaluation is read-only and sees the same inputs, so the answer is stable; a
journal record is kept once per change (or per JOURNAL_MIN_GAP_S, stage
`buy`, `legacy_buy` beside `table`) and the log line `[BUY] table=... legacy=...`
once per changed disagreement. `decide()` also evaluates today's
five-condition expression as a reverse shadow (`legacy_upgrades_action`,
deleted after the coordinator signs the parity off). A table error falls back
to the legacy answer, so a bug can only keep today's behaviour. Nothing here
taps.
"""
from dataclasses import asdict, dataclass
import time

import config.app_state as state

NONE = "none"
PICKAXE = "pickaxe"
EXP_GAIN = "exp_gain"
BUY_ALL = "buy_all"
ACTIONS = (NONE, PICKAXE, EXP_GAIN, BUY_ALL)

WORLD2_TARGET_FLOOR = 42   # target_farming_w2: (state.target_floor or 0) > 42
JOURNAL_STAGE = "buy"
JOURNAL_MIN_GAP_S = 30.0   # one record per pass; the conditions within a pass share it


@dataclass(frozen=True)
class Action:
    """The Upgrades branch answer. `why` is meant for the log and the journal."""
    action: str
    why: str = ""

    def to_json(self):
        return {"action": self.action, "why": self.why}


@dataclass(frozen=True)
class Beliefs:
    """The buying inputs for one check. Read-only; a test builds one directly."""
    target_armed: str = ""             # targets.armed_name()
    target_waiting_nonbar: bool = False   # targets.waiting_nonbar(name)
    target_floor: object = 0           # state.target_floor
    exp_gain_pending: bool = False     # econ.exp_gain_pending()
    world2: bool = False               # econ.in_world2()
    buy_all_passes: int = 0            # econ.buy_all_passes() this run
    deepest_floor: int = 0             # econ.deepest_floor()
    hold_floor: int = 0                # floors.climb_floor()
    exp_gain_level: object = None
    exp_gain_target: int = 0
    exp_gain_ready: bool = False
    target_pickaxe_only: bool = False   # armed page `upgrades` target (every floor)

    @property
    def collecting(self):
        """A target is collecting its resources (armed, not waiting for
        veins/gems). A yielded target stays armed, so it still collects."""
        return bool(self.target_armed) and not self.target_waiting_nonbar


def _int(value, default=0):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return default


def gather():
    """Build the Beliefs for one check from the live modules. The same reads
    the five conditions made: targets, econ and the climb floor."""
    from features import econ, floors, targets
    name = targets.armed_name()
    try:
        waiting = bool(name) and bool(targets.waiting_nonbar(name))
    except Exception:
        waiting = False
    return Beliefs(
        target_armed=name or "",
        target_waiting_nonbar=waiting,
        target_floor=getattr(state, "target_floor", None) or 0,
        exp_gain_pending=bool(econ.exp_gain_pending()),
        world2=bool(econ.in_world2()),
        buy_all_passes=_int(econ.buy_all_passes()),
        deepest_floor=_int(econ.deepest_floor()),
        hold_floor=_int(floors.climb_floor()),
        exp_gain_level=econ.exp_gain_level(),
        exp_gain_target=_int(econ.target()),
        exp_gain_ready=bool(econ.exp_gain_ready()),
        target_pickaxe_only=bool(name) and bool(targets.armed_pickaxe_only()),
    )


def _buy_field(buy, name, default=None):
    if isinstance(buy, dict):
        return buy.get(name, default)
    return getattr(buy, name, default)


def buy_all_spent(beliefs, buy):
    """(spent, why): every Buy All pass this run is used, or all but the last
    and the climb (hold) floor is not reached yet. Exactly
    `econ.buy_all_spent`'s rule, with the floor mode as `buy.buy_all_unlimited`."""
    limit = max(0, _int(_buy_field(buy, "buy_all_passes"), 0))
    unlimited = _buy_field(buy, "buy_all_unlimited", False) is True
    if limit <= 0:
        return False, f"no pass limit ({limit})"
    if not beliefs.world2:
        return False, "World 1: every pass buys"
    if unlimited:
        return False, "the strategy's every-pass limit (pets/Happy-Bot)"
    done = _int(beliefs.buy_all_passes)
    if done >= limit:
        return True, f"all {limit} World 2 Buy All passes used"
    if done >= limit - 1 and _int(beliefs.deepest_floor) < _int(beliefs.hold_floor):
        return (True, f"last pass waits for the hold floor {_int(beliefs.hold_floor)} "
                      f"(deepest {_int(beliefs.deepest_floor)})")
    return False, f"{done}/{limit} World 2 Buy All passes used"


def upgrades_action(beliefs, strategy):
    """The Upgrades branch: none, pickaxe only, Exp Gain first, or Buy All."""
    buy = getattr(strategy, "buy", None)
    if buy is None:
        return Action(NONE, "no buying record in the strategy")
    if _buy_field(buy, "upgrades", True) is not True:
        return Action(NONE, "strategy buy.upgrades is off")
    if beliefs.target_pickaxe_only:
        return Action(PICKAXE, f"target {beliefs.target_armed} is a page upgrades target: "
                               f"pickaxe only on every floor (saves its bars)")
    if beliefs.collecting:
        return Action(NONE, f"target {beliefs.target_armed} collects its resources: buying skipped")
    floor = _int(beliefs.target_floor)
    if floor > WORLD2_TARGET_FLOOR:
        return Action(PICKAXE, f"farming floor {floor} for a World 2 target: pickaxe only, while its Buy is lit")
    spent, spent_why = buy_all_spent(beliefs, buy)
    if beliefs.exp_gain_pending or spent:
        if beliefs.exp_gain_pending:
            why = (f"Exp Gain {beliefs.exp_gain_level if beliefs.exp_gain_level is not None else 'unread'}"
                   f"/{beliefs.exp_gain_target}: pickaxe + Exp Gain")
        else:
            why = f"{spent_why}: pickaxe + Exp Gain"
        if beliefs.exp_gain_pending and spent:
            why += f" ({spent_why})"
        return Action(EXP_GAIN, why)
    return Action(BUY_ALL, "Buy All")


# ------------------------------------------------------------------ reverse shadow

def legacy_buy_all_spent(record):
    """The old `econ.buy_all_spent` body, kept for the reverse shadow (deleted
    with the rest of `legacy_upgrades_action` after the coordinator's sign-off).
    It reads the live modules, so it is independent of the table's beliefs."""
    from features import econ, floors
    limit = max(0, _int(_buy_field(record.buy, "buy_all_passes"), 0))
    if limit <= 0 or not econ.in_world2() or _buy_field(record.buy, "buy_all_unlimited", False) is True:
        return False
    done = econ.buy_all_passes()
    if done >= limit:
        return True
    return done >= limit - 1 and econ.deepest_floor() < floors.climb_floor()


def legacy_upgrades_action(record):
    """Today's five-condition expression as a reverse shadow."""
    from features import econ, targets
    if _buy_field(record.buy, "upgrades", True) is not True:
        return Action(NONE, "legacy: buy.upgrades is off")
    name = targets.armed_name()
    if name and targets.target_page(name) == "upgrades":
        return Action(PICKAXE, f"legacy: upgrade target {name} armed: pickaxe only on every floor")
    if name and not targets.waiting_nonbar(name):
        return Action(NONE, f"legacy: target {name} collects its resources")
    if (getattr(state, "target_floor", None) or 0) > WORLD2_TARGET_FLOOR:
        return Action(PICKAXE, f"legacy: farming floor {state.target_floor} in World 2")
    if econ.exp_gain_pending() or legacy_buy_all_spent(record):
        return Action(EXP_GAIN, "legacy: Exp Gain pending or the Buy All passes are spent")
    return Action(BUY_ALL, "legacy: Buy All")


# ------------------------------------------------------------------ live entry point

_last = {"key": None, "action": None, "legacy": None, "journaled": 0.0, "diffs": ()}


def reset_for_tests():
    """Forget the change memory (tests)."""
    _last.update(key=None, action=None, legacy=None, journaled=0.0, diffs=())


def _signature(beliefs, buy):
    return (beliefs.target_armed, bool(beliefs.target_waiting_nonbar), _int(beliefs.target_floor),
            bool(beliefs.exp_gain_pending), bool(beliefs.world2), _int(beliefs.buy_all_passes),
            _int(beliefs.deepest_floor), _int(beliefs.hold_floor),
            bool(beliefs.target_pickaxe_only),
            _buy_field(buy, "upgrades", True) is True,
            _int(_buy_field(buy, "buy_all_passes"), 0),
            _buy_field(buy, "buy_all_unlimited", False) is True)


def _journal(action, legacy, beliefs, record, key, now):
    """One record per change (or per JOURNAL_MIN_GAP_S), stage `buy`, and the
    disagreement line once per changed answer (also inside the record gap)."""
    diffs = [] if action.action == legacy.action else [
        f"buy table={action.action} legacy={legacy.action}"]
    changed = tuple(diffs) != _last["diffs"]
    if key == _last["key"] and now - _last["journaled"] < JOURNAL_MIN_GAP_S:
        if changed:
            _last["diffs"] = tuple(diffs)
            _log_diff(diffs, action, legacy)
        return
    record_json = {
        "ts": round(now, 1),
        "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
        "stage": JOURNAL_STAGE,
        "mode": "cutover",
        "actuated": action.action,
        "table": action.action,
        "table_because": action.why,
        "legacy_buy": legacy.action,
        "legacy_because": legacy.why,
        "differs": diffs,
        "beliefs": asdict(beliefs),
        "strategy": (record.as_dict() if hasattr(record, "as_dict") else record),
    }
    try:
        from features import arbiter
        arbiter.write_journal(record_json)
    except Exception:
        pass
    _last.update(key=key, journaled=now)
    _last["diffs"] = tuple(diffs)
    if changed:
        _log_diff(diffs, action, legacy)


def _log_diff(diffs, action, legacy):
    """`[BUY] table=... legacy=...` on a changed disagreement, `[BUY] ... agree
    again` when it ends; never raises."""
    try:
        from core.file_logger import bot_log
        if diffs:
            bot_log(f"[BUY] table={action.action} legacy={legacy.action} ({action.why})", "TXT")
        else:
            bot_log(f"[BUY] table and legacy agree again ({action.action})", "TXT")
    except Exception:
        pass


def decide(record=None, beliefs=None, now=None):
    """The live answer: the table, the legacy expression beside it, a journal
    record and the disagreement log. Never raises; a table error falls back to
    the legacy answer, which is today's behaviour. Journals only during a
    real craft_and_buy run (tests and dashboard previews stay quiet)."""
    from features.policy import strategy
    now = time.time() if now is None else now
    record = record or strategy.current()
    beliefs = beliefs or gather()
    try:
        action = upgrades_action(beliefs, record)
    except Exception as exc:
        try:
            action = legacy_upgrades_action(record)
        except Exception:
            return Action(NONE, f"buy table error: {type(exc).__name__}: {exc}")
        action = Action(action.action, f"buy table error: {type(exc).__name__}: {exc}")
    try:
        legacy = legacy_upgrades_action(record)
    except Exception as exc:
        legacy = Action(action.action, f"legacy error: {type(exc).__name__}: {exc}")
    if getattr(state, "workflows_running", None) == "craft_and_buy":
        try:
            _journal(action, legacy, beliefs, record, _signature(beliefs, record.buy), now)
        except Exception:
            pass
    else:
        _last.update(key=None, action=action.action, legacy=legacy.action)
    return action
