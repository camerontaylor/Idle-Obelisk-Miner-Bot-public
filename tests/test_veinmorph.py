"""Veinmorpher Bomb on auto-fire while it qualifies (owner 2026-12-06):
features/bomb_policy.veinmorph, the arbiter and legacy rules, the panel read."""
import os
import time
import unittest
from unittest import mock

import cv2

import config.settings as s
from features import bomb_policy as bp
from features import floors
from features.beliefs import Belief
from test_arbiter import make, run

PANEL = os.path.join(os.path.dirname(__file__), "data", "bombs", "panel_veinmorpher_1740.png")
DEEPSEA = (43, 48)


def rule(floor, count, applied=None, cap=48, prefer=DEEPSEA):
    return bp.veinmorph(floor, count, applied, cap, prefer, 1050, 100)
from tests.target_helpers import make_cfg, queue_patch


class RuleTest(unittest.TestCase):
    def test_excess_on_any_vein_floor(self):
        self.assertTrue(rule(30, 1740))
        self.assertTrue(rule(5, 1050))

    def test_excess_hysteresis_once_on(self):
        self.assertFalse(rule(30, 1000))
        self.assertTrue(rule(30, 1000, applied="veinmorph"))
        self.assertFalse(rule(30, 949, applied="veinmorph"))

    def test_below_excess_only_inside_the_preference(self):
        self.assertTrue(rule(45, 100))
        self.assertFalse(rule(45, 0, applied="veinmorph"))
        self.assertFalse(rule(30, 300, prefer=None))

    def test_never_past_star_max_floor(self):
        self.assertFalse(rule(50, 1740))
        self.assertTrue(rule(70, 1740, cap=None))     # STAR_MAX_FLOOR 0 = no limit

    def test_min_floor_cloud(self):
        """Owner 2026-12-07: from Cloud (31) only; owner 2026-12-09: below it in excess."""
        self.assertTrue(bp.veinmorph(5, 1740, None, 60, None, 1050, 100, min_floor=31))
        self.assertTrue(bp.veinmorph(30, 1000, "veinmorph", 60, None, 1050, 100, min_floor=31))   # hysteresis
        self.assertFalse(bp.veinmorph(30, 900, "veinmorph", 60, None, 1050, 100, min_floor=31))
        self.assertFalse(bp.veinmorph(20, 1000, None, 60, (19, 24), 1050, 100, min_floor=31))  # preference needs 31+
        self.assertTrue(bp.veinmorph(31, 1740, None, 60, None, 1050, 100, min_floor=31))
        self.assertFalse(bp.veinmorph(61, 5000, None, 60, None, 1050, 100, min_floor=31))   # never above the cap
        self.assertTrue(rule(5, 1050))                 # 0 = no minimum

    def test_unknown_floor_or_count(self):
        self.assertIsNone(rule(None, 1740))
        self.assertTrue(rule(45, None, applied="veinmorph"))
        self.assertFalse(rule(45, None))


def vein(b, count, cap=48, prefer=DEEPSEA):
    b["bombs.veinmorph"] = Belief(count, "bomb panel", 999_995.0, count is not None)
    b["cfg"].value.update(star_max_floor=cap, star_prefer=prefer)
    return b


class BufferTest(unittest.TestCase):
    """Owner 2026-12-07: a bomb that fires while it has charges starts only
    from BOMB_EXCESS_RANGE charges and, once on, runs down to 0."""

    def test_veinmorph_inside_the_preference(self):
        self.assertFalse(rule(45, 3))                       # a refilled charge or two: stays off
        self.assertFalse(rule(45, 99))
        self.assertTrue(rule(45, 100))
        self.assertTrue(rule(45, 3, applied="veinmorph"))   # once on: down to 0
        self.assertFalse(rule(45, 0, applied="veinmorph"))

    def test_exp_start(self):
        kw = dict(tiers=bp.EXP_FLOOR_TIERS, resource_bombs=True, resource_min=None, saving="",
                  delve=lambda: False, prefer=False, parked=False, ex=1050, ex_range=100, destruct_floor=60)
        self.assertEqual(bp.wanted(40, 99, None, {}, **kw), "early")
        self.assertEqual(bp.wanted(40, 100, None, {}, **kw), "exp")
        self.assertEqual(bp.wanted(40, 5, "exp", {}, **kw), "exp")

    def test_deep_delve_resource_bombs(self):
        rest = lambda early, applied: bp.resource_rest(False, True, "excess", "", lambda: True, early, applied,
                                                       1050, 100)
        self.assertEqual(rest({"plenty": 3, "transmuter": 0}, "off"), "off")
        self.assertEqual(rest({"plenty": 100, "transmuter": 0}, "off"), "early")
        self.assertEqual(rest({"plenty": 3, "transmuter": 0}, "plenty"), "early")
        self.assertEqual(rest({"plenty": 0, "transmuter": 0}, "plenty"), "off")


class ArbiterTest(unittest.TestCase):
    def test_on_in_excess_over_the_resource_bomb(self):
        d = run(vein(make(floor=30, plenty=1200, transmuter=1100, exp=50, cfg={"resource_min": "excess"}), 1740))
        self.assertEqual(d.bomb, "veinmorph")
        self.assertIn("Veinmorpher", d.bomb_because)     # phase 3c: the table's reason

    def test_off_again_when_not_qualified(self):
        d = run(vein(make(floor=30, applied="veinmorph", exp=50, plenty=10, transmuter=10), 500))
        # owner 2026-12-16 (no charge saving): below its excess and outside
        # the star preference it still fires on its own row
        self.assertEqual(d.bomb, "veinmorph")
        self.assertIn("no charge saving", d.bomb_because)
        d = run(vein(make(floor=52, applied="veinmorph", exp=50), 1740))
        self.assertNotEqual(d.bomb, "veinmorph")

    def test_min_floor_setting_reaches_the_arbiter(self):
        b = vein(make(floor=20, plenty=1200, transmuter=1100, exp=50, cfg={"resource_min": "excess"}), 900)
        b["cfg"].value.update(veinmorph_min_floor=31)
        self.assertNotEqual(run(b).bomb, "veinmorph")
        b = vein(make(floor=20, plenty=1200, transmuter=1100, exp=50, cfg={"resource_min": "excess"}), 1740)
        b["cfg"].value.update(veinmorph_min_floor=31)
        self.assertEqual(run(b).bomb, "veinmorph")      # owner 2026-12-09: in excess below 31
        b = vein(make(floor=33, plenty=1200, transmuter=1100, exp=50, cfg={"resource_min": "excess"}), 1740)
        b["cfg"].value.update(veinmorph_min_floor=31)
        self.assertEqual(run(b).bomb, "veinmorph")

    def test_inside_the_preference_below_excess(self):
        self.assertEqual(run(vein(make(floor=45, exp=0), 120)).bomb, "veinmorph")
        # owner 2026-12-16 (no charge saving): no start buffer
        self.assertEqual(run(vein(make(floor=45, exp=0), 20)).bomb, "veinmorph")
        # the prestige order ranks Exp first; 50 charges are enough
        self.assertEqual(run(vein(make(floor=45, exp=50), 120)).bomb, "exp")
        self.assertEqual(run(vein(make(floor=45, exp=0, applied="veinmorph"), 1)).bomb, "veinmorph")

    def test_ahead_of_target_farming(self):
        # Grainbow hunting, the old competitor here, is gone (PR 1).
        d = run(vein(make(floor=25, exp=50, transmuter=1200), 1740))
        self.assertEqual(d.bomb, "veinmorph")
        d = run(vein(make(floor=30, exp=50, transmuter=500, target_floor=30, target_hold="x"), 1740))
        self.assertNotEqual(d.bomb, "veinmorph")

    def test_guessed_floor_keeps_what_is_applied(self):
        self.assertEqual(run(vein(make(floor=None, exact=False, guess=30, applied="veinmorph"), 1740)).bomb,
                         "veinmorph")
        self.assertNotEqual(run(vein(make(floor=None, exact=False, guess=30, applied="off"), 1740)).bomb,
                            "veinmorph")


