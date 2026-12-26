"""The inverted transmute hold and the per-floor hold bands
(docs/INVERTED_HOLD.md sections 4-6, coordinator and owner 2026-12-12).

Pure where possible: the band resolver, the bomb table rows, the legacy
chain's pick, the drone and Chain rows and the registry. The worker's press
gates are in tests/test_transmute_hold.py (InvertedPressTest).
"""
import unittest
from unittest import mock

from config import registry, strategies, validation
from features import bomb_policy as bp
from features.policy import autofire, facts, hold_bands
from features.policy import legacy_autofire as legacy
from features.policy import strategy as ps

from tests.test_policy_autofire import NOW, make, prestige, run, hand, belief


def cfg(hold="pulse", bands="", min_floor=0, hand_bomb="plenty"):
    return {"transmute_hold": hold, "transmute_hold_bands": bands, "transmute_hold_min_floor": min_floor,
            "transmute_hold_hand_bomb": hand_bomb}


def no_delve():
    """The deep order without the contract claim, so the value rows decide."""
    from tests.test_policy_autofire import EXP_DEEP
    return ps.Strategy(bombs=ps.Bombs(order=strategies.DEEP_BOMB_ORDER, park=(), exp=EXP_DEEP))


class BandParseTest(unittest.TestCase):
    def test_parse_sorts_highest_first(self):
        self.assertEqual(hold_bands.parse("1:inverted, 60:pulse"), ((60, "pulse"), (1, "inverted")))
        self.assertEqual(hold_bands.parse(""), ())
        self.assertEqual(hold_bands.parse(" 5:PULSE ,"), ((5, "pulse"),))

    def test_the_retired_long_mode_reads_as_pulse(self):
        """Owner 2026-12-26 removed the long hold. A saved "long" must not
        raise anywhere it can still be read: canon(), a band text, and the
        master switch all map it to pulse, so an older user_settings.json or
        a rollback keeps working instead of dropping the whole band."""
        self.assertNotIn("long", hold_bands.MODES)
        self.assertEqual(hold_bands.canon("long"), "pulse")
        self.assertEqual(hold_bands.canon(" LONG "), "pulse")
        self.assertEqual(hold_bands.parse("60:long,1:inverted"),
                         ((60, "pulse"), (1, "inverted")))
        self.assertEqual(hold_bands.effective({"transmute_hold": "long",
                                               "transmute_hold_min_floor": 60}),
                         ((60, "pulse"),))
        # and it is really gone as a mechanism, not just renamed
        self.assertNotIn("long", hold_bands.SLOT_BOMB)
        from features import transmute_hold as th
        self.assertNotIn("long", th.MODES)
        self.assertFalse(hasattr(th, "_long_hold_stop"))

    def test_parse_refuses_bad_bands(self):
        for bad in ("60:off", "0:pulse", "1000:pulse", "60:pulse,60:inverted", "60", "x:long", "1:sideways",
                    "-1:pulse"):
            with self.assertRaises(ValueError, msg=bad):
                hold_bands.parse(bad)
        with self.assertRaises(ValueError):
            hold_bands.parse(60)

    def test_validation_rule_uses_the_parser(self):
        rule = validation.rule_for(registry.by_key("TRANSMUTE_HOLD_BANDS"))
        rule("60:pulse,1:inverted", "floors.TRANSMUTE_HOLD_BANDS")
        rule("", "floors.TRANSMUTE_HOLD_BANDS")
        for bad in ("60:off", "1:pulse,1:pulse", 5):
            with self.assertRaises(ValueError):
                rule(bad, "floors.TRANSMUTE_HOLD_BANDS")


