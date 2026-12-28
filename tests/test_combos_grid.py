"""Grid test: the old auto-fire, hold and suit tables against the combo rows.

`docs/COMBO_ROWS_PLAN.md` PR 2: every preset, every floor, every situation,
an exact and a guessed floor, with the repo defaults and with today's live
bomb and hold keys (a fixture, not the real user file). Differences are only
the expected ones, each a named predicate below that must occur at least
once. Pure functions only: no settings store, no ADB, no game.
"""
import copy
import dataclasses
import unittest
from unittest import mock

import config.settings as s
from config import strategies
from features.policy import autofire, combos
from features.policy import combo_diffs
from features.policy import combos_legacy as cl
from features.policy import drones as pd
from features.policy import facts as pf

NOW = cl.NOW
LAST_FLOOR = 102

# The live export has 12 vein researches, so STAR_MAX_FLOOR is 78 (the cap
# the plan's leveling rows assume: Plenty from 79, Mega from 90). It is
# account state, not a bomb or hold key; both grid fixtures carry it.
ACCOUNT = {"STAR_MAX_FLOOR": 78}

# Today's live bomb and hold keys (a small fixture; the real file is not in git).
LIVE = {
    "TRANSMUTE_HOLD": "pulse",
    "TRANSMUTE_HOLD_BANDS": "1:pulse",
    "TRANSMUTE_HOLD_MIN_FLOOR": 60,
    "TRANSMUTE_HOLD_FORCE": "off",
    "TRANSMUTE_HOLD_HAND_BOMB": "auto",
    "TRANSMUTE_HOLD_CLICKS": 4,
    "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR": 43,
    "BOMB_DESTRUCT_ON": True,
    "BOMB_DESTRUCT_FLOOR": 90,
    "PLENTY_FIRST": "on",
    "DEEP_RESOURCE_BOMBS": "plenty",
    "EXP_MIN_FLOOR": 22,
    "STAR_EXP_MIN_FLOOR": 0,
    "VEINMORPH_MIN_FLOOR": 1,
    "EXP_BUFF_AUTOFIRE": False,
}

STORE_LIVE = {
    "active": "deep",
    "overrides": {
        "pets": {"drones.protocol": "off"},
        "prestige": {"drones.switching": False},
        "deep": {"drones.pause_below_floor": 62, "drones.protocol": "el_bear_void"},
    },
}

STORE_LIVE_STARS_BARS = {
    "active": "deep",
    "overrides": {
        "pets": {"drones.protocol": "off"},
        "prestige": {"drones.switching": False},
        "deep": {"drones.pause_below_floor": 62, "drones.protocol": "stars_bars"},
    },
}

STOCK_LIVE = {name: 25000 for name in
              ("exp", "plenty", "transmuter", "veinmorph", "mega", "infinity")}

PRESETS = ("deep", "prestige", "pets", "happybot", "platinize", "leveling")
STAR_SITUATIONS = ("star_park", "star_follow_on", "star_follow_way")
TARGET_SITUATIONS = ("target_ore", "target_veins")
SITUATIONS = ("climb",) + STAR_SITUATIONS + TARGET_SITUATIONS + ("hold",)

FIXTURES = (
    ("repo defaults", {**ACCOUNT}, {}),
    ("live el_bear_void", {**ACCOUNT, **LIVE}, STORE_LIVE),
    ("live stars_bars", {**ACCOUNT, **LIVE}, STORE_LIVE_STARS_BARS),
    ("live stocks 25000 excess 10000",
     {**ACCOUNT, **LIVE, "BOMB_EXCESS": 10000}, STORE_LIVE, STOCK_LIVE),
)


def _star_target(floor):
    """A different valid star floor for the on-the-way situation."""
    return 25 if floor != 25 else 26


def _kwargs(situation, floor):
    if situation == "climb":
        return {}
    if situation == "star_park":
        return {"star": True}
    if situation == "star_follow_on":
        return {"star": True, "final": True}
    if situation == "star_follow_way":
        # The legacy star flag is only published after a successful move
        # (_sync_legacy), so while the move is on the way the old table sees
        # the climb/delve row; the new claim is star_follow to another floor.
        return {"star": False, "final": True}
    if situation == "target_ore":
        return {"target_ore": True}
    if situation == "target_veins":
        return {"target_veins": True}
    if situation == "hold":
        return {"star": True, "final": True}
    if situation == "star_target_veins":
        return {"star": True, "target_veins": True}
    if situation == "star_target_ore":
        return {"star": True, "target_ore": True}
    raise ValueError(situation)


