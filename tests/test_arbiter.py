"""The arbiter (features/arbiter.py, features/beliefs.py): decide() on built
beliefs (the tables, the activity claim and the combo row that claim selects)
and the journal passes (compare, shadow_check, shadow_star, latest)."""
from features import floor_view
import itertools
import json
import os
import tempfile
import unittest
from unittest import mock

import config.app_state as state
from config import strategies
from tests.frame_helpers import isolate_temp
from features import arbiter, beliefs
from features.beliefs import Belief
from features.policy import combos

NOW = 1_000_000.0
CFG = {"stocks_start": 100, "destruct_min": 50, "mine_holds": False, "mine_holds_min_floor": 90,
       "star_max_floor": 48, "star_chase_maxed": False, "star_priority": (), "veins_last_floor": 78,
       "vein_swap": "plenty", "delve_hold_s": 45.0, "deep_hold_floor": 0, "climb_floor": 102}
HOLD_HAND = {"bomb": "transmuter", "style": "hold"}
_PRESET = object()


def preset_rows(name="deep"):
    """The preset's own combo rows, whole (with the card's clicks default)."""
    return {row: combos.with_defaults(combos.validate_row(value), strategies.COMBO_DEFAULTS)
            for row, value in strategies.COMBO_ROWS[name].items()}


def rows_with(**other):
    """The deep preset's rows with these parts replaced in the `other` row."""
    rows = preset_rows()
    rows["other"] = combos.validate_row({**rows["other"], **other})
    return rows


# The `other` row's bomb changes with the floor, so a guessed floor cannot name it.
FLOOR_ROWS = dict(auto="exp", steps=[{"from": 50, "auto": "mega"}])


def make(floor=30, exact=True, guess=None, applied=None, exp=None, plenty=None, transmuter=None, mega=None,
         infinity=None, veinmorph=None, star=False, parked=None, target_floor=None, target_hold="",
         hold_until=0.0, drone_mode=None, wf=None, cfg=None, world1_done=False, delve_live=False,
         paused=False, stale_counts=False, slot=None, memory=None, rows=_PRESET):
    """Beliefs as features.beliefs.snapshot() returns them. `rows`: the combo
    rows (the deep preset's by default); None leaves the belief out."""
    wf = dict(wf or {})
    b = {
        "floor": Belief(floor, "detect_floor:banner" if exact else "detect_floor:look stale", NOW - 5,
                        exact and floor is not None),
        "floor_guess": Belief(floor if exact else guess, "guess", NOW - 60, exact and floor is not None),
        "applied": (Belief(slot, "auto-fire slot (screen)", NOW - 1, True) if slot is not None
                    else Belief(applied, "floors.S._applied (memory)", NOW - 60)),
        "applied_memory": Belief(memory if slot is not None else applied, "floors.S._applied", None, False),
        "star_floor_active": Belief(star, "state", NOW), "parked_floor": Belief(parked, "move", NOW),
        "target_floor": Belief(target_floor, "state", NOW), "target_hold": Belief(target_hold, "state", NOW),
        "floor_hold_until": Belief(hold_until, "state", hold_until or None),
        "drone_mode": Belief(drone_mode, "drone_pause", NOW),
        "world1_done": Belief(world1_done, "floors", NOW),
        "delve_live": Belief(delve_live, "floors", NOW),
        "automation_paused": Belief(paused, "state", NOW),
        "cfg": Belief({**CFG, **(cfg or {})}, "test", None),
    }
    for name, value in (("exp", exp), ("plenty", plenty), ("transmuter", transmuter), ("mega", mega),
                        ("infinity", infinity), ("veinmorph", veinmorph)):
        b[f"bombs.{name}"] = Belief(value, "bomb panel", NOW - (900 if stale_counts else 5), not stale_counts)
    for name in beliefs.WATCHED_WORKFLOWS:
        b[f"wf.{name}"] = Belief(wf.get(name, name == "auto_prestige"), "state.workflows", NOW)
    # The strategy record built from the same toggles (prestige rule and
    # activities), as features.beliefs.snapshot() carries it in production.
    from features.policy import strategy as ps
    acts = set()
    if wf.get("contracts_delve", False):
        acts.add("delve")
    if wf.get("target_upgrade"):
        acts.add("target_farm")
    rule = "level" if wf.get("auto_prestige", True) else "never"
    b["strategy"] = Belief(ps.Strategy(prestige=ps.Prestige(rule=rule),
                                       activities=frozenset(acts)).as_dict(), "test", None)
    if rows is _PRESET:
        rows = preset_rows()
    if rows is not None:
        b["combo_rows"] = Belief(rows, "test", NOW)
    return b