class BandResolveTest(unittest.TestCase):
    def test_highest_from_floor_at_or_below_wins(self):
        c = cfg(bands="60:pulse,1:inverted")
        self.assertEqual(hold_bands.hold_mode_for(2, True, c), "inverted")
        self.assertEqual(hold_bands.hold_mode_for(59, True, c), "inverted")
        self.assertEqual(hold_bands.hold_mode_for(60, True, c), "pulse")
        self.assertEqual(hold_bands.hold_mode_for(140, True, c), "pulse")
        c = cfg(bands="60:pulse,10:inverted")
        self.assertEqual(hold_bands.hold_mode_for(9, True, c), "off")      # below every band

    def test_the_master_switch_turns_every_band_off(self):
        self.assertEqual(hold_bands.hold_mode_for(2, True, cfg(hold="off", bands="1:inverted")), "off")
        # with bands set, the master value only means "on"
        self.assertEqual(hold_bands.hold_mode_for(2, True, cfg(hold="pulse", bands="1:inverted")), "inverted")

    def test_the_live_values_are_exactly_the_band_60_pulse(self):
        """Migration: TRANSMUTE_HOLD=long + MIN_FLOOR 60, no bands (live) ==
        "60:pulse" on every floor, read or guessed."""
        legacy_cfg, band_cfg = cfg(min_floor=60), cfg(bands="60:pulse")
        self.assertEqual(hold_bands.describe(hold_bands.effective(legacy_cfg)), "60:pulse")
        self.assertEqual(hold_bands.effective(legacy_cfg), hold_bands.effective(band_cfg))
        for floor in (None, 1, 2, 59, 60, 61, 65, 140, 999):
            for exact in (True, False):
                self.assertEqual(hold_bands.hold_mode_for(floor, exact, legacy_cfg),
                                 hold_bands.hold_mode_for(floor, exact, band_cfg), (floor, exact))
        self.assertEqual(hold_bands.hold_mode_for(59, True, legacy_cfg), "off")
        self.assertEqual(hold_bands.hold_mode_for(60, True, legacy_cfg), "pulse")
        # MIN_FLOOR 0 means any known floor: from floor 1
        self.assertEqual(hold_bands.describe(hold_bands.effective(cfg(min_floor=0))), "1:pulse")

    def test_a_guessed_floor_keeps_what_is_applied(self):
        """A guess resolves to a mode only where the bands give one mode on
        every floor; the callers then require that mode's slot bomb."""
        self.assertEqual(hold_bands.hold_mode_for(70, False, cfg(min_floor=60)), "off")
        self.assertEqual(hold_bands.hold_mode_for(None, False, cfg(bands="60:pulse,1:inverted")), "off")
        self.assertEqual(hold_bands.hold_mode_for(None, False, cfg(bands="1:inverted")), "inverted")
        self.assertEqual(hold_bands.hold_mode_for(None, False, cfg(min_floor=0)), "pulse")

    def test_malformed_bands_fail_closed(self):
        self.assertEqual(hold_bands.hold_mode_for(2, True, cfg(bands="2:nonsense")), "off")

    def test_inverted_hand(self):
        h = lambda pick, choice, plenty=500, transmuter=500, vein=500, forced=False: hold_bands.inverted_hand(
            pick, choice=choice, plenty=plenty, transmuter=transmuter, vein=vein, forced=forced)
        for pick in ("early", "plenty", "transmuter"):
            self.assertEqual(h(pick, "plenty"), "plenty")
            self.assertEqual(h(pick, "auto"), "plenty")
            self.assertEqual(h(pick, "veinmorph"), "veinmorph")
        self.assertIsNone(h("veinmorph", "plenty"))            # stays on auto-fire
        self.assertEqual(h("veinmorph", "auto"), "veinmorph")
        self.assertEqual(h("veinmorph", "veinmorph"), "veinmorph")
        self.assertIsNone(h("exp", "auto"))
        self.assertIsNone(h("plenty", "plenty", transmuter=0))
        self.assertIsNone(h("plenty", "plenty", plenty=0))
        self.assertIsNone(h("plenty", "veinmorph", vein=None))
        self.assertIsNone(h("veinmorph", "auto", vein=0))
        self.assertEqual(h("exp", "plenty", forced=True), "plenty")


INV = {"transmute_hold": "pulse", "transmute_hold_bands": "60:pulse,1:inverted"}