def _claim(situation, floor):
    if situation == "climb":
        return {"activity": "climb"}
    if situation == "star_park":
        return {"activity": "star_park", "floor": floor}
    if situation == "star_follow_on":
        return {"activity": "star_follow", "floor": floor}
    if situation == "star_follow_way":
        return {"activity": "star_follow", "floor": _star_target(floor)}
    if situation in TARGET_SITUATIONS:
        return {"activity": "target_farm", "floor": floor}
    if situation == "hold":
        return {"activity": "hold", "floor": "hold"}
    if situation == "star_target_veins":
        return {"activity": "star_park", "floor": floor}
    if situation == "star_target_ore":
        return {"activity": "star_park", "floor": floor}
    raise ValueError(situation)


def _beliefs(floor, cfg, counts, *, sit, exact, applied="plenty"):
    kw = _kwargs(sit, floor)
    b = cl._beliefs(
        floor, cfg, counts,
        applied=applied, exact=exact,
        star=bool(kw.get("star")),
        target_veins=bool(kw.get("target_veins")),
        target_ore=bool(kw.get("target_ore")),
    )
    b["parked_final"] = cl._belief(bool(kw.get("final")))
    if kw.get("parked") is not None:
        b["parked_floor"] = cl._belief(kw["parked"])
    if not exact:
        b["floor_guess"] = cl._belief(floor)
    return b


def _suit_record(record):
    """The old suit table with switching treated as on (the replay rule)."""
    return dataclasses.replace(
        record, drones=dataclasses.replace(record.drones, switching=True))


def _old_decision(record, suit_record, settings, cfg, counts, floor, sit, exact):
    b = _beliefs(floor, cfg, counts, sit=sit, exact=exact)
    bomb, _why = autofire.table(b, record, now=NOW)
    b2 = _beliefs(floor, cfg, counts, sit=sit, exact=exact, applied=bomb)
    f = pf.build(b2, suit_record, now=NOW)
    suits, _urgent, _why = pd.suit(f)
    hand = autofire.hand(f, bomb)
    pulse = bool(hand and hand.get("bomb") == "transmuter")
    clicks = 0
    if pulse:
        configured = cl._setting(settings, "TRANSMUTE_HOLD_CLICKS")
        start = cl._setting(settings, "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR")
        if configured and floor >= int(start or 0):
            clicks = int(configured)
    return {
        "activity": f.activity,
        "auto": bomb,
        "pulse": pulse,
        "clicks": clicks,
        "drones": tuple(suits) if suits is not None else None,
    }


def _new_decision(record, rows, cfg, counts, floor, sit, exact, claim_sit=None):
    b = _beliefs(floor, cfg, counts, sit=sit, exact=exact)
    f = pf.build(b, record, now=NOW)
    ans = combos.decide(f, _claim(claim_sit or sit, floor), rows)
    return ans


def _new_values(ans, applied="plenty"):
    return {
        "auto": ans.auto if ans.auto is not None else applied,
        "pulse": bool(ans.pulse),
        "clicks": int(ans.extra.get("clicks") or 0),
        "drones": tuple(ans.drones) if ans.drones is not None else None,
        "raw_auto": ans.auto,
        "backup": bool(ans.backup),
    }


def _scenario_runs(record, cfg):
    floors = list(range(1, LAST_FLOOR + 1))
    star_floors = [f for f in floors if f >= 19]
    holds = sorted({int(cfg.get("deep_hold_floor") or 0),
                    int(cfg.get("climb_floor") or 0)} - {0})
    for sit in SITUATIONS:
        if sit in STAR_SITUATIONS:
            if not ({"star_park", "star_follow"} & set(record.activities)):
                continue
            for floor in star_floors:
                if sit == "star_follow_on" and floor in holds:
                    continue     # the old facts call the hold floor a hold
                yield sit, floor
        elif sit in TARGET_SITUATIONS:
            if "target_farm" not in record.activities:
                continue
            for floor in floors:
                yield sit, floor
        elif sit == "hold":
            if "hold" not in record.activities:
                continue
            for floor in holds:
                yield sit, floor
        else:
            for floor in floors:
                yield sit, floor