class VeinFarmTest(unittest.TestCase):
    """Owner 2026-12-07: a target farming its veins fires the Veinmorpher
    whenever it has the standard buffer (BOMB_EXCESS_RANGE)."""

    def farm(self, count, applied=None):
        b = vein(make(floor=24, applied=applied, exp=50, plenty=900, transmuter=900,
                      target_floor=24, target_hold="g8"), count)
        b["target_veins"] = Belief("Virtual", "state", 999_995.0)
        return run(b)

    def test_rule(self):
        self.assertTrue(bp.vein_farm(100, "off", 100))
        self.assertFalse(bp.vein_farm(99, "off", 100))
        self.assertTrue(bp.vein_farm(3, "veinmorph", 100))
        self.assertFalse(bp.vein_farm(0, "veinmorph", 100))
        self.assertIsNone(bp.vein_farm(None, "off", 100))

    def test_arbiter_fires_it_with_the_buffer_outside_the_preference(self):
        d = self.farm(300)
        self.assertEqual(d.bomb, "veinmorph")
        self.assertTrue(any("on the veins" in w for w in d.because), d.because)
        self.assertEqual(self.farm(20, applied="veinmorph").bomb, "veinmorph")
        self.assertNotEqual(self.farm(20).bomb, "veinmorph")      # below the buffer: farm bomb
        self.assertEqual(self.farm(None, applied="veinmorph").bomb, "veinmorph")

    def test_bar_farming_keeps_its_bomb(self):
        d = run(vein(make(floor=24, exp=50, transmuter=900, target_floor=24, target_hold="g8"), 300))
        self.assertNotEqual(d.bomb, "veinmorph")


class PanelAndLegacyTest(unittest.TestCase):
    def test_count_read_only_with_the_icon_at_its_slot(self):
        img = cv2.imread(PANEL)
        self.assertEqual(floors.vein_count(img), 1740)
        moved = img.copy()
        moved[1081:1171, 541:641] = img[1181:1271, 541:641]     # Infinity's tile in its place
        self.assertIsNone(floors.vein_count(moved))

    def test_slot_templates_do_not_take_the_veinmorpher_for_another_bomb(self):
        g = cv2.cvtColor(cv2.imread(PANEL), cv2.COLOR_BGR2GRAY)
        tile = g[1081:1171, 541:641]
        scores = {n: floors._found(g, t, (541, 1081, 641, 1171), 0.0)["score"]
                  for n, t in floors.AF_SLOT.items()}
        self.assertEqual(max(scores, key=scores.get), "veinmorph")
        self.assertTrue(all(v < floors.AF_SLOT_THR for n, v in scores.items() if n != "veinmorph"), scores)
        self.assertEqual(tile.shape, (90, 100))

    def test_live_auto_fire_slot_reads_veinmorph(self):
        img = cv2.imread(os.path.join(os.path.dirname(__file__), "data", "bombs", "autofire_slot_veinmorph_on.png"))
        self.assertEqual(floors.slot_bomb(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)), "veinmorph")

    def test_legacy_uses_the_settings(self):
        with mock.patch.object(s, "STAR_MAX_FLOOR", 48, create=True), \
                mock.patch.object(s, "STAR_PREFER_ZONE", "deepsea", create=True), \
                mock.patch.object(s, "BOMB_EXCESS", 1050, create=True), \
                mock.patch.object(s, "BOMB_EXCESS_RANGE", 100, create=True):
            self.assertTrue(floors.veinmorph_wanted(30, applied="off", count=1740))
            self.assertFalse(floors.veinmorph_wanted(30, applied="off", count=500))
            self.assertTrue(floors.veinmorph_wanted(44, applied="off", count=500))
            self.assertFalse(floors.veinmorph_wanted(49, applied="off", count=1740))