class TableInvertedTest(unittest.TestCase):
    """features/policy/autofire.py `_transmute_hold` / `hand` per band mode."""

    def test_inverted_resource_picks_put_the_transmuter_on_and_press_plenty(self):
        b = make(floor=30, applied="plenty", plenty=1200, transmuter=400, cfg=INV)
        self.assertEqual(run(b, no_delve())[0], "transmuter")
        bomb, why = run(b)
        self.assertEqual(bomb, "transmuter")
        self.assertIn("transmute+pulse", why)
        self.assertEqual(hand(b), ("transmuter", {"bomb": "plenty", "style": "press"}))
        # the Transmuter picked by the rows: the same answer, the rows' reason
        b = make(floor=30, applied="transmuter", plenty=300, transmuter=400, cfg=INV)
        self.assertEqual(hand(b), ("transmuter", {"bomb": "plenty", "style": "press"}))
        without = make(floor=30, applied="plenty", plenty=1200, transmuter=400)
        self.assertEqual(run(without)[0], "plenty")         # the same counts with the hold off

    def test_guard_7_substitute_runs_before_the_hold(self):
        """Audit B4, corrected by review follow-up N3: below EXP_MIN_FLOOR the
        rows pick Exp. Guard 7's own substitute (the owner's rule: the
        Veinmorpher when its row qualifies, else the resource bomb, here the
        prestige order's "early" category) is now computed *before* the
        inverted hold rows, so the hold puts the Transmuter in the slot and
        the hand presses the substitute, instead of the post-hold substitute
        overriding the hold (which lost the press)."""
        c = {**INV, "exp_min_floor": 60}
        b = make(floor=50, applied="exp", exp=2900, plenty=1500, transmuter=2000, cfg=c)
        f = facts.build(b, prestige())
        self.assertEqual(autofire._lower_rows(f)[0], "exp")         # the rows pick Exp
        bomb, why = autofire._below_the_exp_floor(f, "exp", "rows")
        self.assertEqual(bomb, "early")                              # guard 7's own substitute
        self.assertIn("guard 7 (Exp floor)", why)
        bomb, _why = run(b, prestige())
        self.assertEqual(bomb, "transmuter")
        self.assertEqual(hand(b, prestige()),
                         ("transmuter", {"bomb": "plenty", "style": "press"}))
        # the arbiter's path: judge returns the facts `hand` re-asks
        (bomb2, _why2), f2 = autofire.judge(b, prestige(), now=NOW)
        self.assertEqual(bomb2, "transmuter")
        self.assertEqual(autofire.hand(f2, bomb2), {"bomb": "plenty", "style": "press"})

    def test_long_band_unchanged(self):
        inv = {"transmute_hold": "pulse", "transmute_hold_bands": "50:pulse,1:inverted"}
        b = make(floor=55, plenty=300, transmuter=400, cfg=inv)
        self.assertEqual(hand(b), ("plenty", {"bomb": "transmuter", "style": "hold"}))
        legacy_b = make(floor=55, plenty=300, transmuter=400, cfg={"transmute_hold": "pulse",
                                                                    "transmute_hold_min_floor": 50})
        self.assertEqual(run(b), run(legacy_b))
        self.assertEqual(hand(legacy_b), ("plenty", {"bomb": "transmuter", "style": "hold"}))

    # Row 6 (the Veinmorpher's own answer on a preferred star floor) with no
    # resource bomb in excess: owner 2026-12-12 C2 (52de6b6) lets an excess
    # Plenty / Transmuter win over a below-excess Veinmorpher, so these
    # fixtures keep both stocks below the excess count (2000 - 100).
    VEIN_PICK = dict(floor=46, applied="plenty", veinmorph=1867, plenty=1500, transmuter=1400)

    def test_a_veinmorpher_pick_stays_with_hand_bomb_plenty(self):
        c = {**INV, "star_prefer": [[1, 8], [45, 50]], "excess": 2000, "excess_range": 100}
        b = make(**self.VEIN_PICK, cfg=c)
        bomb, _why = run(b, no_delve())
        self.assertEqual(bomb, "veinmorph")
        self.assertIsNone(autofire.hand(facts.build(b, no_delve(), now=NOW), bomb))

    def test_a_veinmorpher_pick_is_pressed_with_hand_bomb_veinmorph_or_auto(self):
        """Owner 2026-12-12 (scope change): the Veinmorpher may be the hand
        bomb. Its row's pick becomes the Transmuter in the slot and the
        Veinmorpher pressed."""
        for choice in ("veinmorph", "auto"):
            c = {**INV, "transmute_hold_hand_bomb": choice,
                 "star_prefer": [[1, 8], [45, 50]], "excess": 2000, "excess_range": 100}
            b = make(**self.VEIN_PICK, cfg=c)
            bomb, why = run(b, no_delve())
            self.assertEqual(bomb, "transmuter", choice)
            self.assertIn("veinmorph pressed", why)
            self.assertEqual(autofire.hand(facts.build(b, no_delve(), now=NOW), bomb),
                             {"bomb": "veinmorph", "style": "press"})
            # no Veinmorpher charges: the hold leaves the pick alone
            b = make(**dict(self.VEIN_PICK, veinmorph=0), cfg=c)
            self.assertNotEqual(hand(b, no_delve())[1], {"bomb": "veinmorph", "style": "press"})

    def test_c2_an_excess_resource_bomb_wins_over_the_veinmorpher_then_inverts(self):
        """Owner 2026-12-12 C2 (52de6b6): with Plenty in excess the rows pick
        Plenty, not the below-excess Veinmorpher; the inverted band then
        reshapes that resource pick: the Transmuter in the slot and Plenty
        pressed (auto), the Veinmorpher pressed only with HAND_BOMB veinmorph."""
        for choice, pressed in (("plenty", "plenty"), ("auto", "plenty"), ("veinmorph", "veinmorph")):
            c = {**INV, "transmute_hold_hand_bomb": choice,
                 "star_prefer": [[1, 8], [45, 50]], "excess": 2000, "excess_range": 100}
            b = make(**dict(self.VEIN_PICK, plenty=2900), cfg=c)
            bomb, why = run(b, no_delve())
            self.assertEqual(bomb, "transmuter", choice)
            self.assertIn("picked plenty", why)
            self.assertEqual(autofire.hand(facts.build(b, no_delve(), now=NOW), bomb),
                             {"bomb": pressed, "style": "press"}, choice)

    def test_resource_picks_with_hand_bomb_veinmorph_and_auto(self):
        b = make(floor=30, plenty=300, transmuter=400, veinmorph=500,
                 cfg={**INV, "transmute_hold_hand_bomb": "veinmorph"})
        self.assertEqual(hand(b), ("transmuter", {"bomb": "veinmorph", "style": "press"}))
        b = make(floor=30, plenty=300, transmuter=400, veinmorph=500,
                 cfg={**INV, "transmute_hold_hand_bomb": "auto"})
        self.assertEqual(hand(b), ("transmuter", {"bomb": "plenty", "style": "press"}))

    def test_hunting_guessed_floor_and_empty_stocks(self):
        b = make(floor=20, plenty=300, transmuter=400, cfg=INV)
        self.assertEqual(hand(b, rainbow())[1], None)                      # Grainbow hunting
        for choice in ("plenty", "veinmorph", "auto"):                     # no inverted hand at all
            b = make(floor=20, plenty=300, transmuter=400, veinmorph=900,
                     cfg={**INV, "transmute_hold_hand_bomb": choice})
            bomb, why = run(b, rainbow())
            self.assertNotIn("transmute hold", why, choice)
            self.assertIsNone(autofire.hand(facts.build(b, rainbow(), now=NOW), bomb), choice)
        # a guessed floor with two bands: the rule that picked keeps its bomb (guard 1)
        b = make(floor=30, exact=False, applied="plenty", plenty=300, transmuter=400, cfg=INV)
        self.assertEqual(hand(b), ("plenty", None))
        # one band on every floor and the Transmuter applied: kept with its hand
        one = {"transmute_hold": "inverted", "transmute_hold_bands": "1:inverted"}
        b = make(floor=30, exact=False, applied="transmuter", plenty=300, transmuter=400, cfg=one)
        self.assertEqual(hand(b), ("transmuter", {"bomb": "plenty", "style": "press"}))
        b = make(floor=30, exact=False, applied="plenty", plenty=300, transmuter=400, cfg=one)
        self.assertEqual(hand(b)[1], None)
        # Plenty empty: no hand, the normal rule
        b = make(floor=30, applied="transmuter", plenty=0, transmuter=400, cfg=INV)
        self.assertEqual(hand(b), ("transmuter", None))

    def test_buff_row_and_prestige_win_after_the_hold(self):
        b = make(floor=30, applied="plenty", plenty=300, transmuter=400, cfg=INV)
        bomb, _ = run(b, forced="transmuter", record=prestige_record())
        self.assertEqual(bomb, "transmuter")
        f = facts.build(b, prestige_record(), now=NOW, forced="transmuter")
        self.assertIsNone(autofire.hand(f, bomb))                       # the prestige's Transmuter
        self.assertEqual(run(b, prestige_record(), forced="mega")[0], "mega")

    def test_off_by_default(self):
        b = make(floor=2, applied="plenty", plenty=300, transmuter=400)
        self.assertEqual(hand(b)[1], None)
        self.assertEqual(registry.by_key("TRANSMUTE_HOLD").default, "off")
        self.assertEqual(registry.by_key("TRANSMUTE_HOLD_BANDS").default, "")