def _guessed_mutants(ctx, old, new, report):
    """Mutate a guessed-floor answer and require the classifier to report it."""
    if ctx.get("exact"):
        return
    resolved, _suits = combo_diffs._resolved(ctx)
    forbidden = {new.get("raw_auto"), new.get("auto")}
    if isinstance(resolved, str):
        forbidden.add(resolved)
    wrong = next(value for value in
                 ("founders", "exp", "transmuter", "veinmorph",
                  "plenty", "mega", "infinity")
                 if value not in forbidden)
    mutant = {**new, "auto": wrong, "raw_auto": wrong}
    report["auto"] += 1
    left, hits, covered = combo_diffs.classify(ctx, old, mutant, {"auto"})
    if "auto" not in left:
        report["failures"].append(
            ("auto", ctx.get("label"), ctx.get("preset"), ctx.get("situation"),
             ctx.get("floor"), wrong, left, hits, covered))
    row_obj = ctx.get("row_obj")
    if isinstance(row_obj, dict):
        values = combo_diffs.part_values(row_obj, "pulse")
        expected = (combo_diffs.same(values)
                    and all(value == "transmuter" for value in values))
        mutant = {**new, "pulse": not expected}
        report["pulse"] += 1
        left, hits, covered = combo_diffs.classify(ctx, old, mutant, {"pulse"})
        if "pulse" not in left:
            report["failures"].append(
                ("pulse", ctx.get("label"), ctx.get("preset"),
                 ctx.get("situation"), ctx.get("floor"), not expected,
                 left, hits, covered))


def _run_grid(fixture, mutants=None):
    label, settings, store = fixture[:3]
    counts = fixture[3] if len(fixture) > 3 else cl.probe_counts(settings)
    found = []
    hits = {}
    happybot_guessed = 0
    target_vein_star = 0

    def check(preset, record, suit_record, rows, cfg, sit, floor, exact,
              claim_sit=None):
        nonlocal happybot_guessed, target_vein_star
        old = _old_decision(record, suit_record, settings, cfg, counts,
                            floor, sit, exact)
        ans = _new_decision(record, rows, cfg, counts, floor, sit, exact,
                            claim_sit=claim_sit)
        new = _new_values(ans)
        pairs = {
            "auto": (old["auto"], new["auto"]),
            "pulse": (old["pulse"], new["pulse"]),
            "clicks": (old["clicks"], new["clicks"]),
            "drones": (old["drones"], new["drones"]),
        }
        diffs = {key for key, (a, b) in pairs.items() if a != b}
        ctx = {
            "label": label, "preset": preset, "situation": sit, "floor": floor,
            "exact": exact, "claim_activity": _claim(claim_sit or sit, floor)["activity"],
            "row": ans.row,
            "row_obj": rows[ans.row],
            "counts": counts, "cfg": cfg, "applied": "plenty",
            "applied_exact": True, "backup": bool(ans.backup),
        }
        if mutants is not None:
            _guessed_mutants(ctx, old, new, mutants)
        if not diffs:
            return
        left, fired, covered = combo_diffs.classify(ctx, old, new, diffs)
        for name in fired:
            hits.setdefault(name, []).append((label, preset, sit, floor, exact))
        if left:
            found.append((label, preset, sit, floor, exact,
                          {k: pairs[k] for k in sorted(left)}, old["activity"],
                          ans.row))
        if "guessed" in fired:
            if (preset == "happybot" and not exact and old["auto"] == "exp"
                    and new["raw_auto"] is None):
                happybot_guessed += 1
        if "target_star" in fired and sit == "star_target_veins":
            target_vein_star += 1

    for preset in PRESETS:
        record = cl._record(store, preset)
        suit_record = _suit_record(record)
        rows = cl.rows_from_legacy(settings, store, preset)
        base_cfg = {**cl.legacy_cfg(settings), "vein_excess": False}

        for sit, floor in _scenario_runs(record, base_cfg):
            for exact in (True, False):
                cfg = dict(base_cfg)
                if not exact:
                    # Happy-Bot's Exp on a guessed floor reads the run's deepest floor.
                    cfg["deepest_floor"] = floor
                check(preset, record, suit_record, rows, cfg, sit, floor, exact)

        if "target_farm" in record.activities:
            for sit in ("star_target_veins", "star_target_ore"):
                for floor in range(19, LAST_FLOOR + 1):
                    cfg = dict(base_cfg)
                    check(preset, record, suit_record, rows, cfg, sit, floor, True)

        if "vein_spend" in record.activities:
            cfg = {**base_cfg, "vein_excess": True}
            for floor in range(1, LAST_FLOOR + 1):
                check(preset, record, suit_record, rows, cfg, "climb", floor, True,
                      claim_sit="climb")

    return found, hits, happybot_guessed, target_vein_star