class VeinmorphPriorityTest(unittest.TestCase):
    """Owner 2026-12-07: FLOOR_PRIORITY "veinmorph" = stars while the
    Veinmorpher is in excess, else contracts (Deep Delve)."""

    def setUp(self):
        self._saved = (floors._last_vein, floors._vein_stars)
        floors._vein_stars = False

    def tearDown(self):
        floors._last_vein, floors._vein_stars = self._saved

    def mode(self, count, setting="veinmorph"):
        floors._last_vein = count
        with mock.patch.object(s, "FLOOR_PRIORITY", setting, create=True), \
                mock.patch.object(s, "BOMB_EXCESS", 1050, create=True), \
                mock.patch.object(s, "BOMB_EXCESS_RANGE", 100, create=True):
            return floors.active_priority(log=lambda m: None)

    def test_stars_in_excess_with_hysteresis(self):
        self.assertEqual(self.mode(947), "contracts")
        self.assertEqual(self.mode(1050), "stars")
        self.assertEqual(self.mode(960), "stars")        # kept down to excess - range
        self.assertEqual(self.mode(949), "contracts")
        self.assertEqual(self.mode(None), "contracts")    # unread: last choice

    def test_other_settings_unchanged(self):
        self.assertEqual(self.mode(10, "stars"), "stars")
        self.assertEqual(self.mode(1740, "stars"), "stars")

    def test_contracts_mode_yields_to_veinmorpher_excess(self):
        """Owner 2026-12-12: in "contracts" a Veinmorpher in excess pre-empts
        Deep Delve (same latch and hysteresis as veinmorph)."""
        self.assertEqual(self.mode(947, "contracts"), "contracts")
        self.assertEqual(self.mode(1050, "contracts"), "stars")
        self.assertEqual(self.mode(960, "contracts"), "stars")     # kept down to excess - range
        self.assertEqual(self.mode(949, "contracts"), "contracts")
        # Phase 4b: delve_active reads the applied claim, not active_priority;
        # test_the_claim_follows_the_setting below covers the contract hold.

    def test_the_claim_follows_the_setting(self):
        """Phase 4b: the step applies the activity claim; FLOOR_PRIORITY
        reaches it through the strategy, so "veinmorph" claims delve while
        the Veinmorpher is not in excess."""
        import time
        import config.app_state as state
        from features import arbiter, beliefs
        for count, mode in ((1740, "stars"), (500, "contracts")):
            floors._last_vein = count
            floors._vein_stars = False
            floors._vein_excess(lambda m: None)
            with mock.patch.object(s, "FLOOR_PRIORITY", "veinmorph", create=True), \
                    mock.patch.object(floors, "delve_on", return_value=True), \
                    mock.patch.object(floors, "_delve_live", True), \
                    mock.patch.object(state, "workflows", {"contracts_delve": {"enabled": True}},
                                      create=True):
                now = time.time()
                snap = beliefs.snapshot(now, remember=False)
                claim = arbiter.decide(snap, now,
                                       claim_memory={}).claim
                self.assertEqual(floors.active_priority(log=lambda m: None), mode)
            self.assertEqual((claim or {}).get("activity") == "delve", mode == "contracts")


class DelveStarsPriorityTest(unittest.TestCase):
    """Owner 2026-12-12: FLOOR_PRIORITY "delve_stars" = Deep Delve contract
    jumps while it is live (Plenty / Transmuter in excess), else star chasing;
    the Veinmorpher in excess goes first and takes the floor from a target."""

    def setUp(self):
        self._saved = (floors._last_vein, floors._vein_stars)
        floors._vein_stars = False
        floors._last_vein = 500

    def tearDown(self):
        floors._last_vein, floors._vein_stars = self._saved

    def test_veinmorpher_excess_first(self):
        with mock.patch.object(s, "FLOOR_PRIORITY", "delve_stars", create=True), \
                mock.patch.object(s, "BOMB_EXCESS", 2000, create=True), \
                mock.patch.object(s, "BOMB_EXCESS_RANGE", 100, create=True), \
                mock.patch.object(floors, "delve_on", return_value=True):
            self.assertEqual(floors.active_priority(log=lambda m: None), "contracts")
            self.assertFalse(floors.vein_yield())
            floors._last_vein = 2659
            self.assertEqual(floors.active_priority(log=lambda m: None), "stars")
            # owner 2026-12-16 ("Target beats excess"): the target keeps its floor
            self.assertFalse(floors.vein_yield())
            floors._last_vein = 1950                      # kept down to excess - range
            self.assertFalse(floors.vein_yield())
            floors._last_vein = 1890
            self.assertFalse(floors.vein_yield())
        with mock.patch.object(s, "FLOOR_PRIORITY", "contracts", create=True):
            floors._last_vein = 2659
            self.assertFalse(floors.vein_yield())           # other modes keep the target's floor

    def test_target_yields_its_floor(self):
        from features import targets
        import config.app_state as state
        state.target_hold, state.target_floor = "Unlock Jungle Zone Veins", 62
        logs = []
        with mock.patch.object(floors, "target_yield", return_value="the Veinmorpher is in excess"), \
                mock.patch.object(targets, "level_of", return_value=0), \
                mock.patch.object(targets, "_armed_saved", return_value="Unlock Jungle Zone Veins"), \
                mock.patch.object(targets, "_set_armed_saved"), \
                mock.patch.object(targets, "_set_saved"):
            res = targets.tick(lambda: None, None, None, logs.append,
                               make_cfg(name="Unlock Jungle Zone Veins"))
            self.assertEqual(targets.armed_name(), "Unlock Jungle Zone Veins")   # still armed: prestige held
        self.assertIn("Veinmorpher", res)
        self.assertEqual((state.target_hold, state.target_floor), ("", None))
        self.assertTrue(any("star floors first" in m for m in logs))

    def test_yielded_target_still_blocks_prestige(self):
        """Coordinator 2026-12-12: the prestige hold follows "armed and
        unfinished", not "holds the floor"; it frees on completion or when the
        step is disabled."""
        from features import targets, workflows
        import config.app_state as state
        listed = [make_cfg(name="T", page="construct_research")]
        saved = {"_armed": "T"}

        def check():
            logs = []
            with queue_patch(*listed), \
                    mock.patch.object(state, "workflows", {"target_upgrade": {"enabled": True}}, create=True), \
                    mock.patch.object(targets, "_load", return_value=saved), \
                    mock.patch.object(workflows, "_log_step", side_effect=lambda m, wf: logs.append(m)), \
                    mock.patch("features.run_tracker.prestige_due", return_value=(False, "not due")):
                workflows._step_prestige_check({"type": "prestige_check"}, {})
            return any("held - targeted upgrade" in m for m in logs)

        state.target_hold, state.target_floor = "T", 62
        with mock.patch.object(targets, "_set_saved"):
            targets.yield_floor(lambda m: None, "the star buff is on")
        self.assertEqual((state.target_hold, state.target_floor), ("", None))
        self.assertTrue(check())                            # yielded, still blocks
        cfg = listed.pop()
        self.assertFalse(check())                           # switched off: frees it
        listed.append(cfg)
        with mock.patch.object(targets, "level_of", return_value=1), \
                mock.patch.object(targets, "_load", return_value=saved), \
                mock.patch.object(targets, "_set_armed_saved", side_effect=lambda n: saved.update(_armed=n)), \
                mock.patch.object(targets, "_set_saved"):
            targets.tick(lambda: None, None, None, lambda m: None, cfg)
        self.assertFalse(check())                           # bought: released, prestige free

    def test_star_buff_yields_in_every_mode(self):
        import config.app_state as state
        saved = getattr(state, "star_buff_seen_ts", 0.0)
        try:
            state.star_buff_seen_ts = time.time()
            for mode in ("contracts", "delve_stars", "happybot"):
                with mock.patch.object(s, "FLOOR_PRIORITY", mode, create=True):
                    with mock.patch.object(floors, "star_floor_ready", return_value=True):
                        self.assertEqual(floors.target_yield(), "the star buff is on")
                    with mock.patch.object(floors, "star_floor_ready", return_value=False):
                        self.assertEqual(floors.target_yield(), "")   # nowhere to park (2026-12-27)
            state.star_buff_seen_ts = 0.0
            with mock.patch.object(s, "FLOOR_PRIORITY", "contracts", create=True):
                self.assertEqual(floors.target_yield(), "")
        finally:
            state.star_buff_seen_ts = saved
            state.target_hold, state.target_floor = "", None

    def test_follows_delve_on(self):
        """Phase 4b: "delve_stars" claims delve while Deep Delve is live and
        a star follow otherwise."""
        import time
        import config.app_state as state
        from features import arbiter, beliefs
        for live, prio in ((True, "contracts"), (False, "stars")):
            with mock.patch.object(s, "FLOOR_PRIORITY", "delve_stars", create=True), \
                    mock.patch.object(floors, "delve_on", return_value=live), \
                    mock.patch.object(floors, "_delve_live", live), \
                    mock.patch.object(state, "workflows", {"contracts_delve": {"enabled": True}},
                                      create=True):
                self.assertEqual(floors.active_priority(log=lambda m: None), prio)
                now = time.time()
                snap = beliefs.snapshot(now, remember=False)
                snap["floor"] = snap["floor"].__class__(30, "test", now, True)
                claim = arbiter.decide(snap, now,
                                       claim_memory={}).claim
            self.assertEqual((claim or {}).get("activity") == "delve", live)


