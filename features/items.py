# features/items.py - use items from the item bag, open item and relic chests
"""
Items (game wiki "Items", "Chests"; verified in game 2026-11-25):

- Item bag: the backpack button bottom right of the mine screen. Held items sit
  in a grid of 80 px slots (7 per row, rows at y 1123 and 1210); positions
  change with the items held, so items are found by their picture. Each slot
  shows its count bottom right; an active buff shows a bright green timer at
  the top of its slot. Tapping a slot selects it (its icon appears in the
  panel below) and lights the Use button. Using an item while its buff runs
  ADDS its duration, so an early use wastes nothing.
- Chests page (main menu -> Chests): "Open All N Chests" (quantity "All"),
  first tap arms it (orange "Confirm?"), the second opens. No cost.
- Relics page (main menu -> Relics): "Open All" top right opens every relic
  chest with one tap; a loot list follows ("Tap anywhere to close"). The Reroll
  button (top left) costs 200 gems: this module never taps the left half of
  that button row.

Policy (user, 2026-11-25), all switchable in the WebUI:
- ITEMS_KEEP_RUNNING (Bread, Drone Juice, Banana Coffee, Eye of Newt) are used
  whenever their buff is not running, while more than ITEMS_RESERVE are held.
- Strawberries (EXP 3x) likewise, but only while the HUD is not "Level Capped".
- Blue Cow (2x game speed) as soon as one is held.
- Pickaxe items (Primal Meat, Rock Cake, Juicy Plums, Apple, Pike) and Chaos
  Totem are used by workflows through the `use_items` step (obelisk fight,
  bomb rotation); `item_cooldown` blocks a step's items for a while.
- Every ITEMS_CHESTS_INTERVAL_S item chests and relic chests are opened. The
  bag is read before and after, and the difference is recorded as the chest
  yield in item_record.json (next to gem_statistics.json).
- ITEMS_COMBINE_SKILL_BITS: Skill Bits are combined ("Combine 10 into a Skill
  Point!", the normal Use button) while 10 or more are held.
- ITEMS_SKILL_TREE: after a combine, and every ITEMS_SKILL_TREE_INTERVAL_S,
  the Skill Tree is visited and Skill Points are spent (features/skill_tree.py;
  ITEMS_SKILL_TREE_DRY_RUN only selects and logs nodes).

The bag rules run in the `items` workflow (every 60 s, step `items_cycle`,
`tick`) and the `use_items` step in whichever workflow has it: always inside
that workflow's action lock, so the engine's pause and queue rules apply.
"""
import os
import threading
import time
from pathlib import Path

import cv2
import numpy as np

import config.app_state as state
import config.settings as s
from config import screens
from config.json_store import atomic_write_json, read_json
from core import frames
from core.file_logger import bot_log
from core.image_io import read_image
from core.poll import poll_frames
from core.screen_cache import get_screen
from core import stuck_guard
from core.tapper import tap
from core.vision import find_template

_SLOT_NAME = "items_scr"
_IT = "workflows/item_interface"

# key -> (template under images/, display name, wiki base duration in s; 0 = instant)
ITEMS = {
    "apple": (f"{_IT}/Apple_tpl.png", "Apple", 90),
    "bread": (f"{_IT}/bread_tpl.png", "Bread", 90),
    "drone_juice": (f"{_IT}/juice_tpl.png", "Drone Juice", 90),
    "banana_coffee": (f"{_IT}/coffee_tpl.png", "Banana Coffee", 120),
    "pike": (f"{_IT}/pike_tpl.png", "Pike", 120),
    "eye_of_newt": (f"{_IT}/eye_tpl.png", "Eye of Newt", 120),
    "rock_cake": (f"{_IT}/rockcake_tpl.png", "Rock Cake", 150),
    "juicy_plums": (f"{_IT}/juncyplums_tpl.png", "Juicy Plums", 150),
    "chaos_totem": (f"{_IT}/chaostotem_tpl.png", "Chaos Totem", 150),
    "primal_meat": (f"{_IT}/primalmeat_tpl.png", "Primal Meat", 180),
    "strawberries": (f"{_IT}/strawberries_tpl.png", "Strawberries", 180),
    "charge_magnet": (f"{_IT}/chargemagnet_tpl.png", "Charge Magnet", 0),
    "blue_cow": (f"{_IT}/BlueCow_tpl.png", "Blue Cow", 600),
    "skill_bit": ("items/skill_bit.png", "Skill Bit", 0),
}