def rainbow():
    from tests.test_policy_autofire import rainbow as r
    return r()


def prestige_record():
    from tests.test_policy_autofire import prestige
    return prestige()


class LegacyParityTest(unittest.TestCase):
    """bomb_policy.transmute_hold_pick and the reverse-shadow chain give the
    table's answer for the same band mode."""

    def pick(self, want, mode="inverted", hand_bomb="plenty", vein=500, **kw):
        args = dict(on=True, hunting=False, exact=True, applied="plenty")
        args.update(kw)
        return bp.transmute_hold_pick(want, {"plenty": 900, "transmuter": 800}, mode=mode, vein=vein,
                                      hand_bomb=hand_bomb, **args)

    def test_inverted_pick(self):
        for want in ("early", "plenty"):
            got, why = self.pick(want)
            self.assertEqual(got, "transmuter")
            self.assertIn("transmute+pulse", why)
        self.assertEqual(self.pick("transmuter"), ("transmuter", ""))
        self.assertEqual(self.pick("veinmorph"), ("veinmorph", ""))
        self.assertEqual(self.pick("veinmorph", hand_bomb="auto")[0], "transmuter")
        self.assertEqual(self.pick("veinmorph", hand_bomb="veinmorph")[0], "transmuter")
        self.assertEqual(self.pick("veinmorph", hand_bomb="auto", vein=0), ("veinmorph", ""))
        self.assertEqual(self.pick("exp"), ("exp", ""))
        self.assertEqual(self.pick("plenty", hunting=True), ("plenty", ""))
        self.assertEqual(self.pick("plenty", exact=False), ("plenty", ""))       # guessed: slot not Transmuter
        self.assertEqual(self.pick("early", exact=False, applied="transmuter")[0], "transmuter")
        # long keeps its answer
        self.assertEqual(self.pick("transmuter", mode="pulse")[0], "plenty")

    def test_reverse_shadow_follows_the_band_mode(self):
        from tests.test_legacy_autofire import obs
        o = obs(floor=30, exact=30, applied="plenty", early={"plenty": 1200, "transmuter": 400}, exp=0,
                resource_min=None, hold_on=True, hold_mode="inverted")
        bomb, reasons = legacy.decide(o)
        self.assertEqual(bomb, "transmuter")
        self.assertTrue(any("transmute+pulse" in r for r in reasons), reasons)
        bomb, _ = legacy.decide(obs(floor=30, exact=30, applied="plenty", exp=0, resource_min=None,
                                    early={"plenty": 300, "transmuter": 400}, hold_on=True, hold_mode="pulse"))
        self.assertEqual(bomb, "plenty")

    def test_floors_mode_and_obs_go_through_the_resolver(self):
        from features import floors
        with mock.patch.object(floors.s, "TRANSMUTE_HOLD", "pulse", create=True), \
                mock.patch.object(floors.s, "TRANSMUTE_HOLD_BANDS", "60:pulse,1:inverted", create=True):
            self.assertEqual(floors.transmute_hold_mode(2), "inverted")
            self.assertEqual(floors.transmute_hold_mode(65), "pulse")
            self.assertEqual(floors.transmute_hold_mode(None), "off")
            self.assertTrue(floors.transmute_hold_here(2))
            self.assertFalse(floors.transmute_hold_here(None))
        with mock.patch.object(floors.s, "TRANSMUTE_HOLD", "pulse", create=True), \
                mock.patch.object(floors.s, "TRANSMUTE_HOLD_BANDS", "", create=True), \
                mock.patch.object(floors.s, "TRANSMUTE_HOLD_MIN_FLOOR", 60, create=True):
            self.assertEqual(floors.transmute_hold_mode(2), "off")
            self.assertEqual(floors.transmute_hold_mode(60), "pulse")