def run(b):
    return arbiter.decide(b, NOW)


class BombDecisionTest(unittest.TestCase):
    """The auto-fire bomb, the Transmuter hand and the suits are the answer of
    the combo row the activity claim selects. Nothing else decides them."""

    def test_the_bomb_is_the_row_answer_and_the_activity_is_the_claim(self):
        rows = rows_with(auto="exp", pulse="off", drones=["elixir", "void"])
        for kwargs in (dict(floor=30, exp=100), dict(floor=38, exp=100, applied="exp"),
                       dict(floor=64, exp=300, mega=900, infinity=600),
                       dict(floor=30, exp=500, applied="plenty")):
            b = make(rows=rows, wf={"auto_prestige": False}, **kwargs)
            d = run(b)
            self.assertIsNone(d.claim_error, kwargs)
            self.assertEqual(d.activity, "climb", kwargs)
            self.assertEqual(d.activity, d.claim["activity"])
            self.assertEqual(d.combo["row"], "other")
            self.assertEqual(d.combo["row_value"], rows["other"])
            self.assertNotIn("actuated", d.combo)
            self.assertEqual(d.bomb, "exp", (kwargs, d.because))
            self.assertEqual(d.bomb_because, d.combo["why"])
            self.assertIsNone(d.hand)
            self.assertEqual(d.suit, ("elixir", "void"))

    def assert_undecided(self, d, error):
        self.assertIsNone(d.bomb)
        self.assertIsNone(d.hand)
        self.assertIsNone(d.suit)
        self.assertEqual(set(d.combo), {"error"})
        self.assertIn(error, d.combo["error"])
        self.assertTrue(d.bomb_because.startswith("no combo row decision:"), d.bomb_because)
        self.assertEqual(d.suit_because, d.bomb_because)
        self.assertIn(d.bomb_because, d.because)

    def test_a_table_error_leaves_the_bomb_undecided(self):
        with mock.patch.object(arbiter.chain, "decide", side_effect=RuntimeError("boom")), \
                mock.patch.object(arbiter, "_combo_error"):
            d = run(make(floor=30, exp=100, plenty=500, applied="exp"))
        self.assert_undecided(d, "table facts unavailable")
        self.assertIsNone(d.chain)
        self.assertIn("table error: RuntimeError: boom", d.chain_because)
        self.assertIsNone(d.mine_holds)

    def test_without_rows_nothing_is_decided(self):
        """No `combo_rows` belief (the store was not read): the slot keeps
        what fires, no pulse goes out, the suits stay. The Chain, the drone
        tables and the claim still answer."""
        with mock.patch.object(arbiter, "_combo_error") as logged:
            d = run(make(floor=30, plenty=500, transmuter=500, applied="exp", rows=None))
        self.assert_undecided(d, "no combo_rows belief")
        logged.assert_called_once()
        self.assertEqual(d.drone_mode, "off")
        self.assertEqual(d.activity, "climb")

    def test_an_invalid_row_decides_nothing(self):
        for rows, error in (({"star": {"auto": "plenty"}}, "KeyError"),      # the claim's row is missing
                            ("plenty", "combo_rows belief is not an object"),
                            ({**preset_rows(), "other": {"auto": "plenty"}}, "KeyError")):
            with self.subTest(rows=rows), mock.patch.object(arbiter, "_combo_error"):
                d = run(make(floor=30, plenty=500, transmuter=500, applied="exp", rows=rows))
                self.assert_undecided(d, error)

    def test_a_forced_prestige_bomb_bypasses_the_rows(self):
        b = make(floor=30, plenty=500, transmuter=500, applied="plenty")
        b["forced"] = Belief("exp", "workflow step (forced bomb)", NOW)
        d = run(b)
        self.assertEqual(d.bomb, "exp")
        self.assertIsNone(d.hand)
        self.assertIsNone(d.suit)
        self.assertIn("forced bomb, suits left as is", d.suit_because)
        self.assertIsNone(d.combo["row"])
        self.assertIsNone(d.combo["row_value"])
        self.assertNotIn("error", d.combo)

    def test_a_forced_prestige_bomb_decides_without_readable_rows(self):
        """The forced bomb is an input, not a row's answer: it goes on the
        slot even when the rows are missing or not an object."""
        for rows in (None, "plenty"):
            with self.subTest(rows=rows), mock.patch.object(arbiter, "_combo_error") as logged:
                b = make(floor=30, plenty=500, transmuter=500, applied="plenty", rows=rows)
                b["forced"] = Belief("exp", "workflow step (forced bomb)", NOW)
                d = run(b)
                self.assertEqual(d.bomb, "exp")
                self.assertIsNone(d.hand)
                self.assertIsNone(d.suit)
                self.assertIn("forced bomb, suits left as is", d.suit_because)
                self.assertIsNone(d.combo["row"])
                self.assertIsNone(d.combo["row_value"])
                self.assertNotIn("error", d.combo)
                logged.assert_not_called()

    def test_guess_never_escalates(self):
        """Owner rule: a bomb that depends on the floor is not named on a
        guessed floor. The slot keeps what is applied, the suits stay and the
        Chain is left alone."""
        rows = rows_with(**FLOOR_ROWS)
        for guess, applied, exp in itertools.product((None, 5, 19, 38, 45, 64), (None, "off", "plenty", "exp",
                                                                                   "mega", "founders"),
                                                     (None, 0, 150, 400, 1100)):
            d = run(make(floor=None, exact=False, guess=guess, applied=applied, exp=exp, plenty=1100,
                         mega=500, infinity=500, rows=rows))
            self.assertEqual(d.bomb, applied, (guess, applied, exp, d.because))
            self.assertIsNone(d.combo["auto"])
            self.assertIsNone(d.suit)
            self.assertIsNone(d.chain)
            self.assertEqual(d.drone_mode, "off")   # the pause mode is off everywhere but paused