class RowsFromLegacyTest(unittest.TestCase):
    def test_legacy_cfg_matches_config_belief(self):
        from features import beliefs, econ, floors
        settings = {**ACCOUNT, **LIVE}
        expected = cl.legacy_cfg(settings)
        values = {name: cl._setting(settings, name)
                  for name in cl.SETTING_NAMES}
        patches = [
            mock.patch.multiple(s, **values),
            mock.patch.object(floors, "destruct_floor",
                              return_value=expected["destruct_floor"]),
            mock.patch.object(floors, "deep_floor",
                              return_value=expected["deep_floor"]),
            mock.patch.object(floors, "star_max_floor",
                              return_value=expected["star_max_floor"]),
            mock.patch.object(floors, "chase_maxed", return_value=False),
            mock.patch.object(floors, "vein_prefer", return_value=None),
            mock.patch.object(floors, "star_prefer",
                              return_value=("auto", "probe")),
            mock.patch.object(floors, "vein_excess_peek", return_value=False),
            mock.patch.object(floors, "deep_hold_floor",
                              return_value=expected["deep_hold_floor"]),
            mock.patch.object(floors, "climb_floor",
                              return_value=expected["climb_floor"]),
            mock.patch.object(floors, "vein_yield", return_value=False),
            mock.patch.object(econ, "exp_gain_ready", return_value=True),
            mock.patch.object(econ, "exp_gain_level", return_value=999),
            mock.patch.object(econ, "released", return_value=True),
        ]
        with patches[0]:
            for patch in patches[1:]:
                patch.start()
            try:
                actual = beliefs.config_belief().value
            finally:
                for patch in reversed(patches[1:]):
                    patch.stop()
        self.assertEqual(set(actual), set(expected))
        for key in expected:
            self.assertEqual(actual[key], expected[key], key)

    def test_rows_from_cfg_with_the_same_cfg_matches_rows_from_legacy(self):
        settings = {**ACCOUNT, **LIVE}
        cfg = cl.legacy_cfg(settings)
        self.assertEqual(
            cl.rows_from_cfg(cfg, STORE_LIVE, "deep", settings=settings),
            cl.rows_from_legacy(settings, STORE_LIVE, "deep"))

    def test_repo_defaults_match_the_committed_rows_except_pulse(self):
        # The committed rows click from floor 43 (owner 2026-12-28); the old
        # settings' own default is no clicks.
        clicks = {"TRANSMUTE_HOLD_CLICKS": 4, "TRANSMUTE_HOLD_CLICKS_MIN_FLOOR": 43}
        for preset in PRESETS:
            got = cl.rows_from_legacy(clicks, {}, preset)
            expected = strategies.COMBO_ROWS[preset]
            for row in combos.ROWS:
                # The committed rows name no clicks of their own: the card's
                # defaults supply them (owner 2026-12-28), and those are the
                # same 4 from floor 43 the old settings above hold.
                a, b = got[row], combos.with_defaults(expected[row])
                self.assertEqual(set(a), set(b), (preset, row))
                diff = {k for k in a if a[k] != b[k]}
                self.assertLessEqual(diff, {"pulse"}, (preset, row, diff))
                self.assertEqual(a["pulse"], "off", (preset, row))
                self.assertEqual(b["pulse"], "transmuter", (preset, row))
                for key in ("auto", "extra", "drones", "steps"):
                    self.assertEqual(a[key], b[key], (preset, row, key))

    def test_live_fixture_carries_the_old_controls(self):
        rows = cl.rows_from_legacy({**ACCOUNT, **LIVE}, STORE_LIVE, "deep")
        self.assertEqual(rows["other"]["pulse"], "transmuter")
        self.assertEqual(rows["other"]["extra"], {"clicks": 0})
        self.assertIn({"from": 43, "extra": {"clicks": 4}}, rows["other"]["steps"])
        self.assertEqual(rows["target_veins"]["auto"], "veinmorph")
        deep = cl.rows_from_legacy({**ACCOUNT, **LIVE}, STORE_LIVE_STARS_BARS, "deep")
        self.assertNotEqual(rows["other"]["drones"], deep["other"]["drones"])

        leveling = cl.rows_from_legacy({**ACCOUNT, **LIVE}, STORE_LIVE, "leveling")
        steps = {step["from"]: step for step in leveling["other"]["steps"]}
        self.assertEqual(steps[79]["auto"], "plenty")
        self.assertEqual(steps[90]["auto"], "mega")

    def test_target_veins_probe_uses_the_band_without_changing_other_rows(self):
        original = cl._bomb_row
        for band in (100, 300, 500):
            settings = {**ACCOUNT, "BOMB_EXCESS": 1050,
                        "BOMB_EXCESS_RANGE": band}
            cfg = cl.legacy_cfg(settings)
            counts = cl._probe_counts_for_cfg(cfg)
            seen = {}

            def spy(record, cfg, use_counts, situation, _original=original):
                seen[situation] = dict(use_counts)
                return _original(record, cfg, use_counts, situation)

            with mock.patch.object(cl, "_bomb_row", side_effect=spy):
                rows = cl.rows_from_legacy(settings, STORE_LIVE, "deep")
            self.assertGreaterEqual(cl._target_vein_counts(cfg, counts)["veinmorph"],
                                    band)
            for floor in (1, 50, 78, 102):
                self.assertEqual(
                    combos.resolve(rows["target_veins"], floor, True)["auto"],
                    "veinmorph", (band, floor))
            for situation in ("star", "target_ore", "other"):
                self.assertEqual(seen[situation], counts, (band, situation))
            self.assertEqual(
                {key: value for key, value in seen["target_veins"].items()
                 if key != "veinmorph"},
                {key: value for key, value in counts.items()
                 if key != "veinmorph"},
                band)

        # The resolved cfg and a per-bomb stocks override can differ from the
        # settings file; the target row still gets its own band below excess.
        settings = {**ACCOUNT, "BOMB_EXCESS": 1050, "BOMB_EXCESS_RANGE": 100,
                    "BOMB_EXCESS_OVERRIDES": "veinmorph=1500"}
        cfg = {**cl.legacy_cfg(settings), "excess_range": 500}
        rows = cl.rows_from_cfg(cfg, STORE_LIVE, "deep", settings=settings)
        self.assertEqual(rows["target_veins"]["auto"], "veinmorph")
        target_counts = cl._target_vein_counts(
            cfg, cl._probe_counts_for_cfg(cfg))
        self.assertGreaterEqual(target_counts["veinmorph"], 500)
        self.assertLess(target_counts["veinmorph"], 1500)

    def test_target_veins_carry_over_with_an_excess_at_or_under_the_band(self):
        settings = {**ACCOUNT, "BOMB_EXCESS": 1050, "BOMB_EXCESS_RANGE": 100,
                    "BOMB_EXCESS_OVERRIDES": "veinmorph=50"}
        rows = cl.rows_from_legacy(settings, STORE_LIVE, "deep")
        for floor in (1, 50, 78, 102):
            self.assertEqual(combos.resolve(rows["target_veins"], floor, True)["auto"],
                             "veinmorph", floor)

    def test_unknown_preset_is_refused(self):
        with self.assertRaises(ValueError):
            cl.rows_from_legacy({}, {}, "not-a-preset")

    def test_inputs_are_not_mutated(self):
        settings = {**ACCOUNT, **LIVE}
        store = copy.deepcopy(STORE_LIVE)
        before = (dict(settings), copy.deepcopy(store))
        first = cl.rows_from_legacy(settings, store, "deep")
        second = cl.rows_from_legacy(settings, store, "deep")
        self.assertEqual((settings, store), before)
        self.assertEqual(first, second)
        for row in combos.ROWS:
            self.assertIsNot(first[row]["extra"], second[row]["extra"])