class _FloorsEnv:
    """floors settings and stocks for an inverted band on low floors."""

    def __init__(self, bands="60:pulse,1:inverted", hold="pulse", plenty=900, transmuter=800, vein=500,
                 hand_bomb="plenty", always=False, pressing=True):
        self.over = dict(bands=bands, hold=hold, plenty=plenty, transmuter=transmuter, vein=vein,
                         hand_bomb=hand_bomb, always=always, pressing=pressing)

    def __enter__(self):
        from features import floors
        o = self.over
        record = mock.Mock(activities=frozenset(),
                           chain=mock.Mock(always_running=o["always"], run_floor=55))
        self.patches = [mock.patch.object(floors.s, "DRONE_PAUSE_BELOW_FLOOR", 55, create=True),
                        mock.patch.object(floors.s, "TRANSMUTE_HOLD", o["hold"], create=True),
                        mock.patch.object(floors.s, "TRANSMUTE_HOLD_BANDS", o["bands"], create=True),
                        mock.patch.object(floors.s, "TRANSMUTE_HOLD_HAND_BOMB", o["hand_bomb"], create=True),
                        mock.patch.dict(floors._last_early, {"plenty": o["plenty"],
                                                             "transmuter": o["transmuter"]}),
                        mock.patch.object(floors, "_last_vein", o["vein"]),
                        mock.patch.object(floors.policy, "current", return_value=record),
                        mock.patch("features.transmute_hold.pressing_recently", return_value=o["pressing"])]
        for p in self.patches:
            p.start()
        return floors

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()


class InvertedHoldFactTest(unittest.TestCase):
    """docs/INVERTED_HOLD.md 6: on an inverted floor the hand bomb is the only
    clear, so the Chain and drone tables pause. `inverted_hold_here` is the
    fact they read; the old drones_wanted/chain_wanted mirrors of it are
    deleted (audit 2026-12-13, B6), and the table answers they reproduced are
    pinned in tests/test_policy_chain_drones.py."""

    def test_the_hold_needs_its_band_and_charges(self):
        with _FloorsEnv() as floors:
            self.assertTrue(floors.inverted_hold_here(2))
        with _FloorsEnv(hold="off") as floors:            # band off: the Transmuter rule
            self.assertFalse(floors.inverted_hold_here(2))
        with _FloorsEnv(bands="60:pulse") as floors:       # no inverted band on floor 2
            self.assertFalse(floors.inverted_hold_here(2))
        with _FloorsEnv(plenty=0) as floors:              # no hand bomb charges: nothing would clear
            self.assertFalse(floors.inverted_hold_here(2))
        with _FloorsEnv(bands="1:inverted") as floors:    # inverted all the way down
            self.assertTrue(floors.inverted_hold_here(65))
        with _FloorsEnv() as floors:                      # a guessed floor is never a hold
            self.assertFalse(floors.inverted_hold_here(None))

    def test_every_hand_bomb_choice_works_from_its_own_stock(self):
        with _FloorsEnv(hand_bomb="veinmorph", plenty=0) as floors:
            self.assertTrue(floors.inverted_hold_here(2))
        with _FloorsEnv(hand_bomb="auto", plenty=0) as floors:
            self.assertTrue(floors.inverted_hold_here(2))
        with _FloorsEnv(hand_bomb="veinmorph", vein=0) as floors:
            self.assertFalse(floors.inverted_hold_here(2))

    def test_no_pause_unless_the_worker_presses(self):
        """CodeRabbit F1 (PR #11): an idle or blocked worker means no hand
        clear, so the normal rules come back and something clears."""
        with _FloorsEnv(bands="1:inverted", pressing=False) as floors:
            self.assertFalse(floors.inverted_hold_here(2))
            self.assertEqual(floors.hold_fact(2), "off")
        with _FloorsEnv(bands="1:inverted", pressing=True) as floors:
            self.assertEqual(floors.hold_fact(2), "inverted")

    def test_the_worker_readiness_feeds_the_floor_rules(self):
        """Start-up without a deadlock, through the real accessor: the
        worker's ready mark makes the hold fact read inverted."""
        from features import transmute_hold as th
        saved = th._ready_ts
        self.addCleanup(setattr, th, "_ready_ts", saved)
        from features import floors as fl
        with mock.patch.object(fl.s, "TRANSMUTE_HOLD", "pulse", create=True), \
                mock.patch.object(fl.s, "TRANSMUTE_HOLD_BANDS", "1:inverted", create=True), \
                mock.patch.object(fl.s, "TRANSMUTE_HOLD_HAND_BOMB", "plenty", create=True), \
                mock.patch.object(fl.s, "DRONE_PAUSE_BELOW_FLOOR", 55, create=True), \
                mock.patch.dict(fl._last_early, {"plenty": 900, "transmuter": 800}), \
                mock.patch.object(fl.policy, "current", return_value=mock.Mock(
                    activities=frozenset(), chain=mock.Mock(always_running=False))):
            th._ready_ts = 0.0
            self.assertEqual(fl.hold_fact(2), "off")                              # worker idle
            th._mark_ready()
            self.assertEqual(fl.hold_fact(2), "inverted")                         # worker ready
            th._ready_ts -= 60.0
            self.assertEqual(fl.hold_fact(2), "off")                              # gone stale

    def test_the_chain_look_is_recorded(self):
        from features import floors
        saved = floors._chain_look
        self.addCleanup(setattr, floors, "_chain_look", saved)
        floors._chain_look = None
        self.assertFalse(floors.chain_paused())
        floors.note_chain_look("paused")
        self.assertTrue(floors.chain_paused())
        floors.note_chain_look(None)                       # unreadable: keeps the last look
        self.assertTrue(floors.chain_paused())
        floors.note_chain_look("running")
        self.assertFalse(floors.chain_paused())

    def test_the_prestige_forced_bomb_keeps_the_normal_rules(self):
        """Coordinator 2026-12-12: while the prestige's forced bomb decides,
        the inverted band does not apply to drones or Chain, so something
        always clears (the table names no hand then)."""
        with _FloorsEnv(bands="1:inverted") as floors:
            self.assertFalse(floors.inverted_hold_here(2, forced="transmuter"))
            self.assertEqual(floors.hold_fact(2, forced="transmuter"), "off")
            self.assertTrue(floors.inverted_hold_here(2))
            self.assertEqual(floors.hold_fact(2), "inverted")


