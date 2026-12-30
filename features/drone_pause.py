# features/drone_pause.py - the game's "Drones Paused on ..." button
"""The bomb panel's top bar has a flat button at about (493,1073) that cycles
through four drone-pause modes, one per tap (cycled 2026-12-04, tooltips need
the game's text setting, owner):

    off       red, "play" + gold block (drones never paused)
    golden    green "II" + gold block   "Drones Paused on Golden Floors"
    rainbow   green "II" + rainbow block "Drones Paused on Rainbow Floors"
    grainbow  green "II" + gold-rainbow  "Drones Paused on G.Rainbow Floors"

Owner: the pause stops the drones from firing (bombs with damage); a floor
clear or a manual tap ends it. The bot keeps it off (owner 2026-12-04: never
leave a pause mode on unless the bot handles it): the hunting workflow that
set a mode went with Grainbow (PR 1 of docs/COMBO_ROWS_PLAN.md), so
`floor_drones._manage_drone_mode` only ever switches a mode off. What the button
looks like during an active pause is not known yet: watch() logs and saves
any look that matches none of the four modes.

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
# Bomb panel toggles the owner wants in one state (2026-12-04), each with a
# template per look (pixel-exact, like the mode icons):
#   right   right of the top bar: red = drones running (wanted), green "II"
#           (tooltip "Drones Paused") = all drones paused. A stray event
#           hold paused it 09:42.
#   cherry  right next to the auto-fire Stop/Auto button: green "II" over a
#           Cherry = the auto bomber does NOT consume Cherry stacks (wanted,
#           owner: always), red Cherry = it does.
#   chain   green "II" + Chain-bomb icon at about (525,1332), beside the fire
#           mode button: the Chain bomb pause (owner 2026-12-04: paused on
#           low floors so it does not interfere with the specialty bombs,
#           running from settings.BOMB_DESTRUCT_FLOOR; floors.manage_autofire
#           passes the wanted look). Until 2026-12-04 18:40 this entry was
#           mislabelled "cherry" and kept paused everywhere.
TOGGLES = {
    "right": {"roi": (642, 1054, 712, 1092), "button": (681, 1073), "good": "running", "bad": "paused",
              "tpl": "workflows/bomb_interface/drone_pause/right_{}_tpl.png",
              "what": "all drones (right toggle)",
              # owner 2026-12-13: one click, no settle wait and no verifying
              # capture; the next mine frame that shows the toggle (the hold
              # worker's every step, the auto-fire check) records its real look
              "verify": False},
    "cherry": {"roi": (172, 1063, 202, 1092), "button": (187, 1077), "good": "paused", "bad": "consuming",
               "tpl": "workflows/bomb_interface/drone_pause/cherry_{}_tpl.png",
               "what": "auto bomber was consuming Cherry stacks"},
    "chain": {"roi": (492, 1316, 558, 1348), "button": (525, 1332), "good": "paused", "bad": "running",
              "tpl": "workflows/bomb_interface/drone_pause/chain_{}_tpl.png",
              "what": "Chain bomb pause"},
}
RIGHT_ROI = TOGGLES["right"]["roi"]
RIGHT_BUTTON = TOGGLES["right"]["button"]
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


_toggle_tpls = {}


def toggle_state(name, img):
    """The look of toggle `name` ("good"/"bad" names in TOGGLES), or None
    (bomb panel closed or another look)."""
    cfg = TOGGLES[name]
    if img is None or img.ndim != 3:
        return None
    if name not in _toggle_tpls:
        _toggle_tpls[name] = {}
        for look in (cfg["good"], cfg["bad"]):
            tpl = read_image(str(s.IMG_DIR / cfg["tpl"].format(look)))
            if tpl is not None:
                _toggle_tpls[name][look] = tpl.astype(np.int16)
    x1, y1, x2, y2 = cfg["roi"]
    crop = img[y1:y2, x1:x2].astype(np.int16)
    for look, tpl in _toggle_tpls[name].items():
        if tpl.shape == crop.shape and float(np.abs(crop - tpl).mean()) < 3.0:
            return look
    return None


def fix_toggle(name, screen, tap, sleep, img, log=bot_log, want=None):
    """Tap toggle `name` once when it shows the other look than `want`
    (default: its "good" look); True when it then shows `want`. A toggle
    with `"verify": False` (the right drone toggle) is tapped and trusted:
    True after the tap, no wait, no capture."""
    cfg = TOGGLES[name]
    want = want or cfg["good"]
    other = cfg["bad"] if want == cfg["good"] else cfg["good"]
    if toggle_state(name, img) != other:
        return False
    tap(*cfg["button"])
    if not cfg.get("verify", True):
        log(f"[DRONE] {cfg['what']} -> {want}: tapped")
        return True
    sleep(0.8)
    ok = toggle_state(name, screen()) == want
    log(f"[DRONE] {cfg['what']} -> {want}: {'switched' if ok else 'switch NOT confirmed'}")
    return ok


def fix_toggles(screen, tap, sleep, img, log=bot_log, want=None):
    """Every toggle in TOGGLES (`want`: {name: look} overrides); re-reads the
    frame after a tap."""
    want = want or {}
    for name in TOGGLES:
        if name in want and want[name] is None:
            continue   # caller: leave this toggle alone
        if fix_toggle(name, screen, tap, sleep, img, log, want.get(name)):
            img = screen()


def right_state(img):
    return toggle_state("right", img)


def resume_right(screen, tap, sleep, img, log=bot_log):
    return fix_toggle("right", screen, tap, sleep, img, log)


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
    """Stars watcher hook (every mine check): log mode changes; when the bomb
    panel is open but the button matches no mode, call on_active() if a
    pause mode is set (maybe an active pause), and log and save the frame
    (temp/catch_debug/dronepause_*) at most every SAVE_EVERY_S."""
    global _last_mode, _saved
    if img is None:
        return None
    mode, dist = classify(img)
    if mode is not None:
        if mode != _last_mode:
            bot_log(f"[DRONE] drone pause mode: {mode}" + (f" (was {_last_mode})" if _last_mode else ""), "TXT")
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
    bot_log(f"[DRONE] drone pause button looks different (distance {dist:.1f} from the nearest "
            f"mode, last mode {_last_mode}): an active pause?"
            + (f" -> saved temp/catch_debug/{name}.png" if name else ""), "TXT")
    return None


def detect(frame):
    """Watcher check: observe the mode on one Frame and return a hit on a
    mode change (no trigger names this watcher)."""
    from features import floors
    before = _last_mode
    mode = watch(
        frame.img,
        lambda: floors._found(frame.gray, floors.EXP_BOMB, floors.BOMB_ROI, 0.85)["found"])
    return f"mode {mode}" if mode is not None and mode != before else None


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
            log("[DRONE] drone pause button not recognised; not tapping")
            return False
        tap(*BUTTON)
        sleep(0.8)
    return False
