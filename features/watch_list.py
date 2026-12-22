# features/watch_list.py - the one table of watchers, in run order
"""The watch list (docs/WATCHERS_PROPOSAL.md, PR 3).

One table in run order, `stars` first. `features/watch_loop.py` calls
`run(frame)` once per captured Frame; `features/watchers.py` runs the due
entries in this order. Every checker takes a Frame. A watcher that records a
fact returns None; one that finds something workflows should act on returns a
short hit string.

The four converted workers (Founders, Lootbug, Freebies, Notices) arrive with
PR 5. `freebie_gauge` asks the freebies worker directly because the `freebies`
workflow does not exist yet (PR 5).
"""
import threading

from features import watchers as host

_LOCK = threading.Lock()
_LIST = None


def _freebie_gauge(frame):
    from features import freebies
    hit = freebies.gauge_detect(frame.img, frame.gray, frame.ts)
    if hit:
        # until PR 5: the freebies workflow does not exist yet; the worker
        # still gets the visit request from here (request_visit keeps its
        # own cooldown, so 10 s gauge checks do not spam it).
        freebies.request_visit(hit)
    return hit


def _build():
    from core import game_state
    from features import (buff_zone, catcher, challenges, detect_floor, detect_level,
                          drone_pause, floors, resource_panel, stars)
    W = host.Watcher
    return [
        W("game_running", game_state.check, every_s=1.5, needs_mine=False,
          says="the game is running", on_gap=game_state.on_gap),
        W("stars", stars.check, every_s=0, needs_mine=False,
          says="taps moving stars and holds rainbows", on_gap=stars.on_gap),
        W("floor_banner", detect_floor.offer_frame, every_s=0, needs_mine=False,
          says="reads the floor banner"),
        W("sign_rotation", floors.sign_rotation_check, every_s=0,
          says="a star sign rotated on the HUD"),
        W("floor_look", detect_floor.floor_look, every_s=1,
          says="checks the mine picture for the floor"),
        W("level", detect_level.level_detect, every_s=5,
          says="records the HUD level and feeds the run tracker"),
        W("prestige_level", detect_level.prestige_level_detect, every_s=5,
          says="the level reached the prestige target"),
        W("star_buff_start", buff_zone.star_buff_start_detect, every_s=0,
          says="the star generation buff started"),
        W("star_buff_end", floors.star_buff_end_detect, every_s=0,
          says="the star generation buff ended"),
        W("exp_buff", buff_zone.exp_buff_detect, every_s=0,
          says="an experience buff started"),
        W("buff_bomb_recharge", buff_zone.recharge_detect, every_s=0,
          says="a bomb recharge buff started"),
        W("starburst_buff", buff_zone.starburst_detect, every_s=0,
          says="the Starburst buff changed"),
        W("resource_panel", resource_panel.log_detect, every_s=0,
          says="resource gains on the panel"),
        W("buff_zone_capture", buff_zone.capture_detect, every_s=1,
          says="buff column captured for learning"),
        W("drone_pause", drone_pause.detect, every_s=2,
          says="drone pause mode changed"),
        W("super_star_log", catcher.super_star_detect, every_s=2,
          says="a super star is on the mine"),
        W("rainbow", catcher.rainbow_detect, every_s=2,
          says="a rainbow burst is on the mine"),
        W("stats_panel_closed", buff_zone.panel_closed_detect, every_s=30,
          says="the stats panel is collapsed"),
        W("challenge_ready", challenges.detect, every_s=30,
          says="a challenge is ready to claim"),
        W("freebie_gauge", _freebie_gauge, every_s=10,
          says="the freebie gauge is nearly full"),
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