# --- geometry (900 x 1600) ------------------------------------------------------------
_SLOT_X0, _SLOT_PITCH, _SLOT_ROWS, _SLOT_COLS, _SLOT_SIZE = 102, 90, (1123, 1210), 7, 80
_ITEM_THRESHOLD = 0.9          # own slot 0.97-0.998, any other slot <= 0.77 (2026-11-25 bag)
_DIGIT_MIN_SCORE = 0.7
_ICON_MAX_SCORE = 0.45         # item art in a digit cell scores <= 0.35, digits >= 0.79, unknown digits 0.54-0.66 (2026-12-10)
_BAG_BUTTON_ROI = (735, 1289, 890, 1491)
_SELECTED_ICON_ROI = (100, 1295, 195, 1385)
_USE_ROI = (600, 1375, 725, 1455)
_MENU_ROI = (10, 769, 890, 1579)
_CLOSE_MENU_ROI = screens.CLOSE_ROI
_HUD_CAPPED_ROI = (100, 30, 380, 95)
_CHEST_BUTTON = (300, 1090, 600, 1140)          # color sample inside "Open All N Chests"
_CHEST_BUTTON_TAP = (450, 1150)
_CHEST_ALL = (700, 1290, 810, 1340)              # quantity "All" (green when selected)
_CHEST_ALL_TAP = (757, 1316)
_RELIC_OPEN_ALL_ROI = (600, 140, 830, 260)       # right side only: Reroll is at x 108-258
_RELIC_CLOSE_TAP = (450, 1300)                    # blank part of the loot list ("tap anywhere")
_RELIC_MIN_TAP_X = 560

_BAG_OPEN_TPL = f"{_IT}/nav/item_interface_opened_tpl.png"
_BAG_CLOSED_TPL = f"{_IT}/nav/item_interface_closed_tpl.png"
_MAIN_MENU_TPL = "workflows/menu/main_menu_tpl.png"
_CLOSE_MENU_TPL = "workflows/menu/close_menu_tpl.png"
_MENU_READY_TPL = "workflows/menu/this_prestige/craft_tpl.png"
_CHESTS_TILE = "workflows/menu/permanent/chests_tpl.png"
_RELICS_TILE = "workflows/menu/permanent/relics_tpl.png"
_CHESTS_READY = "items/chests_ready.png"
_RELICS_READY = "items/relics_ready.png"
_RELICS_OPEN_ALL = "items/relics_open_all.png"
_RELICS_TAP_TO_CLOSE = "items/relics_tap_to_close.png"
# Search areas for the page checks above (measured 2026-12-15 on
# tests/data/items: chests_ready at (135,118) 195x28, relics_ready at (16,282)
# 119x34, relics_tap_to_close at (295,764) 310x29). The headers sit at fixed
# places; the close line is centred but its height follows the loot list, so
# its area is a centred column over almost the whole screen.
_CHESTS_READY_ROI = (85, 70, 380, 200)
_RELICS_READY_ROI = (0, 230, 190, 370)
_RELICS_TAP_TO_CLOSE_ROI = (240, 150, 660, 1550)
_PAGE_READY_ROI = {_CHESTS_READY: _CHESTS_READY_ROI, _RELICS_READY: _RELICS_READY_ROI}
_LEVEL_CAPPED = "workflows/hud/level_capped_tpl.png"

_RECORD_FILE = Path(str(getattr(s, "BASE_DIR", "."))) / "item_record.json"
_RECORD_KEEP = 1000

_templates = {}        # key -> gray template
_digits = {}           # "0".."9" -> [gray reference cells (19 x 11)]; variants: digit_n.png
_next_check = {}       # key -> earliest time worth opening the bag for it again
_blocked_until = {}    # item_cooldown key -> time
_key_used_ts = {}      # cooldown_key -> last time use_items used an item for it
_BLOCK_WINDOW_S = 300.0  # item_cooldown only blocks after a real use this recently
_last_chests_ts = 0.0
_next_tree_ts = 0.0
_SKILL_BITS_PER_POINT = 10
_SKILL_BIT_RECHECK_S = 600.0
_record_lock = threading.Lock()
_armed = False


class _Abort(Exception):
    pass


def _log(msg: str, level: str = "TXT"):
    bot_log(msg, level)


def load_templates(img_dir=None) -> tuple:
    """Load item templates and count digits. Returns (items, digits)."""
    base = str(img_dir or s.IMG_DIR)
    _templates.clear()
    _digits.clear()
    for key, (rel, _name, _dur) in ITEMS.items():
        img = read_image(os.path.join(base, rel), cv2.IMREAD_GRAYSCALE)
        if img is not None:
            _templates[key] = img
    # Counts render at sub-pixel offsets, so a digit can have variants
    # ("4.png", "4_2.png", ...; 2026-11-27 bag: '4' scored 0.54-0.64 on the first).
    folder = os.path.join(base, "items", "digits")
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        d = name.split(".")[0].split("_")[0]
        if len(d) == 1 and d.isdigit() and name.endswith(".png"):
            img = read_image(os.path.join(folder, name), cv2.IMREAD_GRAYSCALE)
            if img is not None:
                _digits.setdefault(d, []).append(img)
    return len(_templates), len(_digits)


