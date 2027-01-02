# features/watch_list.py - the one table of watchers, in run order
"""The watch list (docs/WATCHERS_PROPOSAL.md, PR 3).

One table in run order, `stars` first. `features/watch_loop.py` calls
`run(frame)` once per captured Frame; `features/watchers.py` runs the due
entries in this order. Every checker takes a Frame. A watcher that records a
fact returns None; one that finds something workflows should act on returns a
short hit string.

The level, floor look, game-running and converted worker watchers are all
rows here. `level` reads the HUD digits once and feeds the run tracker;
`prestige_level` runs after it, never parses digits and only compares the
run tracker snapshot. `freebie_gauge`, `lootbug_visible`, `founders_crate`
and `notice_visible` check through the converted workflows' feature modules.
"""
import threading

from features import watchers as host

_LOCK = threading.Lock()
_LIST = None


def _build():
    from core import game_state
    from features import (arch_crosshairs_fast, bomb_rotation, buff_zone, catcher, challenges, detect_floor,
                          detect_level, drone_pause, floors, founders, freebies, game_data, hud_record, lootbug,
                          notices, resource_panel, stars, start_check)
    from features import floor_buffs
    W = host.Watcher
    return [
        W("game_running", game_state.check, every_s=1.5, needs_mine=False,
          says="the game is running", on_gap=game_state.on_gap),
        W("stars", stars.check, every_s=0, needs_mine=False,
          says="taps moving stars and holds rainbows", on_gap=stars.on_gap),
        W("floor_banner", detect_floor.offer_frame, every_s=0, needs_mine=False,
          says="reads the floor banner"),
        W("sign_rotation", floors.sign_rotation_check, every_s=0,
          says="the star sign rotated"),
        W("floor_look", detect_floor.floor_look, every_s=1,
          says="checks the mine picture for the floor"),
        W("level", detect_level.level_detect, every_s=1,
          says="records the HUD level and feeds the run tracker"),
        W("hud_balances", game_data.hud_detect, every_s=1,
          says="records gold, gems and XP"),
        W("prestige_level", detect_level.prestige_level_detect, every_s=5,
          says="the level reached the prestige target"),
        W("star_buff_start", buff_zone.star_buff_start_detect, every_s=0,
          says="a star buff started"),
        W("star_buff_over", buff_zone.star_buff_over_detect, every_s=0,
          says="a star buff ended"),
        W("star_buff_end", floor_buffs.star_buff_end_detect, every_s=0,
          says="the star buff on this floor ended"),
        W("exp_buff", buff_zone.exp_buff_detect, every_s=0,
          says="Exp buff started"),
        # after exp_buff: it records the buff column these two wait for
        W("start_targets", start_check.targets_detect, every_s=0,
          says="the bot started, before the first floor check"),
        W("start_floor", start_check.floor_detect, every_s=0,
          says="the bot started"),
        W("buff_bomb_recharge", buff_zone.recharge_detect, every_s=0,
          says="a Bomb Recharge buff started"),
        W("starburst_buff", buff_zone.starburst_detect, every_s=0,
          says="Starburst buff changed"),
        W("resource_panel", resource_panel.log_detect, every_s=0,
          says="records the resource totals on the panel"),
        W("buff_zone_capture", buff_zone.capture_detect, every_s=1,
          says="buff column captured for learning"),
        W("drone_pause", drone_pause.detect, every_s=2,
          says="drone pause mode changed"),
        W("hud_record", hud_record.detect, every_s=hud_record.EVERY_S,
          says="auto-fire slot, bomb counts and drone toggles recorded"),
        W("bomb_rotation_full", bomb_rotation.detect, every_s=bomb_rotation.EVERY_S,
          says="a bomb of the rotation has 7,000 charges"),
        W("super_star_log", catcher.super_star_detect, every_s=2,
          says="super star on the mine"),
        W("rainbow", catcher.rainbow_detect, every_s=2,
          says="rainbow burst on the mine"),
        W("galactic_rainbow", catcher.galactic_detect, every_s=0,
          says="Galactic Rainbow floor started"),
        W("stats_panel_closed", buff_zone.panel_closed_detect, every_s=30,
          says="the stats panel is closed"),
        W("challenge_ready", challenges.detect, every_s=30,
          says="a challenge is ready to claim"),
        W("freebie_gauge", freebies.check, every_s=10,
          says="the freebie gauge is nearly full"),
        W("lootbug_visible", lootbug.check, every_s=2, needs_mine=False,
          says="a Lootbug, its Buy box or banked Lootbugs are visible"),
        W("founders_crate", founders.check, every_s=10, needs_mine=False,
          says="a Founders crate is visible"),
        W("notice_visible", notices.check, every_s=30, needs_mine=False,
          says="a game notice is visible"),
        W("digsite_open", arch_crosshairs_fast.detect, every_s=1, needs_mine=False,
          says="you open the Archaeology Digsite"),
    ]


def watchers() -> list:
    """The watch list, built once (feature modules are imported here)."""
    global _LIST
    if _LIST is None:
        with _LOCK:
            if _LIST is None:
                _LIST = _build()
    return _LIST


def names() -> tuple:
    return tuple(w.name for w in watchers())


def get(name: str):
    for w in watchers():
        if w.name == name:
            return w
    return None


def run(frame, now=None) -> dict:
    """Run the watch list on one Frame (or None: gap hooks only)."""
    return host.run(watchers(), frame, now=now)