if __name__ == "__main__":
    unittest.main()


class TwoZonePreferenceTest(unittest.TestCase):
    """Owner 2026-12-09: VEINMORPH_MIN_FLOOR 19 and STAR_PREFER_ZONE "virtual+cloud"."""

    def test_ranges(self):
        both = ((19, 24), (31, 36))
        self.assertEqual(bp.prefer_ranges((31, 36)), [(31, 36)])
        self.assertEqual(bp.prefer_ranges(both), [(19, 24), (31, 36)])
        self.assertEqual(bp.prefer_ranges(None), [])
        for f, want in ((19, True), (24, True), (27, False), (33, True), (37, False)):
            self.assertEqual(bp.in_prefer(both, f), want, f)
        self.assertEqual(bp.prefer_text(both), "19-24+31-36")

    def test_veinmorph_inside_either_zone_below_excess(self):
        both = ((19, 24), (31, 36))
        self.assertTrue(bp.veinmorph(21, 200, None, 60, both, 1500, 100, min_floor=19))
        self.assertTrue(bp.veinmorph(34, 200, None, 60, both, 1500, 100, min_floor=19))
        self.assertFalse(bp.veinmorph(27, 200, None, 60, both, 1500, 100, min_floor=19))   # Space: excess only
        self.assertTrue(bp.veinmorph(27, 1600, None, 60, both, 1500, 100, min_floor=19))

    def test_valley_then_stone(self):
        """Owner 2026-12-12: "Star buff target priority to valley -> stone"."""
        from features import floors
        with mock.patch.object(floors.s, "STAR_PREFER_ZONE", "valley+stone", create=True), \
                mock.patch("features.targets.vein_prefer", return_value=None):
            prefer, _note = floors.star_prefer("19-24")
        self.assertEqual(prefer, ((1, 8), (55, 60)))
        self.assertEqual(floors.pick_sign([4, 21, 39, 57], prefer), 57)     # Valley first
        self.assertEqual(floors.pick_sign([4, 21, 39, 42], prefer), 4)      # then Stone
        self.assertEqual(floors.pick_sign([12, 21, 39], prefer), 39)        # else the deepest

    def test_setting_and_star_floor_pick(self):
        from features import floors
        with mock.patch.object(floors.s, "STAR_PREFER_ZONE", "virtual+cloud", create=True), \
                mock.patch("features.targets.vein_prefer", return_value=None):
            prefer, note = floors.star_prefer("19-24")
        self.assertEqual(prefer, ((19, 24), (31, 36)))
        self.assertIn("19-24+31-36", note)
        self.assertEqual(floors.pick_sign([3, 22, 28, 33, 40], prefer), 33)
        self.assertEqual(floors.pick_sign([3, 22, 28, 40], prefer), 22)
        self.assertEqual(floors.pick_sign([3, 28, 40], prefer), 40)


class ExpOverVeinTest(unittest.TestCase):
    """Watcher 2026-12-09: Exp sat at its cap (~2200) for an hour while the
    Veinmorpher held the slot on the Cloud star floors."""

    def test_rule(self):
        f = lambda e, v, a=None: bp.exp_over_vein(e, v, a, 1050, 100)
        self.assertTrue(f(2206, 600))                    # Veinmorpher only by preference: Exp wins
        self.assertFalse(f(900, 600))                    # Exp not in excess
        self.assertTrue(f(1000, 600, "exp"))             # hysteresis once firing
        self.assertFalse(f(940, 600, "exp"))
        # owner 2026-12-09 17:45: both in excess -> the Veinmorpher, however full Exp is
        self.assertFalse(f(2206, 1533))
        self.assertFalse(f(2206, 1050, "exp"))           # Veinmorpher reached excess: it takes over
        self.assertTrue(f(2206, 1000, "exp"))            # not yet in excess: Exp keeps the slot
        self.assertFalse(f(2206, 960, "veinmorph"))      # Veinmorpher spends down to excess - range
        self.assertTrue(f(2206, 940, "veinmorph"))       # then Exp
        self.assertFalse(f(None, 600))
        self.assertTrue(f(2206, None))

    def test_arbiter_picks_the_exp_only_from_its_tier(self):
        """Owner 2026-12-09: Exp in excess beats an available Veinmorpher,
        from the Exp's own start floor. The deep preset carries the live step
        tiers (0:44, excess:38): on floor 33 the Exp does not fire, so the
        Veinmorpher in the cloud preference takes the slot."""
        b = vein(make(floor=33, exp=2206, star=True, parked=33), 600, cap=60, prefer=(31, 36))
        d = run(b)
        self.assertEqual(d.bomb, "veinmorph", d.because)
        b = vein(make(floor=45, exp=2206, star=True, parked=45), 600, cap=60, prefer=(31, 36))
        d = run(b)
        self.assertEqual(d.bomb, "exp", d.because)      # from the tier: Exp in excess first
        b = vein(make(floor=33, exp=800, star=True, parked=33), 600, cap=60, prefer=(31, 36))
        self.assertEqual(run(b).bomb, "veinmorph")
        b = vein(make(floor=33, exp=1200, star=True, parked=33), 2100, cap=60, prefer=(31, 36))
        self.assertEqual(run(b).bomb, "veinmorph")   # both in excess: Veinmorpher first (owner 2026-12-09)