def item_keys(text) -> list:
    """Comma-separated setting -> known item keys (unknown names are ignored)."""
    keys = [k.strip().lower().replace(" ", "_") for k in str(text or "").split(",")]
    return [k for k in keys if k in ITEMS]


# ============================================================
#  Reading the bag
# ============================================================

def _slot_origin(row, col):
    return _SLOT_X0 + _SLOT_PITCH * col, _SLOT_ROWS[row]


def read_count(gray, row, col):
    """The count at the bottom right of a slot (right-aligned digits on a 12 px
    pitch), or None when no digit is readable."""
    if not _digits:
        return None
    x0, y0 = _slot_origin(row, col)
    text = ""
    for k in range(3):
        x = x0 + 60 - 12 * k
        cell = gray[y0 + 51:y0 + 70, x:x + 11]
        if cell.shape != (19, 11) or int((cell > 150).sum()) < 6:
            break
        # The font is proportional (a narrow "1" moves its neighbours off the
        # 12 px grid), so each digit may sit a few pixels off: search +-3 px.
        win = gray[max(0, y0 + 50):y0 + 71, max(0, x - 3):x + 14]
        best, score = None, -1.0
        for d, refs in _digits.items():
            for ref in refs:
                if win.shape[0] < ref.shape[0] or win.shape[1] < ref.shape[1]:
                    continue
                sc = float(cv2.matchTemplate(win, ref, cv2.TM_CCOEFF_NORMED).max())
                if sc > score:
                    best, score = d, sc
        if score < _ICON_MAX_SCORE and text:
            break                                   # item art left of the number, not a digit
        if score < _DIGIT_MIN_SCORE:
            # An unknown digit: never return the digits right of it as the count
            # (2026-12-10: Chaos Totem 130 was read as 0 and never used).
            return None
        text = best + text
    return int(text) if text else None


def slot_active(img, row, col) -> bool:
    """A running buff shows a bright green timer at the top of its slot
    (G > 200, R and B < 90; the green Chaos Totem icon stays below that)."""
    x0, y0 = _slot_origin(row, col)
    reg = img[y0 + 3:y0 + 30, x0 + 3:x0 + 77].astype(np.int16)
    green = (reg[..., 1] > 200) & (reg[..., 2] < 90) & (reg[..., 0] < 90)
    return int(green.sum()) >= 20


def read_bag(img, gray) -> dict:
    """{key: {row, col, x, y, count, active}} for every recognised slot; each
    slot goes to its best-matching template (>= _ITEM_THRESHOLD)."""
    found = {}
    for row in range(len(_SLOT_ROWS)):
        for col in range(_SLOT_COLS):
            x0, y0 = _slot_origin(row, col)
            reg = gray[y0:y0 + _SLOT_SIZE, x0:x0 + _SLOT_SIZE]
            best, score = None, _ITEM_THRESHOLD
            for key, tpl in _templates.items():
                if tpl.shape[0] > reg.shape[0] or tpl.shape[1] > reg.shape[1]:
                    continue
                sc = float(cv2.matchTemplate(reg, tpl, cv2.TM_CCOEFF_NORMED).max())
                if sc >= score:
                    best, score = key, sc
            if best and best not in found:
                found[best] = {"row": row, "col": col, "x": x0 + 40, "y": y0 + 40,
                               "count": read_count(gray, row, col), "active": slot_active(img, row, col)}
    return found


def _summary(bag) -> str:
    return ", ".join(f"{ITEMS[k][1]} {v['count'] if v['count'] is not None else '?'}"
                     + (" (active)" if v["active"] else "") for k, v in sorted(bag.items())) or "empty"


# ============================================================
#  Screen helpers
# ============================================================

def _fresh():
    img, _w, _h = get_screen(_SLOT_NAME, max_age=0.0, force=True, color=True)
    if img is None:
        raise _Abort("screenshot failed")
    return img, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def _find(gray, template, roi, threshold=0.85):
    return find_template(gray, template, roi=roi, threshold=threshold)


def _tap(x, y, what):
    bot_log(f"[ITEMS] tap {what} at ({int(x)},{int(y)})", "TXT")
    stuck_guard.name_next(f"items:{what}")
    if not tap(int(x), int(y), jitter=3):
        raise _Abort(f"tap failed: {what}")


def _wait_until(ready, timeout=2.5, step=0.25):
    rounds = max(1, int(timeout / step))
    elapsed = [0.0]

    def sleep(seconds):
        time.sleep(seconds)
        elapsed[0] += seconds

    pair, ok = poll_frames(lambda: _fresh(), lambda frame: ready(frame[0], frame[1]),
                           rounds * step, step_s=step, sleep=sleep, now=lambda: elapsed[0])
    img, gray = pair if pair is not None else (None, None)
    return img, gray, ok


