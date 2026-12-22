# features/watch_list.py - the one table of watchers, in run order
"""The watch list (docs/WATCHERS_PROPOSAL.md, PR 3).

One table in run order, `stars` first. `features/watch_loop.py` calls
`run(frame)` once per captured Frame; `features/watchers.py` runs the due
entries in this order. Every checker takes a Frame. A watcher that records a
fact returns None; one that finds something workflows should act on returns a
short hit string.

The level, floor look and game-running watchers, and the four converted
workers, arrive in PRs 4 and 5. Until PR 4 `prestige_level` keeps its own
digit read (it also feeds the run tracker) and `freebie_gauge` asks the
freebies worker directly because the `freebies` workflow does not exist yet.
"""
import threading

from features import watchers as host

_LOCK = threading.Lock()
_LIST = None


def _star_buff_start(frame):
    from features import buff_zone
    return buff_zone.star_buff_start_detect(frame.img, frame.gray, frame.ts)


def _star_buff_end(frame):
    from features import floors
    return floors.star_buff_end_detect(frame.img, frame.gray, frame.ts)


def _exp_buff(frame):
    from features import buff_zone
    return buff_zone.exp_buff_detect(frame.img, frame.gray, frame.ts)


def _buff_bomb_recharge(frame):
    from features import buff_zone
    return buff_zone.recharge_detect(frame.img, frame.gray, frame.ts)


def _starburst_buff(frame):
    from features import buff_zone
    buff_zone.starburst_detect(frame.img, frame.gray, frame.ts)   # records state only
    return None


def _resource_panel(frame):
    from features import resource_panel
    resource_panel.log_detect(frame.img, frame.gray, frame.ts)    # logs only
    return None


def _buff_zone_capture(frame):
    from features import buff_zone
    buff_zone.capture_detect(frame.img, frame.gray, frame.ts)     # logs/captures only
    return None


def _drone_pause(frame):
    from features import drone_pause, floors
    drone_pause.watch(
        frame.img,
        lambda: floors._found(frame.gray, floors.EXP_BOMB, floors.BOMB_ROI, 0.85)["found"])
    return None


def _super_star_log(frame):
    from features import catcher
    catcher.log_super_candidates(exclude=catcher.STAR_EXCLUDE)    # records only
    return None


def _rainbow_burst_log(frame):
    from features import catcher
    catcher.log_rainbow_burst()                                  # records only
    return None


def _stats_panel_closed(frame):
    from features import buff_zone
    return buff_zone.panel_closed_detect(frame.img, frame.gray, frame.ts)


def _challenge_ready(frame):
    from features import challenges
    return challenges.detect(frame.img, frame.gray, frame.ts)


def _prestige_level(frame):
    from features import detect_level
    return detect_level.prestige_level_detect(frame.img, frame.gray, frame.ts)


def _freebie_gauge(frame):
    from features import freebies
    hit = freebies.gauge_detect(frame.img, frame.gray, frame.ts)
    if hit:
        # until PR 5: the freebies workflow does not exist yet; the worker
        # still gets the visit request from here (request_visit keeps its
        # own cooldown, so 10 s gauge checks do not spam it).
        freebies.request_visit(hit)
    return hit


def _floor_banner(frame):
    from features import detect_floor
    detect_floor.offer_frame(frame.img, frame.ts, on_mine=frame.on_mine)
    return None


def _sign_rotation(frame):
    from features import floors
    return floors.sign_rotation_check(frame)


def _stars_check(frame):
    from features import stars
    return stars.check(frame)


def _stars_gap():
    from features import stars
    stars.on_gap()


def _build():
    from features import founders, lootbug
    W = host.Watcher
    return [
        W("stars", _stars_check, every_s=0, needs_mine=False,
          says="taps moving stars and holds rainbows", on_gap=_stars_gap),
        W("floor_banner", _floor_banner, every_s=0, needs_mine=False,
          says="reads the floor banner"),
        W("sign_rotation", _sign_rotation, every_s=0,
          says="a star sign rotated on the HUD"),
        W("prestige_level", _prestige_level, every_s=5,
          says="the level reached the prestige target"),
        W("star_buff_start", _star_buff_start, every_s=0,
          says="the star generation buff started"),
        W("star_buff_end", _star_buff_end, every_s=0,
          says="the star generation buff ended"),
        W("exp_buff", _exp_buff, every_s=0,
          says="an experience buff started"),
        W("buff_bomb_recharge", _buff_bomb_recharge, every_s=0,
          says="a bomb recharge buff started"),
        W("starburst_buff", _starburst_buff, every_s=0,
          says="the Starburst buff changed"),
        W("resource_panel", _resource_panel, every_s=0,
          says="resource gains on the panel"),
        W("buff_zone_capture", _buff_zone_capture, every_s=1,
          says="buff column captured for learning"),
        W("drone_pause", _drone_pause, every_s=2,
          says="drone pause mode changed"),
        W("super_star_log", _super_star_log, every_s=2,
          says="a super star is on the mine"),
        W("rainbow_burst_log", _rainbow_burst_log, every_s=2,
          says="a rainbow burst is on the mine"),
        W("stats_panel_closed", _stats_panel_closed, every_s=30,
          says="the stats panel is collapsed"),
        W("challenge_ready", _challenge_ready, every_s=30,
          says="a challenge is ready to claim"),
        W("freebie_gauge", _freebie_gauge, every_s=10,
          says="the freebie gauge is nearly full"),
        W("lootbug_visible", lootbug.check, every_s=2, needs_mine=False,
          says="a Lootbug, open Buy dialog or banked counter is visible"),
        W("founders_crate", founders.check, every_s=10, needs_mine=False,
          says="a Founders crate is on the screen"),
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


def __getattr__(name):
    if name == "WATCHERS":
        return watchers()
    raise AttributeError(name)