class ContractHoldTest(unittest.TestCase):
    """Owner 2026-12-11 (journal 16:41-16:49): on a Deep Delve contract floor
    Plenty 2647 / Transmuter 2300 were in excess, but the Veinmorpher (1646,
    in excess) and then the Exp Bomb (exp_after_gain) took the slot, so
    Deep Delve never ended. The resource bomb keeps the slot during the hold."""

    def _rule(self, want, hold=True, delve=True, farming=None, parked=False):
        return bp.contract_hold(want, hold=hold, delve=delve, farming=farming, parked=parked)

    def test_resource_bomb_over_exp_and_veinmorpher(self):
        self.assertEqual(self._rule("exp"), ("early", True))
        # owner 12-11 ~19:20 (review c): the Veinmorpher pre-empts the next hold, not inside it
        self.assertEqual(self._rule("veinmorph"), ("early", True))
        self.assertEqual(self._rule("early"), ("early", True))
        self.assertEqual(self._rule("transmuter"), ("transmuter", True))   # a named resource bomb stays

    def test_other_cases_keep_their_choice(self):
        self.assertEqual(self._rule("exp", hold=False), ("exp", False))       # no contract hold
        self.assertEqual(self._rule("exp", delve=False), ("exp", False))      # resource stocks not in excess
        self.assertEqual(self._rule("veinmorph", farming=31), ("veinmorph", False))
        self.assertEqual(self._rule("exp", parked=True), ("exp", False))
        self.assertEqual(self._rule("destruct"), ("destruct", False))

    def test_arbiter_journal_scenario(self):
        # 16:42:27: floor 37 held, Exp 2581, Plenty 2647, Transmuter 2318, Veinmorpher 1650.
        kw = dict(floor=37, exp=2581, plenty=2647, transmuter=2318, slot="exp", memory="exp",
                  world1_done=True, delve_live=True, wf={"auto_prestige": False, "contracts_delve": True},
                  cfg={"excess": 1500, "resource_min": "excess"})
        # Phase 3c follows owner decision c: a Veinmorpher in excess pre-empts
        # the hold and gets a floor to spend on (the 3b journal's group C; C1,
        # the bomb *inside* the hold, is still open for the coordinator).
        held = vein(make(hold_until=999_999.0 + 43, **kw), 1650, cap=60, prefer=None)
        d = run(held)
        self.assertEqual(d.bomb, "veinmorph", d.because)
        kw.update(exp=1400, plenty=2000)
        held = vein(make(hold_until=999_999.0 + 43, **kw), 1650, cap=60, prefer=None)
        self.assertEqual(run(held).bomb, "veinmorph")   # still in excess: spent first
        free = vein(make(**kw), 1650, cap=60, prefer=None)
        self.assertEqual(run(free).bomb, "veinmorph")   # no hold: the Veinmorpher in excess first
        held = vein(make(hold_until=999_999.0 + 43, **kw), 1300, cap=60, prefer=None)
        d = run(held)
        self.assertEqual(d.bomb, "transmuter", d.because)   # available: the hold's resource bomb, not Exp


class VeinPriorityOutsidePrestigeTest(unittest.TestCase):
    """Owner 2026-12-11: "Make the exp > vein check specific for the relevant
    prestiging modes ... I never want to see veinmorpher bombs wasted." With
    auto_prestige off the Veinmorpher keeps the slot over an Exp excess."""

    def test_arbiter(self):
        # Owner 2026-12-11. Floor 40 so the Exp can start (deep preset tiers).
        kw = dict(floor=40, exp=2206, cfg={"excess": 1500})
        b = vein(make(wf={"auto_prestige": True}, **kw), 600, cap=60, prefer=(31, 36))
        self.assertEqual(run(b).bomb, "exp")            # prestige runs: Exp in excess first
        b = vein(make(wf={"auto_prestige": False}, **kw), 1600, cap=60, prefer=(31, 36))
        self.assertEqual(run(b).bomb, "veinmorph")      # deep run: both in excess, the Veinmorpher
        b = vein(make(wf={"auto_prestige": False}, **kw), 600, cap=60, prefer=(31, 36))
        self.assertEqual(run(b).bomb, "veinmorph")      # deep run: Exp has no excess rank (owner 2026-12-20)

    def test_exp_after_gain_only_in_prestige_runs(self):
        with mock.patch.object(floors, "prestige_runs", return_value=False), \
                mock.patch.object(floors, "exp_gate_open", return_value=True):
            ready = floors.prestige_runs() and floors.exp_gate_open(40)
        self.assertFalse(ready)
        self.assertEqual(bp.exp_after_gain("veinmorph", parked=True, farming=None, gain_ready=ready,
                                           exp_count=1569, applied="exp", ex_range=100), ("veinmorph", False))


class ExpAfterGainTest(unittest.TestCase):
    """Owner 2026-12-10: after the Exp Gain target the Exp Bomb replaces the
    Veinmorpher unless the Exp Bomb is depleted; star target "deepest"."""

    def _rule(self, want, parked=False, farming=None, ready=True, count=1500, applied="veinmorph"):
        return bp.exp_after_gain(want, parked=parked, farming=farming, gain_ready=ready, exp_count=count,
                                 applied=applied, ex_range=100)

    def test_exp_replaces_the_veinmorpher(self):
        self.assertEqual(self._rule("veinmorph"), ("exp", True))                  # floor 60, vein in excess
        self.assertEqual(self._rule("veinmorph", parked=True), ("exp", True))     # star park
        self.assertEqual(self._rule("off", parked=True), ("exp", True))           # star park, vein empty
        self.assertEqual(self._rule("early"), ("early", True))                    # other choices stay

    def test_veinmorpher_while_exp_held_depleted_or_farming(self):
        self.assertEqual(self._rule("veinmorph", ready=False), ("veinmorph", False))   # before Exp Gain
        self.assertEqual(self._rule("veinmorph", count=50), ("veinmorph", False))      # below the start buffer
        self.assertEqual(self._rule("veinmorph", count=0, applied="exp"), ("veinmorph", False))  # depleted
        self.assertEqual(self._rule("veinmorph", count=50, applied="exp"), ("exp", True))       # firing down to 0
        self.assertEqual(self._rule("veinmorph", farming=31), ("veinmorph", False))
        self.assertEqual(self._rule("veinmorph", count=None), ("veinmorph", False))

    def test_star_prefer_deepest(self):
        with mock.patch.object(floors.s, "STAR_PREFER_ZONE", "deepest", create=True):
            prefer, note = floors.star_prefer("19-24")
        self.assertIsNone(prefer)
        self.assertIn("deepest", note)