def _mean_bgr(img, box):
    x1, y1, x2, y2 = box
    return img[y1:y2, x1:x2].reshape(-1, 3).mean(0)


# The small red button left of Use (bag panel, ~(658,1328)) switches the use
# quantity; the big Use button's text shows it (owner 2026-12-12: "I always
# just look at the text on the great big red button"). Plain "Use" (the
# use_item_tpl, 0.998 on bag_three_rows_chaos_totem.png) is one item.
_QTY_BUTTON = (658, 1328)
_QTY_ROI = (624, 1312, 692, 1344)
_USE_TPL = f"{_IT}/nav/use_item_tpl.png"
_USE_ONE_THR = 0.95
# Coordinator 2026-12-12 (frames tests/data/items/bag_qty_*.png): the button
# cycles 1x -> 10x -> 100x -> 1x and looks the same in every mode (it carries
# no state); the Use text is "Use", "Use / 10x" or "Use / 100x". Plain "Use"
# scores 0.63 on a 10x face, 10x/100x score 1.0 on their own faces and
# <= 0.66 elsewhere.
_USE_10X_TPL = f"{_IT}/nav/use_10x_tpl.png"
_USE_100X_TPL = f"{_IT}/nav/use_100x_tpl.png"
_QTY_TEXT_ROI = (605, 1408, 720, 1450)
_QTY_TEXT_THR = 0.85
_QTY_MAX_TAPS = 2


def _qty_button_visible(img) -> bool:
    """The quantity button's red face (0.73 red on the live bag, 0.0 on the
    mine and the main menu)."""
    if img is None:
        return False
    x1, y1, x2, y2 = _QTY_ROI
    c = img[y1:y2, x1:x2].reshape(-1, 3).astype(int)
    return float(((c[:, 2] > 150) & (c[:, 1] < 80) & (c[:, 0] < 80)).mean()) > 0.5


def _use_reads_one(gray) -> bool:
    """Positive 1x match (one-line "Use") and no "10x" / "100x" line."""
    return (_find(gray, _USE_TPL, _USE_ROI, _USE_ONE_THR)["found"]
            and not _find(gray, _USE_10X_TPL, _QTY_TEXT_ROI, _QTY_TEXT_THR)["found"]
            and not _find(gray, _USE_100X_TPL, _QTY_TEXT_ROI, _QTY_TEXT_THR)["found"])


def _bag_open(gray, img=None) -> bool:
    """The open-bag button alone also matches the dimmed button behind a menu,
    so the bag panel must show too: the plain Use button, or (Use showing
    another quantity) the quantity button."""
    return (_find(gray, _BAG_OPEN_TPL, _BAG_BUTTON_ROI, 0.9)["found"]
            and (_find(gray, _USE_TPL, _USE_ROI, 0.9)["found"] or _qty_button_visible(img)))


def _use_one_quantity(name):
    """Owner 2026-12-12: switch the use quantity (10x / 100x) back to 1x
    before Use. Taps the quantity button only while a fresh frame shows it and
    the Use text is not the plain "Use" (1x -> 10x -> 100x -> 1x: at most 2
    taps from any mode); re-read on a fresh frame after each tap. Returns
    the fresh (img, gray) when Use reads one item, else None (no Use)."""
    img, gray = _fresh()
    for i in range(_QTY_MAX_TAPS + 1):
        if _use_reads_one(gray):
            return img, gray
        if i == _QTY_MAX_TAPS or not _qty_button_visible(img):
            break
        _tap(*_QTY_BUTTON, f"use quantity (Use does not read 1x) for {name}")
        time.sleep(0.6)
        img, gray = _fresh()
    _log(f"[ITEMS] {name}: Use does not read one item (1x) -> not used")
    return None


def _open_bag():
    img, gray = _fresh()
    if _bag_open(gray, img):
        return img, gray
    button = _find(gray, _BAG_CLOSED_TPL, _BAG_BUTTON_ROI, 0.8)
    if not button["found"]:
        raise _Abort(f"item bag button not visible (score={button['score']:.3f})")
    _tap(button["cx"], button["cy"], "item bag")
    img, gray, ok = _wait_until(lambda i, g: _bag_open(g, i))
    if not ok:
        # 2026-12-12 (buff_totem 09:08, 10:03, 10:19): the first tap came ~1 s
        # after the bomb panel was closed and was dropped. One retry, only when
        # a fresh frame shows the closed bag button again (no blind tap).
        button = _find(gray, _BAG_CLOSED_TPL, _BAG_BUTTON_ROI, 0.8) if gray is not None else {"found": False}
        if button["found"]:
            _log("[ITEMS] item bag did not open -> one more tap")
            _tap(button["cx"], button["cy"], "item bag (retry)")
            img, gray, ok = _wait_until(lambda i, g: _bag_open(g, i))
    if not ok:
        raise _Abort("item bag did not open")
    return img, gray


