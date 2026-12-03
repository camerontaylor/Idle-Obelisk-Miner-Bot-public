# features/drone_pause.py - the game's "Drones Paused on ..." button (Grainbow)
"""The bomb panel's top bar has a flat button at about (493,1073) that cycles
through four drone-pause modes, one per tap (cycled 2026-12-04, tooltips need
the game's text setting, owner):

    off       red, "play" + gold block (drones never paused)
    golden    green "II" + gold block   "Drones Paused on Golden Floors"
    rainbow   green "II" + rainbow block "Drones Paused on Rainbow Floors"
    grainbow  green "II" + gold-rainbow  "Drones Paused on G.Rainbow Floors"

Owner: the pause stops the drones from firing (bombs with damage); a floor
clear or a manual tap ends it. That is the first half of the Grainbow
strategy (wiki Guides/Grainbow_Strategy): on a Golden Rainbow floor
(Golden x5 times Rainbow x50 ore) the rocks wait while Transmuter and Plenty
mark them. What the button looks like during an active pause is not known
yet: watch() logs and saves any look that matches none of the four modes.

The icon is drawn pixel-exact: the same mode differs by 0.0 mean colour
between frames, modes differ by 3.0 or more (golden vs rainbow), so a mode
matches only below EXACT.
"""
import time

import cv2
import numpy as np

import config.settings as s
from core.file_logger import bot_log
from core.image_io import read_image

MODES = ("off", "golden", "rainbow", "grainbow")
# The button at the right of the same bar is a plain toggle (probed
# 2026-12-04): red = drones running, green "II" (tooltip "Drones Paused") =
# all drones paused. The owner never uses it; a stray event hold paused it.
RIGHT_ROI = (642, 1054, 712, 1092)
RIGHT_BUTTON = (681, 1073)
RIGHT_TEMPLATE = "workflows/bomb_interface/drone_pause/right_{}_tpl.png"
ROI = (452, 1052, 534, 1094)             # x1, y1, x2, y2 of the icon
BUTTON = (493, 1073)
TEMPLATE = "workflows/bomb_interface/drone_pause/{}_tpl.png"
EXACT = 1.5                              # mean colour distance for a match
SAVE_EVERY_S = 120.0
KEEP = 40

_templates = None
_last_mode = None
_saved = 0.0


def _load():
    global _templates
    if _templates is None:
        _templates = {}
        for mode in MODES:
            img = read_image(str(s.IMG_DIR / TEMPLATE.format(mode)))
            if img is not None:
                _templates[mode] = img.astype(np.int16)
    return _templates


_right = None


def right_state(img):
    """'running', 'paused' or None (bomb panel closed or another look)."""
    global _right
    if img is None or img.ndim != 3:
        return None
    if _right is None:
        _right = {}
        for name in ("running", "paused"):
            tpl = read_image(str(s.IMG_DIR / RIGHT_TEMPLATE.format(name)))
            if tpl is not None:
                _right[name] = tpl.astype(np.int16)
    x1, y1, x2, y2 = RIGHT_ROI
    crop = img[y1:y2, x1:x2].astype(np.int16)
    for name, tpl in _right.items():
        if tpl.shape == crop.shape and float(np.abs(crop - tpl).mean()) < 3.0:
            return name
    return None


def resume_right(screen, tap, sleep, img, log=bot_log):
    """Tap the right toggle once when it shows paused; True when it then
    shows running."""
    if right_state(img) != "paused":
        return False
    tap(*RIGHT_BUTTON)
    sleep(0.8)
    ok = right_state(screen()) == "running"
    log(f"[GRAINBOW] drones were paused (right toggle) -> {'resumed' if ok else 'resume NOT confirmed'}")
    return ok


def classify(img):
    """(mode or None, distance to the nearest mode icon)."""
    x1, y1, x2, y2 = ROI
    crop = img[y1:y2, x1:x2].astype(np.int16)
    best, dist = None, 1e9
    for mode, tpl in _load().items():
        if tpl.shape != crop.shape:
            continue
        d = float(np.abs(crop - tpl).mean())
        if d < dist:
            best, dist = mode, d
    return (best if dist < EXACT else None), dist


def watch(img, panel_open, on_active=None):
    """Star worker hook (every mine check): log mode changes; when the bomb
    panel is open but the button matches no mode, call on_active() if a
    pause mode is set (maybe an active pause), and log and save the frame
    (temp/catch_debug/dronepause_*) at most every SAVE_EVERY_S."""
    global _last_mode, _saved
    if img is None:
        return None
    mode, dist = classify(img)
    if mode is not None:
        if mode != _last_mode:
            bot_log(f"[GRAINBOW] drone pause mode: {mode}" + (f" (was {_last_mode})" if _last_mode else ""), "TXT")
            _last_mode = mode
        return mode
    if not panel_open():
        return None
    if on_active is not None and _last_mode not in (None, "off"):
        on_active(f"drone pause button changed (mode {_last_mode})")
    if time.time() - _saved < SAVE_EVERY_S:
        return None
    _saved = time.time()
    name = ""
    try:
        out = s.TEMP_DIR / "catch_debug"
        out.mkdir(parents=True, exist_ok=True)
        name = "dronepause_" + time.strftime("%Y%m%d_%H%M%S")
        cv2.imwrite(str(out / f"{name}.png"), img)
        for old in sorted(out.glob("dronepause_2*.png"))[:-KEEP]:
            old.unlink()
    except OSError:
        name = ""
    bot_log(f"[GRAINBOW] drone pause button looks different (distance {dist:.1f} from the nearest "
            f"mode, last mode {_last_mode}): an active pause?"
            + (f" -> saved temp/catch_debug/{name}.png" if name else ""), "TXT")
    return None


def set_mode(screen, tap, sleep, want, log=bot_log):
    """Tap the button until it shows `want` (at most 4 taps). Returns True
    when the mode is confirmed."""
    for _ in range(len(MODES) + 1):
        img = screen()
        if img is None:
            return False
        mode, _dist = classify(img)
        if mode == want:
            return True
        if mode is None:
            log(f"[GRAINBOW] drone pause button not recognised; not tapping")
            return False
        tap(*BUTTON)
        sleep(0.8)
    return False