class DeepPickTest(unittest.TestCase):
    """Owner 2026-12-11: deep runs fire vein > transmuter > plenty > exp
    (waste the ones on the right) by category: excess (BOMB_EXCESS, the
    avoid-waste threshold), available, empty; destructive bombs only when
    none of the four is in excess."""

    def _pick(self, counts, applied=None, vein_ok=True, vein_avail_ok=True, deep=False, want="destruct"):
        full = {"exp": 0, "plenty": 0, "transmuter": 0, "veinmorph": 0, **counts}
        return bp.deep_pick(want, counts=full, applied=applied, vein_ok=vein_ok, vein_avail_ok=vein_avail_ok,
                            deep=deep, ex=2000, ex_range=100)[0]

    def test_categories(self):
        self.assertEqual(bp.deep_category(2000, False, 2000, 100), "excess")
        self.assertEqual(bp.deep_category(1950, True, 2000, 100), "excess")      # hysteresis
        self.assertEqual(bp.deep_category(1950, False, 2000, 100), "available")
        self.assertEqual(bp.deep_category(99, False, 2000, 100), "empty")
        self.assertEqual(bp.deep_category(5, True, 2000, 100), "available")      # firing: down to 0
        self.assertEqual(bp.deep_category(0, True, 2000, 100), "empty")
        self.assertEqual(bp.deep_category(None, False, 2000, 100), "empty")

    def test_value_order_in_excess_wastes_the_right(self):
        # 17:22 state: Exp 2649, Plenty 2635, Transmuter 2635: the Transmuter fires, Exp is the one wasted
        self.assertEqual(self._pick({"exp": 2649, "plenty": 2635, "transmuter": 2635, "veinmorph": 1300}),
                         "transmuter")
        self.assertEqual(self._pick({"veinmorph": 2100, "transmuter": 2600}), "veinmorph")
        # owner 2026-12-20: Exp has no excess rank, the available Veinmorpher wins
        self.assertEqual(self._pick({"exp": 2600, "veinmorph": 1900}), "veinmorph")

    def test_available_by_value_above_the_destruct_floor(self):
        self.assertEqual(self._pick({"veinmorph": 500, "transmuter": 1500, "exp": 1900}), "veinmorph")
        self.assertEqual(self._pick({"veinmorph": 500, "transmuter": 1500}, vein_avail_ok=False), "transmuter")
        self.assertEqual(self._pick({"veinmorph": 2100, "transmuter": 1500}, vein_ok=False, vein_avail_ok=False),
                         "transmuter")
        self.assertEqual(self._pick({"veinmorph": 50, "plenty": 50}), "destruct")   # all empty: old rules

    def test_destructive_only_without_excess(self):
        self.assertEqual(self._pick({"exp": 2100, "plenty": 1500}, deep=True), "destruct")   # no Exp excess rank
        self.assertEqual(self._pick({"exp": 1500, "plenty": 1500}, deep=True), "destruct")

    def test_arbiter_deep_run_only(self):
        kw = dict(floor=50, exp=2649, plenty=2635, transmuter=2635, slot="exp", memory="exp",
                  world1_done=True, cfg={"excess": 2000, "resource_min": "excess"})
        d = run(vein(make(wf={"auto_prestige": False}, **kw), 1343, cap=60, prefer=None))
        self.assertEqual(d.bomb, "transmuter", d.because)
        self.assertNotEqual(run(vein(make(wf={"auto_prestige": True}, **kw), 1343, cap=60, prefer=None)).bomb,
                            "transmuter")


class ContractHoldPrecedenceTest(unittest.TestCase):
    """Owner 2026-12-12 (via the coordinator): a running contract hold is not
    cut, but no NEXT contract jump while a target, a star park or a
    Veinmorpher spend waits for the floor."""

    @staticmethod
    def strategy(*activities):
        from features.policy import strategy
        return mock.patch.object(floors.policy, "current", return_value=strategy.Strategy(
            activities=frozenset(activities)))

    def active(self, until=0.0, on=("delve", "target_farm", "star_park"), **kw):
        from features import targets, workflows
        with mock.patch.object(floors, "active_priority", return_value="contracts"), \
                self.strategy(*on), \
                mock.patch.object(floors, "delve_on", return_value=True), \
                mock.patch.object(workflows, "_floor_held", return_value=False), \
                mock.patch.object(targets, "_armed", kw.get("armed", False)), \
                mock.patch.object(floors.state, "target_hold", kw.get("hold", ""), create=True), \
                mock.patch.object(floors, "star_buff_active", return_value=kw.get("buff", False)), \
                mock.patch.object(floors, "_vein_excess", return_value=kw.get("vein", False)), \
                mock.patch.object(floors.state, "floor_claim_activity", "delve", create=True), \
                mock.patch.object(floors.state, "floor_hold_until", until, create=True), \
                mock.patch.object(floors.state, "delve_claim_run", None, create=True):
            return workflows._cond_delve_active({}, "delve_active", {})[0]

    def test_no_new_jump_while_something_waits(self):
        self.assertTrue(self.active())
        self.assertFalse(self.active(armed=True))                    # armed, still climbing
        self.assertFalse(self.active(hold="Platinize Statue 1"))     # armed, not on its floor
        self.assertFalse(self.active(buff=True))
        self.assertFalse(self.active(vein=True))

    def test_a_switched_off_activity_does_not_wait(self):
        waiting = dict(armed=True, hold="upgrade_pickaxe", buff=True)
        self.assertTrue(self.active(on=("delve",), **waiting))
        self.assertFalse(self.active(on=("delve", "target_farm"), **waiting))
        self.assertFalse(self.active(on=("delve", "star_follow"), **waiting))

    def test_a_refusal_says_who_owns_the_floor_once(self):
        from features import workflows
        with mock.patch.object(floors.state, "floor_claim_activity", "climb", create=True), \
                mock.patch.object(workflows, "_delve_waiter", ""), \
                mock.patch.object(workflows, "_log_step") as log:
            for _ in range(2):
                self.assertFalse(workflows._cond_delve_active({}, "delve_active", {})[0])
        log.assert_called_once()
        self.assertIn("the floor belongs to climb", log.call_args.args[0])

    def test_running_hold_finishes(self):
        """The waiter only gates the next jump: floor_hold_until is left alone."""
        from features import targets
        until = time.time() + 30
        with mock.patch.object(floors.state, "floor_hold_until", until, create=True):
            self.assertFalse(self.active(until=until, armed=True))
            self.assertEqual(floors.state.floor_hold_until, until)
        with mock.patch.object(targets, "_armed", True), \
                self.strategy("delve", "target_farm"), \
                mock.patch.object(floors.state, "target_hold", "X", create=True):
            self.assertIn("waits for its floor", floors.floor_waiter())