class JournalFindingsTest(unittest.TestCase):
    """Fixes from the first live shadow journal (2026-12-05, 322 checks)."""

    def test_restart_keeps_the_bomb_on_the_slot(self):
        """After a restart the memory is empty and the slot shows Mega: the
        slot read is what is firing. The row names Infinity with its count
        unread, which keeps the applied bomb; without a known applied bomb the
        row's own bomb goes on."""
        rows = rows_with(auto="infinity")
        d = run(make(floor=64, slot="mega", memory=None, mega=1332, infinity=None, rows=rows))
        self.assertEqual(d.bomb, "mega")
        text = " | ".join(d.because)
        self.assertIn("the slot shows mega (memory: empty, e.g. after a restart)", text)
        d = run(make(floor=64, mega=1332, infinity=None, rows=rows))   # nothing known applied
        self.assertEqual(d.bomb, "infinity")

    def test_drone_switch_settles_before_it_counts(self):
        d = run(make(floor=20))
        self.assertEqual(d.drone_mode, "off")
        trace = {"drone": "off", "drone_set_ts": NOW - 1}
        self.assertEqual(arbiter.compare(d, trace, None, observed_drone="golden", now=NOW)[0], [])
        trace["drone_set_ts"] = NOW - 10
        self.assertEqual(len(arbiter.compare(d, trace, None, observed_drone="golden", now=NOW)[0]), 1)
        del trace["drone_set_ts"]
        self.assertEqual(len(arbiter.compare(d, trace, None, observed_drone="golden", now=NOW)[0]), 1)

    def test_a_paused_rainbow_floor_no_longer_holds_the_pause_mode(self):
        """The rainbow hold went with Grainbow (PR 1 of docs/COMBO_ROWS_PLAN.md):
        the drone table's answer (off, also on a guessed floor) stands, even
        with a pause mode already set and a rainbow running."""
        d = run(make(floor=20, drone_mode="grainbow"))
        self.assertEqual(d.drone_mode, "off")
        d = run(make(floor=20, exact=False, guess=20, drone_mode="grainbow"))
        self.assertEqual(d.drone_mode, "off")

    def test_journal_summary_tool(self):
        from tools import arbiter_journal as aj
        self.assertEqual(aj.kind_of("autofire legacy=infinity arbiter=mega"), "autofire")
        self.assertEqual(aj.kind_of("drone state shows golden, both want rainbow"), "drone state")
        self.assertEqual(aj.kind_of("star move legacy='moved to floor 36' arbiter=blocked (contract)"), "star move")
        self.assertEqual(aj.kind_of("floor guard legacy=suspended (x) arbiter=on"), "floor guard")
        recs = [{"time": "t1", "stage": "exp_autofire", "differs": ["autofire legacy=a arbiter=b"],
                 "decision": {"because": ["x"]}},
                {"time": "t2", "stage": "exp_autofire", "differs": []},
                {"time": "t3", "stage": "star_floor", "differs": ["autofire legacy=c arbiter=d"]}]
        out = aj.summarise(recs)
        self.assertEqual((out["checks"], out["differing"]), (3, 2))
        self.assertEqual(out["kinds"]["autofire"]["count"], 2)
        self.assertEqual((out["kinds"]["autofire"]["first"], out["kinds"]["autofire"]["last"]), ("t1", "t3"))
        self.assertEqual(aj.summarise(recs, stage="star_floor")["checks"], 1)