def _close_bag():
    try:
        _img, gray = _fresh()
        button = _find(gray, _BAG_OPEN_TPL, _BAG_BUTTON_ROI, 0.9)
        if button["found"] and _bag_open(gray, _img):
            _tap(button["cx"], button["cy"], "close item bag")
            _wait_until(lambda i, g: not _bag_open(g, i), timeout=1.5)
    except _Abort as exc:
        _log(f"[ITEMS] closing the item bag failed: {exc}")


def _close_menu():
    try:
        _img, gray = _fresh()
        button = _find(gray, _CLOSE_MENU_TPL, _CLOSE_MENU_ROI, 0.8)
        if button["found"]:
            _tap(button["cx"], button["cy"], "close menu")
            time.sleep(0.6)
    except _Abort as exc:
        _log(f"[ITEMS] closing the menu failed: {exc}")


def _open_tile(tile, ready_tpl, name):
    img, gray = _fresh()
    if not _find(gray, _MENU_READY_TPL, _MENU_ROI, 0.8)["found"]:
        button = _find(gray, _MAIN_MENU_TPL, _MENU_ROI, 0.8)
        if not button["found"]:
            raise _Abort(f"main menu button not found (score={button['score']:.3f})")
        _tap(button["cx"], button["cy"], "main menu")
        img, gray, ok = _wait_until(lambda _i, g: _find(g, _MENU_READY_TPL, _MENU_ROI, 0.8)["found"])
        if not ok:
            raise _Abort("main menu did not open")
    match = _find(gray, tile, (10, 100, 890, 1579), 0.8)
    if not match["found"]:
        raise _Abort(f"{name} tile not found (score={match['score']:.3f})")
    _tap(match["cx"], match["cy"], name)
    img, gray, ok = _wait_until(lambda _i, g: _find(g, ready_tpl, _PAGE_READY_ROI[ready_tpl], 0.85)["found"])
    if not ok:
        raise _Abort(f"{name} page did not open")
    return img, gray


# ============================================================
#  Using items (caller holds the action lock)
# ============================================================

def _use_one(key, info, bag):
    """Select the slot, check the selected icon and a lit Use button, tap Use,
    confirm by a lower count, a running timer or the slot disappearing."""
    name = ITEMS[key][1]
    _tap(info["x"], info["y"], f"select {name}")

    def selected(img, gray):
        icon = _find(gray, ITEMS[key][0], _SELECTED_ICON_ROI, 0.85)["found"]
        return icon and _mean_bgr(img, _USE_ROI)[2] > 120
    img, gray, ok = _wait_until(selected, timeout=1.5)
    if not ok:
        _log(f"[ITEMS] {name}: not selected or Use not lit -> skipped")
        return False
    ready = _use_one_quantity(name)
    if ready is None:
        return False
    img, gray = ready
    use = _find(gray, _USE_TPL, _USE_ROI, _USE_ONE_THR)
    if not use["found"] or not _use_reads_one(gray):
        _log(f"[ITEMS] {name}: Use button not found -> skipped")
        return False
    _tap(use["cx"], use["cy"], f"Use {name}")
    for _ in range(5):
        time.sleep(0.3)
        img, gray = _fresh()
        after = read_bag(img, gray).get(key)
        if after is None:
            return True                       # last one used and no timer shown
        if info["count"] is not None and after["count"] is not None and after["count"] < info["count"]:
            return True
        if after["active"] and not info["active"]:
            return True
    _log(f"[ITEMS] {name}: Use had no visible effect")
    return False


def _due(keys, now):
    return [k for k in keys if now >= _next_check.get(k, 0.0)]


def _run_uses(keys, reserve, reason, img, gray):
    """Use every key that is held above reserve and not running. Returns (used, bag)."""
    bag = read_bag(img, gray)
    used = []
    now = time.time()
    for key in keys:
        name = ITEMS[key][1]
        info = bag.get(key)
        if info is None:
            _next_check[key] = now + 300
            continue
        if info["active"]:
            _next_check[key] = now + 30
            continue
        if info["count"] is None and reserve > 0:
            _log(f"[ITEMS] {name}: count unreadable -> not used (reserve {reserve})")
            _next_check[key] = now + 300
            continue
        if info["count"] is None:
            # The slot is there, so at least one is held; _use_one confirms by
            # the timer or the slot disappearing.
            _log(f"[ITEMS] {name}: count unreadable, slot present -> using one")
        if info["count"] is not None and info["count"] <= reserve:
            _next_check[key] = now + 300
            continue
        if _use_one(key, info, bag):
            used.append(key)
            state.items_used = getattr(state, "items_used", 0) + 1
            _next_check[key] = now + max(30.0, ITEMS[key][2] * 0.9)
            _log(f"[ITEMS] used {name} ({reason}; held {info['count']})", "FULL")
            _record_use(key)
        else:
            _next_check[key] = now + 120
        img, gray = _fresh()
        bag = read_bag(img, gray)
    return used, bag