class DeepResourceBombsTest(unittest.TestCase):
    """Owner 2026-12-12: "Veinmorpher or BoP" - DEEP_RESOURCE_BOMBS plenty."""

    def pick(self, choice, counts, applied=None, deep=False):
        return bp.deep_pick("early", counts=counts, applied=applied, vein_ok=True, vein_avail_ok=True,
                            deep=deep, ex=2000, ex_range=100, order=bp.deep_value(choice))[0]

    def test_default_keeps_the_transmuter_first(self):
        full = {"veinmorph": 500, "transmuter": 2900, "plenty": 2900, "exp": 2900}
        self.assertEqual(self.pick("transmuter+plenty", full), "transmuter")
        self.assertEqual(self.pick(None, full), "transmuter")
        self.assertEqual(bp.deep_value("nonsense"), bp.DEEP_VALUE)

    def test_plenty_only_never_picks_the_transmuter(self):
        full = {"veinmorph": 500, "transmuter": 2900, "plenty": 2900, "exp": 2900}
        self.assertEqual(self.pick("plenty", full), "plenty")
        low = {"veinmorph": 50, "transmuter": 2900, "plenty": 800, "exp": 2900}
        self.assertEqual(self.pick("plenty", low), "plenty")                   # Exp has no excess rank (2026-12-20)
        noexp = bp.deep_pick("early", counts=low, applied=None, vein_ok=True, vein_avail_ok=True, deep=False,
                             ex=2000, ex_range=100, order=bp.deep_value("plenty", exp=False))[0]
        self.assertEqual(noexp, "plenty")                                      # below EXP_MIN_FLOOR: Plenty
        self.assertEqual(bp.deep_pick("early", counts=low, applied=None, vein_ok=True, vein_avail_ok=True,
                                      deep=False, ex=2000, ex_range=100,
                                      order=bp.deep_value("plenty+transmuter", exp=False))[0], "transmuter")
        vein = {"veinmorph": 2100, "transmuter": 2900, "plenty": 2900, "exp": 2900}
        self.assertEqual(self.pick("plenty", vein), "veinmorph")


class ExpMinFloorTest(unittest.TestCase):
    """Owner 2026-12-12: "For now, disable exp bomb use below floor 60." """

    def test_exp_below_the_floor_takes_the_next_choice(self):
        block = bp.exp_floor_block
        self.assertEqual(block("exp", 59, 60, vein=True, early_ok=True)[0], "veinmorph")
        self.assertEqual(block("exp", 2, 60, vein=False, early_ok=True)[0], "early")
        self.assertEqual(block("exp", 2, 60, vein=False, early_ok=False)[0], "off")
        self.assertEqual(block("exp", 2, 60, vein=False, early_ok=True,
                               resource=bp.resource_fallback("plenty"))[0], "plenty")

    def test_no_change_at_or_above_the_floor_unknown_floor_or_no_limit(self):
        block = bp.exp_floor_block
        self.assertEqual(block("exp", 60, 60, vein=True, early_ok=True), ("exp", ""))
        self.assertEqual(block("exp", None, 60, vein=True, early_ok=True), ("exp", ""))
        self.assertEqual(block("exp", None, 60, vein=False, early_ok=True, unknown_blocks=True)[0], "early")
        self.assertEqual(block("exp", 2, 0, vein=True, early_ok=True), ("exp", ""))
        self.assertEqual(block("veinmorph", 2, 60, vein=True, early_ok=True), ("veinmorph", ""))

    def test_a_preset_minimum_applies_without_the_user_setting(self):
        from features import floors
        record = mock.Mock()
        record.bombs.exp.min_floor = 60
        with mock.patch.object(floors.s, "EXP_MIN_FLOOR", 0, create=True), \
                mock.patch.object(floors.policy, "current", return_value=record):
            self.assertEqual(floors.exp_floor_min(), 60)

    def test_star_floor_exp_respects_the_floor(self):
        from features import floors
        with mock.patch.object(floors.state, "star_floor_active", True, create=True), \
                mock.patch.object(floors.s, "STAR_EXP_MIN_FLOOR", 1, create=True), \
                mock.patch.object(floors.s, "BOMB_EXCESS", 1000), \
                mock.patch.object(floors.s, "BOMB_EXCESS_RANGE", 100):
            with mock.patch.object(floors.s, "EXP_MIN_FLOOR", 60, create=True):
                self.assertFalse(floors.star_exp(27, 5000))
            with mock.patch.object(floors.s, "EXP_MIN_FLOOR", 0, create=True):
                self.assertTrue(floors.star_exp(27, 5000))


    def test_resource_fallback_obeys_saving_and_threshold(self):
        """CodeRabbit PR #13: below EXP_MIN_FLOOR the fallback must not take a
        resource bomb the resource rule would refuse. Phase 3c deleted the
        live `floors.exp_floor_early_ok` with the live chain; the rule lives
        in the reverse shadow and in the table's guard 7, both through
        `bp.resource_rest(None, ...)` (parking is deliberately not passed)."""
        from dataclasses import replace
        from features.policy import legacy_autofire as legacy
        obs = legacy.Obs(exp=0, applied=None, early={"plenty": 2500, "transmuter": 300},
                         ex=2000, ex_range=100)
        ok = legacy._exp_floor_early_ok
        self.assertTrue(ok(replace(obs, resource_min=None, saving="")))              # no threshold
        self.assertTrue(ok(replace(obs, resource_min=floors.EXCESS, saving="")))     # 2500 >= 2000
        self.assertFalse(ok(replace(obs, resource_min=3000, saving="")))             # below resource_min
        # owner 2026-12-27: an armed target no longer banks the charges, so with
        # a threshold set (the live shape) only the threshold decides. With no
        # threshold at all any saving reason still switches off, as before.
        self.assertFalse(ok(replace(obs, resource_min=None, saving="target Jungle")))
        self.assertTrue(ok(replace(obs, resource_min=1700, saving="target Jungle")))
        self.assertFalse(ok(replace(obs, resource_min=3000, saving="target Jungle")))
        self.assertFalse(ok(replace(obs, resource_bombs=False, resource_min=None)))  # resource bombs off
        self.assertEqual(bp.exp_floor_block("exp", 2, 60, vein=False,
                                            early_ok=ok(replace(obs, resource_min=3000, saving="")))[0],
                         "off")