class GuessedFloorCheckTest(unittest.TestCase):
    """A real manage_autofire on a saved frame with an unread floor: the
    guess (45) is not used, a row whose bomb depends on the floor keeps the
    Plenty on the slot, and the journal pass agrees with the check."""

    def setUp(self):
        isolate_temp(self, "arbiter-")

    def test_guessed_floor_45_keeps_plenty(self):
        import cv2
        from features import floors
        from features import floor_slot
        from tests.test_autoplay import DATA
        img = cv2.imread(str(DATA / "floors/autofire_on_plenty.png"))
        floors.reset_after_prestige()
        floors.S._world1_done = True     # no floor panel read
        floors.S._max_floor = 45
        floors.S._applied = "plenty"
        floors.S._last_exp_count = 400
        logs = []
        rows = Belief(rows_with(**FLOOR_ROWS), "test", None)
        try:
            with mock.patch("features.detect_floor.known_floor", return_value=None), \
                    mock.patch.object(beliefs, "combo_rows_belief", return_value=rows), \
                    mock.patch.object(state, "current_floor", 45, create=True), \
                    mock.patch.object(state, "current_floor_stale", True, create=True), \
                    mock.patch.object(state, "floor_applied", None, create=True), \
                    mock.patch.object(state, "target_floor", None, create=True), \
                    mock.patch.object(state, "target_hold", "", create=True), \
                    mock.patch("features.drone_pause.fix_toggles"), \
                    mock.patch("features.drone_pause.set_mode"), \
                    mock.patch.object(floor_slot, "_bomb_count", return_value=None), \
                    mock.patch("features.floor_auto._blocked", return_value=""), \
                    tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(arbiter, "_journal_path", return_value=os.path.join(tmp, "d.jsonl")):
                pre = beliefs.snapshot(remember=False)
                floors.manage_autofire(lambda: img, lambda x, y: None, lambda s: None, lambda m: None)
                self.assertIsNone(floors.S.last_trace["floor"])                 # the guess is unknown
                self.assertEqual(floors.S.last_trace["slot"], "plenty")
                self.assertEqual(floors.S.last_decision[0].bomb, "plenty")
                rec = arbiter.shadow_check(pre, "", logs.append)
            self.assertEqual(rec["mode"], "cutover")           # the check's own decision
            self.assertEqual(rec["decision"]["bomb"], "plenty")
            self.assertIsNone(rec["decision"]["combo"]["auto"])     # the row named nothing
            self.assertTrue(rec["beliefs"]["applied"]["exact"])                 # read from the slot
            self.assertEqual(rec["differs"], [])
        finally:
            floors.reset_after_prestige()
            floors.S.last_trace.clear()
            arbiter._latest = None
            arbiter._last_diffs.clear()


class GrainbowGoneTest(unittest.TestCase):
    """Grainbow hunting and the farm pulse are gone: no hunting fact gates the
    pulse, so a deep decision on an exact floor carries the Transmuter hand,
    and a stored `rainbow` activity claims nothing."""

    def test_a_deep_decision_still_carries_the_transmuter_hand(self):
        b = make(floor=30, plenty=300, transmuter=400, wf={"auto_prestige": False})
        d = run(b)
        self.assertEqual(d.bomb, "plenty")
        self.assertEqual(d.hand, HOLD_HAND)

    def test_a_stored_rainbow_activity_claims_nothing(self):
        b = make(floor=20, wf={"auto_prestige": False})
        record = dict(b["strategy"].value)
        record["activities"] = sorted(set(record.get("activities") or ()) | {"rainbow"})
        b["strategy"] = Belief(record, "test", None)
        d = run(b)
        self.assertNotEqual(d.activity, "rainbow")
        self.assertEqual(d.drone_mode, "off")