def use_items(keys, reserve=0, reason="workflow", cooldown_key=None, ignore_throttle=False) -> list:
    """For the `use_items` workflow step (the workflow holds the action lock).
    Opens the bag only when one of the items may need it (`ignore_throttle`
    skips the per-item _next_check wait; a running buff is still not reused).
    Returns used keys."""
    keys = [k for k in keys if k in ITEMS]
    if cooldown_key and time.time() < _blocked_until.get(cooldown_key, 0.0):
        _log(f"[ITEMS] {reason}: items blocked ({cooldown_key}) until "
             f"{time.strftime('%H:%M:%S', time.localtime(_blocked_until[cooldown_key]))}")
        return []
    if not _templates:
        load_templates()
    if not ignore_throttle and not _due(keys, time.time()):
        return []
    try:
        img, gray = _open_bag()
        used, bag = _run_uses(keys, int(reserve), reason, img, gray)
        if used and cooldown_key:
            _key_used_ts[cooldown_key] = time.time()
        _record_snapshot(bag)
        return used
    except _Abort as exc:
        _log(f"[ITEMS] {reason}: {exc}")
        return []
    finally:
        _close_bag()


def block(key, seconds) -> bool:
    """item_cooldown step: no use_items with this cooldown_key for `seconds`,
    but only when that key's items were really used just before (the attempt
    happened). Without a recent use (items off, none held, still running from
    an earlier use) nothing is blocked. Returns True when blocked."""
    key = str(key)
    if time.time() - _key_used_ts.get(key, -1e18) > _BLOCK_WINDOW_S:
        _log(f"[ITEMS] no items used for '{key}' just before -> not blocked")
        return False
    _blocked_until[key] = time.time() + max(0.0, float(seconds))
    _log(f"[ITEMS] items for '{key}' blocked for {float(seconds):.0f}s")
    return True


# ============================================================
#  Chests and relics (caller holds the action lock)
# ============================================================

def open_chests() -> bool:
    """Open all item chests. Returns True when chests were opened."""
    img, gray = _open_tile(_CHESTS_TILE, _CHESTS_READY, "Chests")
    b, g, r = _mean_bgr(img, _CHEST_BUTTON)
    if r < 120:
        _log("[ITEMS] no item chests to open")
        return False
    _b, g_all, r_all = _mean_bgr(img, _CHEST_ALL)
    if not g_all > r_all + 40:
        _tap(*_CHEST_ALL_TAP, "quantity All")
        img, gray, ok = _wait_until(lambda i, _g: (lambda m: m[1] > m[2] + 40)(_mean_bgr(i, _CHEST_ALL)))
        if not ok:
            raise _Abort("quantity All not selected")
    _tap(*_CHEST_BUTTON_TAP, "Open All Chests")
    img, gray, ok = _wait_until(lambda i, _g: (lambda m: m[2] > 180 and m[1] > 80)(_mean_bgr(i, _CHEST_BUTTON)))
    if not ok:
        raise _Abort("chest confirmation did not appear")
    _tap(*_CHEST_BUTTON_TAP, "Confirm Open All Chests")
    img, gray, ok = _wait_until(lambda i, _g: _mean_bgr(i, _CHEST_BUTTON)[2] < 120, timeout=4.0)
    if not ok:
        raise _Abort("chests did not open")
    _log("[ITEMS] item chests opened", "FULL")
    state.items_chest_batches = getattr(state, "items_chest_batches", 0) + 1
    return True


def open_relics() -> bool:
    """Open all relic chests with the top-right Open All. Never touches Reroll."""
    img, gray = _open_tile(_RELICS_TILE, _RELICS_READY, "Relics")
    match = _find(gray, _RELICS_OPEN_ALL, _RELIC_OPEN_ALL_ROI, 0.85)
    if not match["found"] or match["cx"] < _RELIC_MIN_TAP_X:
        raise _Abort(f"relic Open All not found (score={match['score']:.3f})")
    x1, y1 = match["x"], match["y"]
    if _mean_bgr(img, (x1, y1, x1 + match["w"], y1 + 30))[2] < 120:
        _log("[ITEMS] no relic chests to open")
        return False
    _tap(match["cx"], match["cy"], "relic Open All")
    img, gray, ok = _wait_until(lambda _i, g: _find(g, _RELICS_TAP_TO_CLOSE, _RELICS_TAP_TO_CLOSE_ROI, 0.85)["found"], timeout=4.0)
    if not ok:
        raise _Abort("relic loot list did not appear")
    _log("[ITEMS] relic chests opened", "FULL")
    state.items_relic_batches = getattr(state, "items_relic_batches", 0) + 1
    _tap(*_RELIC_CLOSE_TAP, "close relic loot")
    _wait_until(lambda _i, g: not _find(g, _RELICS_TAP_TO_CLOSE, _RELICS_TAP_TO_CLOSE_ROI, 0.85)["found"], timeout=2.0)
    return True