class ExpBuffTest(unittest.TestCase):
    """Owner 2026-12-11: the 3x Experience buff puts the Exp Bomb on auto-fire
    over every other choice (bomb_policy.exp_buff_fire), with three exceptions."""

    def fire(self, want="veinmorph", exp=500, applied=None, farming=None, floor=40,
             prestige=True, active=True, min_floor=0):
        return bp.exp_buff_fire(want, active=active, exp_count=exp, applied=applied, ex=2000, ex_range=100,
                                farming=farming, floor=floor, destruct_floor=60,
                                prestige=prestige, min_floor=min_floor)

    def test_a_preset_minimum_blocks_the_buff_on_an_unknown_floor(self):
        self.assertEqual(self.fire(floor=None, min_floor=60)[0], "veinmorph")

    def test_overrides_any_choice_while_exp_has_charges(self):
        for want in ("veinmorph", "early", "plenty", "transmuter", "off", "destruct", "mega", None):
            bomb, reason = self.fire(want)
            self.assertEqual(bomb, "exp", want)
            self.assertIn("3x Experience", reason)
        self.assertEqual(self.fire("exp"), ("exp", ""))                  # already: unchanged

    def test_buffered_start_and_down_to_zero(self):
        self.assertEqual(self.fire(exp=99)[0], "veinmorph")             # below BOMB_EXCESS_RANGE: not started
        self.assertEqual(self.fire(exp=100)[0], "exp")
        self.assertEqual(self.fire(exp=3, applied="exp")[0], "exp")     # once firing: down to 0
        self.assertEqual(self.fire(exp=0, applied="exp")[0], "veinmorph")
        self.assertEqual(self.fire(exp=None)[0], "veinmorph")           # count unknown

    def test_exceptions(self):
        self.assertEqual(self.fire(active=False)[0], "veinmorph")
        # The Grainbow hunting exception went (PR 1 of docs/COMBO_ROWS_PLAN.md):
        # a cheap floor no longer keeps its choice.
        self.assertEqual(self.fire("transmuter", floor=20)[0], "exp")
        self.assertEqual(self.fire("transmuter", farming=17)[0], "transmuter")      # target farming

    def test_destructive_floor(self):
        # prestige runs: XP is the goal, fires past BOMB_DESTRUCT_FLOOR and on a guessed floor
        self.assertEqual(self.fire("destruct", floor=65)[0], "exp")
        self.assertEqual(self.fire("destruct", floor=None)[0], "exp")
        # deep runs: the destructive choice stays unless Exp is in excess
        self.assertEqual(self.fire("destruct", floor=65, prestige=False)[0], "destruct")
        self.assertEqual(self.fire("destruct", floor=None, prestige=False)[0], "destruct")
        self.assertEqual(self.fire("destruct", floor=65, exp=2000, prestige=False)[0], "exp")
        self.assertEqual(self.fire("destruct", floor=65, exp=1950, applied="exp", prestige=False)[0], "exp")
        self.assertEqual(self.fire("plenty", floor=59, prestige=False)[0], "exp")   # above it: deep_pick loses

    def test_veinmorpher_in_excess_no_longer_kept(self):
        # Owner 2026-12-18 ("no more scarcity for bombs"): the 2026-12-11 (g)
        # Veinmorpher privilege is gone; the buff lifts Exp over it in deep runs too.
        self.assertEqual(self.fire("veinmorph", prestige=False)[0], "exp")
        self.assertEqual(self.fire("veinmorph", applied="veinmorph", prestige=False)[0], "exp")
        self.assertEqual(self.fire("veinmorph", prestige=True)[0], "exp")

    def test_arbiter_overrides_the_deep_run_value_order_and_a_veinmorpher_in_excess(self):
        kw = dict(floor=50, exp=600, plenty=2635, transmuter=2635, slot="transmuter", memory="transmuter",
                  world1_done=True, cfg={"excess": 2000, "resource_min": "excess"})
        b = vein(make(wf={"auto_prestige": False}, **kw), 2100, cap=60, prefer=None)
        self.assertEqual(run(b).bomb, "veinmorph")                  # deep run: Veinmorpher in excess first
        b["exp_buff"] = Belief(True, "test", 999_999.0, True)
        d = run(b)
        self.assertEqual(d.bomb, "exp", d.because)                  # owner 2026-12-18: no privilege
        self.assertTrue(any("3x Experience buff" in line for line in d.because), d.because)
        b = vein(make(wf={"auto_prestige": False}, **kw), 1500, cap=60, prefer=None)
        self.assertEqual(run(b).bomb, "transmuter")                 # Transmuter in excess first
        b["exp_buff"] = Belief(True, "test", 999_999.0, True)
        d = run(b)
        self.assertEqual(d.bomb, "exp", d.because)                  # the buff lifts Exp over it
        self.assertTrue(any("3x Experience buff" in line for line in d.because), d.because)
        b["cfg"].value["exp_buff_autofire"] = False                      # EXP_BUFF_AUTOFIRE off
        self.assertEqual(run(b).bomb, "transmuter")

    def test_arbiter_exceptions(self):
        buff = Belief(True, "test", 999_999.0, True)
        b = make(floor=17, exp=600, plenty=500, transmuter=500, target_floor=17)
        b["exp_buff"] = buff
        self.assertNotEqual(run(b).bomb, "exp")                      # target farming
        b = make(floor=65, exp=600, mega=300, infinity=200, world1_done=True, wf={"auto_prestige": False})
        b["exp_buff"] = buff
        self.assertIn(run(b).bomb, ("mega", "infinity"))             # deep run, destruct floor, no excess
        b = make(floor=65, exp=600, mega=300, infinity=200, wf={"auto_prestige": True})
        b["exp_buff"] = buff
        self.assertEqual(run(b).bomb, "exp")                          # prestige run
        b = make(floor=20, exp=600, transmuter=1500, cfg={"resource_min": "excess"})
        b["exp_buff"] = buff
        self.assertEqual(run(b).bomb, "exp")                          # no Grainbow hunting exception (PR 1)