class TableAgreementTest(unittest.TestCase):
    """Merge onto saturn-autoplay (#6 Chain / drone tables): the floor check
    actuates the tables with floors.hold_fact, and the worker's Chain pause
    and drone gate ask floors.hold_table_wants, the same tables with the same
    fact, so the #6 actuator never undoes the hold's pause. hold_fact is
    "inverted" only while the hold presses or is ready."""

    def wants(self, floor, **env):
        with _FloorsEnv(**env) as floors, \
                mock.patch.object(floors, "grainbow_hunting", return_value=False), \
                mock.patch.object(floors.policy, "current", return_value={"drones": {"pause_below_floor": 55}}):
            return floors.hold_fact(floor), floors.hold_table_wants(floor)

    def test_pressing_pauses_chain_and_drones(self):
        self.assertEqual(self.wants(2), ("inverted", ("paused", "paused")))

    def test_a_blocked_worker_gives_the_normal_rules(self):
        hold, (chain, right) = self.wants(2, pressing=False)
        self.assertEqual((hold, right), ("off", "running"))   # the no-damage Transmuter: drones on
        self.assertNotEqual(chain, "paused")

    def test_a_crit_floor_keeps_the_chain_running(self):
        hold, (chain, _right) = self.wants(50, bands="1:inverted")
        self.assertEqual((hold, chain), ("inverted", "running"))

    def test_drones_from_the_pause_floor_run(self):
        hold, (_chain, right) = self.wants(60, bands="1:inverted")
        self.assertEqual((hold, right), ("inverted", "running"))

    def test_the_worker_asks_the_tables_not_the_legacy_rules(self):
        import inspect
        from features import transmute_hold as th
        src = inspect.getsource(th)
        self.assertEqual(src.count("floors.hold_table_wants("), 3)   # readiness precheck, setup, drone gate

    def test_assume_ready_answers_as_if_pressing(self):
        """The worker's readiness precheck (review, PR #12): as if ready, the
        hold reads "inverted" and the Chain table pauses the Chain, except on
        a crit floor; without assume_ready a not-ready worker reads "off"."""
        with _FloorsEnv(pressing=False, bands="1:inverted") as floors, \
                mock.patch.object(floors, "grainbow_hunting", return_value=False), \
                mock.patch.object(floors.policy, "current", return_value={"drones": {"pause_below_floor": 55}}):
            self.assertEqual(floors.hold_fact(2), "off")
            self.assertEqual(floors.hold_fact(2, assume_ready=True), "inverted")
            self.assertEqual(floors.hold_table_wants(2, assume_ready=True)[0], "paused")
            self.assertEqual(floors.hold_table_wants(50, assume_ready=True)[0], "running")   # crit floor
            self.assertNotEqual(floors.hold_table_wants(2)[0], "paused")


class ArbiterChainTest(unittest.TestCase):
    """The arbiter's (shadow) Chain row follows the decision's pressed hand."""

    def beliefs(self, **kwargs):
        """Beliefs whose strategy row carries the Chain run floor (the tables
        read `chain.run_floor`, not a cfg key: the old `chain_floor` entry is
        gone with the reverse shadow, audit B6)."""
        from features.beliefs import Belief
        from tests.test_arbiter import make as amake
        b = amake(**kwargs)
        record = dict(b["strategy"].value)
        record["chain"] = {**(record.get("chain") or {}), "run_floor": 20}
        b["strategy"] = Belief(record, "test", None)
        return b

    def test_pressed_hand_pauses_chain(self):
        from features import arbiter
        from tests.test_arbiter import run as arun
        inv = {"transmute_hold": "pulse", "transmute_hold_bands": "1:inverted"}
        d = arun(self.beliefs(floor=30, applied="plenty", plenty=300, transmuter=400, cfg=inv,
                              wf={"auto_prestige": False}))
        self.assertEqual(d.hand, {"bomb": "plenty", "style": "press"}, d.because)
        self.assertEqual(d.chain, "paused", d.because)
        d = arun(self.beliefs(floor=30, applied="plenty", plenty=300, transmuter=400,
                              cfg={"transmute_hold": "pulse"}, wf={"auto_prestige": False}))
        self.assertEqual(d.hand, {"bomb": "transmuter", "style": "hold"})
        self.assertEqual(d.chain, "running")