class ForcedPausedTest(unittest.TestCase):
    def test_forced_and_paused_match_the_old_table(self):
        settings = {**ACCOUNT, **LIVE}
        cfg = cl.legacy_cfg(settings)
        counts = cl.probe_counts(settings)
        for preset in PRESETS:
            record = cl._record(STORE_LIVE, preset)
            suit_record = _suit_record(record)
            rows = cl.rows_from_legacy(settings, STORE_LIVE, preset)
            for floor in (20, 30, 80, 100):
                beliefs_now = _beliefs(floor, cfg, counts, sit="climb", exact=True)
                old_forced, _ = autofire.table(
                    beliefs_now, record, now=NOW, forced="plenty")
                facts_now = pf.build(beliefs_now, suit_record, now=NOW)
                forced = combos.decide(
                    facts_now, _claim("climb", floor), rows, forced="plenty")
                self.assertEqual(old_forced, "plenty")
                self.assertEqual(forced.auto, old_forced)
                self.assertFalse(forced.pulse)
                self.assertEqual(forced.extra, {"clicks": 0})
                self.assertIsNone(forced.drones)

                paused_beliefs = _beliefs(floor, cfg, counts, sit="climb", exact=True)
                paused_beliefs["automation_paused"] = cl._belief(True)
                old_paused, _ = autofire.table(
                    paused_beliefs, record, now=NOW)
                paused_facts = pf.build(paused_beliefs, suit_record, now=NOW)
                paused = combos.decide(
                    paused_facts, _claim("climb", floor), rows)
                self.assertEqual(old_paused, "plenty")
                self.assertIsNone(paused.auto)   # keep what is applied
                self.assertEqual(paused.auto if paused.auto is not None else "plenty",
                                 old_paused)
                self.assertFalse(paused.pulse)
                self.assertEqual(paused.extra, {"clicks": 0})
                self.assertIsNone(paused.drones)