# ============================================================
#  Record (item_record.json)
# ============================================================

def _counts(bag):
    return {k: v["count"] for k, v in bag.items() if v["count"] is not None}


def _update_record(fn):
    with _record_lock:
        try:
            data = read_json(_RECORD_FILE) if _RECORD_FILE.exists() else {}
        except Exception:
            data = {}
        if not isinstance(data, dict):
            data = {}
        data.setdefault("snapshots", [])
        data.setdefault("chest_batches", [])
        data.setdefault("used", {})
        fn(data)
        data["snapshots"] = data["snapshots"][-_RECORD_KEEP:]
        data["chest_batches"] = data["chest_batches"][-_RECORD_KEEP:]
        try:
            atomic_write_json(_RECORD_FILE, data)
        except Exception as exc:
            _log(f"[ITEMS] record not saved: {type(exc).__name__}: {exc}")


def _record_snapshot(bag):
    counts = _counts(bag)
    _log(f"[ITEMS] bag: {_summary(bag)}")
    _update_record(lambda d: d["snapshots"].append({"ts": round(time.time()), "counts": counts}))


def _record_use(key):
    _update_record(lambda d: d["used"].__setitem__(key, d["used"].get(key, 0) + 1))


def chest_yield(before, after) -> dict:
    """Per item: count after minus count before (absent = 0); only gains."""
    gained = {}
    for key in set(before) | set(after):
        diff = after.get(key, 0) - before.get(key, 0)
        if diff > 0:
            gained[key] = diff
    return gained


# ============================================================
#  Periodic cycle
# ============================================================

def _level_capped() -> bool:
    frame = frames.latest(max_age=120.0)
    if frame is None or frame.img is None:
        return True   # unknown: do not spend Strawberries
    gray = frame.gray if frame.gray is not None else cv2.cvtColor(frame.img, cv2.COLOR_BGR2GRAY)
    return _find(gray, _LEVEL_CAPPED, _HUD_CAPPED_ROI, 0.9)["found"]


def _periodic_keys() -> list:
    keys = item_keys(getattr(s, "ITEMS_KEEP_RUNNING", ""))
    if getattr(s, "ITEMS_STRAWBERRIES_WHEN_UNCAPPED", True) and not _level_capped():
        keys.append("strawberries")
    return keys


def _combine_skill_bits(img, gray):
    """Use Skill Bits ("Combine 10 into a Skill Point!") while 10 or more are
    held. Returns (combined, bag)."""
    combined = 0
    bag = read_bag(img, gray)
    for _ in range(50):
        info = bag.get("skill_bit")
        if info is None or info["count"] is None or info["count"] < _SKILL_BITS_PER_POINT:
            break
        if not _use_one("skill_bit", info, bag):
            break
        combined += 1
        state.items_used = getattr(state, "items_used", 0) + 1
        _log(f"[ITEMS] combined {_SKILL_BITS_PER_POINT} Skill Bits into a Skill Point (held {info['count']})", "FULL")
        _record_use("skill_bit")
        img, gray = _fresh()
        bag = read_bag(img, gray)
    _next_check["skill_bit"] = time.time() + _SKILL_BIT_RECHECK_S
    return combined, bag


def _visit_skill_tree() -> str:
    """Spend Skill Points (caller holds the action lock). Returns a status note."""
    from features import skill_tree
    dry_run = bool(getattr(s, "ITEMS_SKILL_TREE_DRY_RUN", True))
    try:
        r = skill_tree.visit(_open_tile, dry_run=dry_run)
    except (skill_tree.Abort, _Abort) as exc:
        _log(f"[ITEMS] Skill Tree visit stopped: {exc}", "FULL")
        return f"Skill Tree stopped: {exc}"
    finally:
        _close_menu()
    note = (f"Skill Tree: {r['points']} point(s), bought {r['bought']}"
            + (f", dry run: {r['would_buy']} affordable" if dry_run else "")
            + (f", {r['unaffordable']} too expensive" if r["unaffordable"] else ""))
    _log(f"[ITEMS] {note} ({r['pages']} page(s))", "FULL")
    return note