class ArbiterPrecedenceTest(unittest.TestCase):
    """The arbiter's shadow Chain row: the inverted pause beats the deferred
    no-upgrades challenge; the prestige's forced bomb keeps the normal row."""

    def beliefs(self, always=False):
        from features.beliefs import Belief
        from tests.test_arbiter import make as amake
        inv = {"transmute_hold": "pulse", "transmute_hold_bands": "1:inverted"}
        b = amake(floor=30, applied="plenty", plenty=300, transmuter=400, cfg=inv, wf={"auto_prestige": False})
        record = dict(b["strategy"].value)
        record["chain"] = {**(record.get("chain") or {}), "always_running": always, "run_floor": 20}
        b["strategy"] = Belief(record, "test", None)
        return b

    def test_the_challenge_loses(self):
        from tests.test_arbiter import run as arun
        d = arun(self.beliefs(always=True))
        self.assertEqual(d.hand, {"bomb": "plenty", "style": "press"}, d.because)
        self.assertEqual(d.chain, "paused", d.because)

    def test_a_forced_prestige_bomb_keeps_the_normal_chain(self):
        from features import arbiter
        from features.beliefs import Belief
        from tests.test_arbiter import NOW as ANOW
        b = self.beliefs()
        b["forced"] = Belief("transmuter", "workflow step (forced bomb)", ANOW, True)
        d = arbiter.decide(b, ANOW)
        self.assertEqual(d.bomb, "transmuter", d.because)
        self.assertIsNone(d.hand)
        self.assertEqual(d.chain, "running", d.because)                  # floor 30 >= run floor 20


class RegistryTest(unittest.TestCase):
    def test_keys_live_and_choices(self):
        for key in ("TRANSMUTE_HOLD_BANDS", "TRANSMUTE_HOLD_HAND_BOMB", "TRANSMUTE_HOLD_HAND_EVERY_MS",
                    "TRANSMUTE_HOLD_HAND_PRESS_MS", "TRANSMUTE_HOLD", "TRANSMUTE_HOLD_HAND_TIMING",
                    "TRANSMUTE_HOLD_PHASE_OFFSET_MS", "TRANSMUTE_HOLD_PHASE_LATENCY_MS",
                    "GAME_SPEED"):
            setting = registry.by_key(key)
            self.assertEqual(setting.section, "transmute_hold", key)
            self.assertIn(key, registry.LIVE_KEYS)
            self.assertFalse(setting.restart_required)
        self.assertEqual(registry.by_key("TRANSMUTE_HOLD").choices,
                         ("off", "pulse", "alternate", "transmute+pulse"))
        self.assertEqual(registry.by_key("TRANSMUTE_HOLD_HAND_BOMB").choices, ("auto", "plenty", "veinmorph"))
        self.assertEqual(registry.by_key("TRANSMUTE_HOLD_HAND_BOMB").default, "plenty")
        every = registry.by_key("TRANSMUTE_HOLD_HAND_EVERY_MS")
        self.assertEqual((every.min, every.max, every.default), (300, 60000, 1200))
        timing = registry.by_key("TRANSMUTE_HOLD_HAND_TIMING")
        # docs/INVERTED_HOLD.md 12: phase added, the default stays mark
        self.assertEqual((timing.choices, timing.default), (("mark", "interval", "phase"), "mark"))
        offset = registry.by_key("TRANSMUTE_HOLD_PHASE_OFFSET_MS")
        self.assertEqual((offset.min, offset.max, offset.default), (0, 1500, 60))
        latency = registry.by_key("TRANSMUTE_HOLD_PHASE_LATENCY_MS")
        self.assertEqual((latency.min, latency.max, latency.default), (0, 2000, 235))
        speed = registry.by_key("GAME_SPEED")   # owner 2026-12-16: replaced the fixed tick length
        self.assertEqual((speed.min, speed.max, speed.default, speed.kind), (1.0, 10.0, 2.08, "float"))
        self.assertIsNone(registry.by_key("TRANSMUTE_HOLD_PHASE_PERIOD_MS"))
        self.assertIn("fallback", every.hint)
        press = registry.by_key("TRANSMUTE_HOLD_HAND_PRESS_MS")
        self.assertEqual((press.min, press.max, press.default), (0, 3000, 100))   # 0 = the minimum effective press
        self.assertIn('only means "on"', registry.by_key("TRANSMUTE_HOLD").hint)
        self.assertIn("deprecated", registry.by_key("TRANSMUTE_HOLD_MIN_FLOOR").hint)
        self.assertEqual(registry.field(registry.by_key("TRANSMUTE_HOLD_BANDS"))["kind"], "text")

    def test_phase_timing_fields_reach_the_dashboard_form(self):
        """docs/INVERTED_HOLD.md 12 / AGENTS.md: the phase choice and its two
        keys are in the schema the settings form is built from, live, with
        their hint, unit and range."""
        from flask import Flask
        from web.config_api import config_bp
        app = Flask(__name__)
        app.register_blueprint(config_bp)
        schema = app.test_client().get("/api/config/schema").get_json()["transmute_hold"]
        fields = {f["key"]: f for f in schema["fields"]}
        self.assertEqual(fields["TRANSMUTE_HOLD_HAND_TIMING"]["choices"], ["mark", "interval", "phase"])
        self.assertIn("timer bar", fields["TRANSMUTE_HOLD_HAND_TIMING"]["hint"])
        for key, lo, hi in (("TRANSMUTE_HOLD_PHASE_OFFSET_MS", 0, 1500), ("TRANSMUTE_HOLD_PHASE_LATENCY_MS", 0, 2000),
                            ("GAME_SPEED", 1.0, 10.0)):
            f = fields[key]
            self.assertEqual((f["min"], f["max"], f["unit"]), (lo, hi, "x" if key == "GAME_SPEED" else "ms"), key)
            self.assertFalse(f["restart_required"], key)
            self.assertIn("timing phase", f["hint"], key)