class ShadowTest(unittest.TestCase):
    def tearDown(self):
        arbiter._latest = None
        arbiter._last_diffs.clear()

    def test_compare_and_journal(self):
        d = run(make(floor=64, exact=False, guess=64, applied="exp", exp=500,
                     rows=rows_with(**FLOOR_ROWS)))
        self.assertEqual(d.bomb, "exp")
        diffs, notes = arbiter.compare(d, {"autofire": "exp", "chain": None, "drone": "off"}, "exp")
        self.assertEqual((diffs, notes), ([], []))
        diffs, _ = arbiter.compare(d, {"autofire": "mega"}, "exp")
        self.assertEqual(len(diffs), 1)   # the auto-fire slot only: no floor guard since 4b
        exact = run(make(floor=64, exact=True, applied="exp", exp=500))
        diffs, _ = arbiter.compare(exact, {"drone": "off"}, "exp", observed_drone="grainbow")
        self.assertEqual(diffs, ["drone state shows grainbow, both want off"])
        # A guessed floor decides too (pause mode off everywhere but paused),
        # so a mode the game still shows is a difference there as well.
        diffs, _ = arbiter.compare(d, {"drone": "off"}, "exp", observed_drone="grainbow")
        self.assertEqual(diffs, ["drone state shows grainbow, both want off"])
        d = run(make(floor=30, exp=100, plenty=500, applied="plenty"))
        self.assertEqual(arbiter.compare(d, {"autofire": "plenty"}, "plenty")[0], [])
        # The slot is compared literally: the other resource bomb is a difference.
        self.assertEqual(arbiter.compare(d, {"autofire": "transmuter"}, "plenty")[0],
                         ["autofire actuated=transmuter decision=plenty"])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "decisions.jsonl")
            with mock.patch.object(arbiter, "JOURNAL_MAX_BYTES", 300):
                for i in range(6):
                    arbiter.write_journal({"i": i, "pad": "x" * 200}, path)
            self.assertTrue(os.path.exists(path + ".1"))
            self.assertFalse(os.path.exists(path + f".{arbiter.JOURNAL_KEEP + 1}"))
            with open(path, encoding="utf-8") as fh:
                self.assertEqual(json.loads(fh.readlines()[-1])["i"], 5)

    def test_shadow_logs_only_changes(self):
        from features import floors
        # The rows name Mega everywhere. The patch has to cover
        # beliefs.snapshot() below as well as shadow_check, which decides on a
        # snapshot of its own when the check made no decision.
        patch = mock.patch.object(beliefs, "combo_rows_belief",
                                  return_value=Belief(rows_with(auto="mega"), "test", None))
        patch.start()
        self.addCleanup(patch.stop)
        floors.reset_after_prestige()
        logs = []
        saved = {k: getattr(state, k, None) for k in ("current_floor", "current_floor_stale", "current_floor_source",
                                                       "current_floor_ts", "floor_applied", "target_floor",
                                                       "target_hold")}
        try:
            state.current_floor, state.current_floor_stale = 64, False
            state.current_floor_source, state.current_floor_ts = "banner", NOW - 3
            state.floor_applied, state.target_floor, state.target_hold = None, None, ""
            floors.S._applied = "mega"
            floors.S._last_destruct.update(mega=500, infinity=100)
            floors.S._last_exp_count = 0
            floors.S._panel_read_ts = NOW - 1
            pre = beliefs.snapshot(NOW)
            with tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(arbiter, "_journal_path", return_value=os.path.join(tmp, "d.jsonl")), \
                    mock.patch("features.floor_auto._blocked", return_value=""):
                floors.S.last_trace.clear()
                floors.S.last_trace.update(autofire="mega", chain="running", drone="off", slot="mega", slot_ts=NOW - 1)
                rec = arbiter.shadow_check(pre, "unchanged", logs.append, now=NOW)
                self.assertEqual(rec["mode"], "shadow")
                self.assertEqual(rec["decision"]["bomb"], "mega")
                self.assertEqual(rec["differs"], [])
                self.assertEqual(logs, [])
                self.assertEqual(rec["beliefs"]["floor"]["value"], 64)
                floors.S.last_trace["autofire"] = "exp"
                for _ in range(3):
                    rec = arbiter.shadow_check(pre, "switched to exp", logs.append, now=NOW)
                self.assertEqual(rec["repeat"], 3)
                self.assertEqual(len(logs), 1)                     # logged once, counted in the journal
                self.assertIn("[ARBITER] shadow differs (exp_autofire): autofire actuated=exp decision=mega", logs[0])
                floors.S.last_trace["autofire"] = "mega"
                arbiter.shadow_check(pre, "unchanged", logs.append, now=NOW)
                self.assertEqual(len(logs), 2)
                self.assertIn("agrees again", logs[1])
                with open(os.path.join(tmp, "d.jsonl"), encoding="utf-8") as fh:
                    self.assertEqual(len(fh.readlines()), 5)
                seen = dict(beliefs._seen)
                out = arbiter.latest(now=NOW + 10)
                self.assertEqual(out["age_s"], 10.0)
                self.assertEqual(out["beliefs"]["floor"]["age_s"], 13.0)
                arbiter._latest = None
                arbiter.latest(now=NOW + 999)                      # fresh read for the API
                self.assertEqual(beliefs._seen, seen)              # read-only
        finally:
            for k, v in saved.items():
                setattr(state, k, v)
            floors.reset_after_prestige()
            floors.S._last_destruct.clear()
            floors.S.last_trace.clear()
            floors.S._panel_read_ts = 0.0

    def test_snapshot_reads_without_writing(self):
        from features import floors
        floors.reset_after_prestige()
        try:
            with mock.patch.object(state, "current_floor", 20, create=True), \
                    mock.patch.object(state, "current_floor_stale", True, create=True), \
                    mock.patch.object(state, "floor_applied", floor_view.record("star_follow"), create=True), \
                    mock.patch.object(state, "floor_star_floor", 22, create=True):
                floors.S._applied = "exp"
                snap = beliefs.snapshot(NOW)
                self.assertFalse(snap["floor"].exact)
                self.assertEqual((snap["floor_guess"].value, snap["floor_guess"].exact), (22, False))
                self.assertEqual((snap["applied"].value, snap["applied"].exact), ("exp", False))  # not seen
                self.assertEqual(floor_view.parked_floor(), 22)
                self.assertTrue(floor_view.star_active())
        finally:
            floors.reset_after_prestige()