def run_cycle() -> str:
    """Caller holds the action lock. Returns ok | nothing | error."""
    global _last_chests_ts, _next_tree_ts
    now = time.time()
    reserve = int(getattr(s, "ITEMS_RESERVE", 2))
    keys = _periodic_keys()
    cow = ["blue_cow"] if getattr(s, "ITEMS_USE_BLUE_COW", True) else []
    chests_due = (now - _last_chests_ts >= float(getattr(s, "ITEMS_CHESTS_INTERVAL_S", 1800.0))
                  and (getattr(s, "ITEMS_OPEN_CHESTS", True) or getattr(s, "ITEMS_OPEN_RELICS", True)))
    combine_due = (getattr(s, "ITEMS_COMBINE_SKILL_BITS", True)
                   and now >= _next_check.get("skill_bit", 0.0))
    tree_on = getattr(s, "ITEMS_SKILL_TREE", False)
    tree_due = tree_on and now >= _next_tree_ts
    need_bag = chests_due or bool(_due(keys + cow, now)) or combine_due
    if not need_bag and not tree_due:
        return "nothing"
    try:
        before = None
        opened = False
        used = used_cow = []
        combined = 0
        tree_note = ""
        if chests_due:
            _last_chests_ts = now
            img, gray = _open_bag()
            before = _counts(read_bag(img, gray))
            _close_bag()
            if getattr(s, "ITEMS_OPEN_CHESTS", True):
                opened = open_chests()
                _close_menu()
            if getattr(s, "ITEMS_OPEN_RELICS", True):
                open_relics()
                _close_menu()
        if need_bag:
            img, gray = _open_bag()
            if opened and before is not None:
                gained = chest_yield(before, _counts(read_bag(img, gray)))   # before any use
                _log("[ITEMS] chest yield: " + (", ".join(f"{ITEMS[k][1]} +{n}" for k, n in sorted(gained.items()))
                                                or "nothing readable"), "FULL")
                _update_record(lambda d: d["chest_batches"].append({"ts": round(time.time()), "gained": gained}))
            used, bag = _run_uses(keys, reserve, "keep running", img, gray)
            used_cow, bag = _run_uses(cow, 0, "Blue Cow", *_fresh()) if cow else ([], bag)
            if combine_due:
                combined, bag = _combine_skill_bits(*_fresh())
            _record_snapshot(bag)
        if tree_on and (tree_due or combined):
            _next_tree_ts = now + float(getattr(s, "ITEMS_SKILL_TREE_INTERVAL_S", 1800.0))
            _close_bag()
            tree_note = _visit_skill_tree()
        state.items_last_status = (f"ok: used {', '.join(ITEMS[k][1] for k in used + used_cow) or 'nothing'}"
                                   + ("; chests opened" if opened else "")
                                   + (f"; {combined} Skill Point(s) combined" if combined else "")
                                   + (f"; {tree_note}" if tree_note else ""))
        return "ok"
    except _Abort as exc:
        state.items_last_status = f"stopped: {exc}"
        _log(f"[ITEMS] cycle stopped: {exc}", "FULL")
        return "error"
    finally:
        _close_bag()
        _close_menu_if_open()


def _close_menu_if_open():
    try:
        _img, gray = _fresh()
        if _find(gray, _MENU_READY_TPL, _MENU_ROI, 0.8)["found"] or _find(gray, _CHESTS_READY, _CHESTS_READY_ROI, 0.85)["found"] \
                or _find(gray, _RELICS_READY, _RELICS_READY_ROI, 0.85)["found"] \
                or _find(gray, "skill_tree/header.png", (150, 100, 750, 155), 0.85)["found"]:
            _close_menu()
    except _Abort:
        pass


ERROR_RETRY_S = 300.0      # after a cycle that stopped or raised: leave the bag alone this long
_retry_at = 0.0


def tick(now=None) -> str:
    """One check of the bag rules, for the `items` workflow's step (the
    workflow holds the action lock; the engine already skips a paused bot and
    a game that is not running). Returns off | waiting | nothing | ok | error.
    Until 2026-12-31 a thread of this module did this every
    ITEMS_CHECK_INTERVAL_S with its own lock attempt."""
    global _retry_at
    if not getattr(s, "ITEMS_ENABLED", False):
        return "off"
    now = time.time() if now is None else float(now)
    if now < _retry_at:
        return "waiting"
    try:
        result = run_cycle()
    except Exception as exc:
        _log(f"[ITEMS] cycle error: {type(exc).__name__}: {exc}", "FULL")
        result = "error"
    if result == "error":
        _retry_at = now + ERROR_RETRY_S
    return result


def start():
    """Load the templates once (idempotent). The checks run in the `items`
    workflow (config/config_workflows.py), not in a thread of their own."""
    global _armed
    if _armed:
        return
    _armed = True
    items, digits = load_templates()
    _log(f"[ITEMS] armed ({items} item templates, {digits} count digits; "
         f"enabled={getattr(s, 'ITEMS_ENABLED', False)})")