class HandPressFormTest(unittest.TestCase):
    """The hand press goes out as the tapper's press (docs/DEVELOPMENT_NOTES.md
    "How to click"): a zero-distance `input swipe x y x y <ms>`, never a
    plain `input tap`."""

    def _press(self, ms):
        from core import tapper
        from features import transmute_hold as th
        calls = []
        with mock.patch.object(tapper, "adb", side_effect=lambda *a: calls.append(a)), \
                mock.patch.object(tapper, "_input_sink", None), \
                mock.patch.object(tapper, "_last_active_input_ts", 0.0):
            out = th._default_io()["ptap"](th.FIRE[0], th.FIRE[1], 1e12, ms)
        return th, out, calls

    def test_the_hand_press_is_a_zero_distance_swipe_of_the_press_ms(self):
        th, out, calls = self._press(100)
        self.assertEqual(out, "tapped")
        self.assertEqual(len(calls), 1)
        shell, inp, kind, x1, y1, x2, y2, ms = calls[0]
        self.assertEqual((shell, inp, kind), ("shell", "input", "swipe"))
        self.assertEqual((x1, y1), (x2, y2))                 # zero distance
        self.assertLessEqual(abs(int(x1) - th.FIRE[0]), 3)  # passive jitter
        self.assertLessEqual(abs(int(y1) - th.FIRE[1]), 3)
        self.assertEqual(ms, "100")

    def test_the_duration_follows_the_setting_unvaried(self):
        th, out, calls = self._press(250)
        self.assertEqual(calls[0][-1], "250")

    def test_never_a_plain_tap(self):
        th, out, calls = self._press(100)
        self.assertNotIn("tap", calls[0][:3])


class RetiredModeUpgradeTest(unittest.TestCase):
    """A saved TRANSMUTE_HOLD must survive the removal of the "long" mode.

    Validation knows only the current choices, and salvage_user_settings drops
    a key whose value does not validate - so an unrewritten "long" would fall
    back to the registered default "off" and silently turn the hold off until
    the owner reselected a mode. normalize_user_settings rewrites it first.
    """

    def test_a_saved_long_master_switch_becomes_pulse(self):
        from config import user_overrides
        out = user_overrides.normalize_user_settings(
            {"transmute_hold": {"TRANSMUTE_HOLD": "long"}})
        self.assertEqual(out["transmute_hold"]["TRANSMUTE_HOLD"], "pulse")

    def test_the_rewritten_value_passes_choice_validation(self):
        from config import user_overrides
        setting = registry.by_key("TRANSMUTE_HOLD")
        for saved, expected in (("long", "pulse"), ("LONG", "pulse"),
                                ("inverted", "transmute+pulse"),
                                ("transmute+pulse", "transmute+pulse"),
                                ("off", "off"), ("pulse", "pulse")):
            out = user_overrides.normalize_user_settings(
                {"transmute_hold": {"TRANSMUTE_HOLD": saved}})
            value = out["transmute_hold"]["TRANSMUTE_HOLD"]
            self.assertEqual(value, expected, saved)
            self.assertIn(value, setting.choices, saved)
            # and it really survives the salvage step, rather than being dropped
            kept = user_overrides.salvage_user_settings(out)
            self.assertEqual(kept["transmute_hold"]["TRANSMUTE_HOLD"], expected, saved)

    def test_an_unknown_mode_is_still_reported_and_dropped(self):
        """The rewrite must not turn into "accept anything": a value that is
        neither a current mode nor a retired one still fails validation, and
        salvage still drops just that key and records why."""
        from config import user_overrides
        with self.assertRaises(ValueError):
            user_overrides.normalize_user_settings(
                {"transmute_hold": {"TRANSMUTE_HOLD": "nonsense"}})
        kept = user_overrides.salvage_user_settings(
            {"transmute_hold": {"TRANSMUTE_HOLD": "nonsense",
                                "TRANSMUTE_HOLD_CLICKS": 4}})
        self.assertNotIn("TRANSMUTE_HOLD", kept.get("transmute_hold", {}))
        self.assertEqual(kept["transmute_hold"]["TRANSMUTE_HOLD_CLICKS"], 4)
        self.assertIn("transmute_hold.TRANSMUTE_HOLD",
                      user_overrides.dropped_settings())


if __name__ == "__main__":
    unittest.main()