class GridTest(unittest.TestCase):
    def test_old_decisions_and_rows_match_except_expected_differences(self):
        all_found = []
        all_hits = {}
        happybot_guessed = 0
        target_vein_star = 0
        for fixture in FIXTURES:
            found, hits, hb, tv = _run_grid(fixture)
            all_found.extend(found)
            for name, cells in hits.items():
                all_hits.setdefault(name, []).extend(cells)
            happybot_guessed += hb
            target_vein_star += tv

        if all_found:
            sample = "\n".join(
                f"  {label} {preset} {sit} floor {floor} exact={exact}: {diff} "
                f"old activity={activity} row={row}"
                for (label, preset, sit, floor, exact, diff, activity, row)
                in all_found[:20])
            self.fail(f"{len(all_found)} unexplained differences:\n{sample}")

        expected_hits = (
            "naming", "frogger", "prestige_star_19_21",
            "vein_spend_claim", "target_star", "guessed",
        )
        for name in expected_hits:
            self.assertTrue(all_hits.get(name), f"expected difference did not occur: {name}")
        self.assertGreater(happybot_guessed, 0,
                           "Happy-Bot Exp on a guessed floor did not go")
        self.assertGreater(target_vein_star, 0,
                           "a vein target outranked by a star buff did not become star")

    def test_every_guessed_floor_mutant_is_reported(self):
        report = {"auto": 0, "pulse": 0, "failures": []}
        for fixture in FIXTURES:
            _run_grid(fixture, mutants=report)
        self.assertGreater(report["auto"], 0)
        self.assertGreater(report["pulse"], 0)
        if report["failures"]:
            sample = "\n".join(repr(item) for item in report["failures"][:20])
            self.fail(f"{len(report['failures'])} guessed mutants were covered:\n{sample}")


if __name__ == "__main__":
    unittest.main()