class ClaimMemoryTest(unittest.TestCase):
    """Audit B3: the claim memory belongs to the floor actuator. The journal
    pass remembers nothing, so it can neither store a claim it did not apply
    nor extend a contract hold."""

    def test_shadow_star_does_not_remember(self):
        from features.policy import activities
        memory = {}
        pre = make(floor=30, delve_live=True, hold_until=NOW + 100,
                   wf={"contracts_delve": True, "auto_prestige": False})
        with mock.patch.object(activities, "memory", return_value=memory), \
                mock.patch.object(arbiter, "_finish", return_value={}):
            arbiter.shadow_star(pre, "contract floor hold", now=NOW)
        self.assertNotIn("delve", memory)

    def test_shadow_check_does_not_remember(self):
        """`shadow_check` runs after `star_floor` in `floor_manager`: a
        `remember` of its own would store a delve claim on a tick where the
        star step stayed silent (a paused tick, a resume before the floor
        read)."""
        from features import floors
        from features.policy import activities
        saved = floors.S.last_decision
        try:
            memory = {}
            pre = make(floor=30, delve_live=True, hold_until=NOW + 100,
                       wf={"contracts_delve": True, "auto_prestige": False})
            floors.S.last_decision = (arbiter.decide(pre, NOW), pre)
            with mock.patch("features.beliefs.snapshot", return_value=pre), \
                    mock.patch.object(floors.S, "last_trace", {}), \
                    mock.patch.object(activities, "memory", return_value=memory), \
                    mock.patch.object(arbiter, "_finish", return_value={}):
                self.assertIsNotNone(arbiter.shadow_check(pre, now=NOW))
            self.assertNotIn("delve", memory)
        finally:
            floors.S.last_decision = saved


if __name__ == "__main__":
    unittest.main()
