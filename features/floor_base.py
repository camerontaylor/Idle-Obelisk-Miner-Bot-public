# features/floor_base.py - what every floor module shares: the state object and the template finder
"""`S` holds what the floor check, the star park, the panel reads and the buff
reads remember between calls (docs/SIMPLIFY_PLAN.md S7); each module declares
its own pieces with `S.add(name=default)`. `_found` is the one template look
they all use. features/floors.py imports both back under the same names.
"""
import copy
import cv2
from core.vision import find_template


class _State:
    """The module's state in one object (docs/SIMPLIFY_PLAN.md S7): what the
    floor check, the star park and the panel reads remember between calls.
    Each piece is declared where it always was, with `S.add(name=default)`;
    `reset()` puts every one back to its default (a dict or list is emptied
    and refilled in place, so a reference somebody holds stays valid)."""

    def __init__(self):
        object.__setattr__(self, "_defaults", {})

    def add(self, **defaults):
        for name, value in defaults.items():
            self._defaults[name] = copy.deepcopy(value)
            object.__setattr__(self, name, value)

    def __setattr__(self, name, value):
        if name not in self._defaults:
            raise AttributeError(f"floors.S has no state {name!r}; declare it with S.add()")
        object.__setattr__(self, name, value)

    def __copy__(self):
        # There is one state object. A harness that copies a module's globals
        # and puts them back (tests/test_transmute_hold.py did) must not
        # leave floors.S pointing at a second one.
        return self

    def __deepcopy__(self, memo):
        return self

    def reset(self):
        for name, value in self._defaults.items():
            now, fresh = getattr(self, name), copy.deepcopy(value)
            if isinstance(now, dict) and isinstance(fresh, dict):
                now.clear()
                now.update(fresh)
            elif isinstance(now, list) and isinstance(fresh, list):
                now[:] = fresh
            else:
                object.__setattr__(self, name, fresh)


S = _State()


def _found(gray, tpl, roi, thr):
    return find_template(gray, tpl, roi=roi, threshold=thr)


def _gray(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img is not None else None



HUD_UP = "workflows/hud/floor_up_arrow_tpl.png"          # visible whenever the mine HUD is
# On floor 1 the up arrow is greyed (no floor above; 2026-12-06 floor 1
# challenge: HUD_UP scored 0.836, so the mine read as "not visible" and a
# rainbow floor waited frozen without Grainbow).
HUD_UP_TOP = "workflows/hud/floor_up_arrow_top_tpl.png"


HUD_ROI = (760, 640, 900, 900)


BOMB_CLOSED = "workflows/bomb_interface/bombinterface_closed_tpl.png"
BOMB_OPENED = "workflows/bomb_interface/bombinterface_opened_tpl.png"
BOMB_TOGGLE_ROI = (740, 1206, 893, 1469)
EXP_BOMB = "workflows/bomb_interface/exp_bomb_tpl.png"
BOMB_ROI = (100, 1080, 740, 1290)


def on_mine(gray):
    return (_found(gray, HUD_UP, HUD_ROI, 0.85)["found"]
            or _found(gray, HUD_UP_TOP, HUD_ROI, 0.85)["found"])
