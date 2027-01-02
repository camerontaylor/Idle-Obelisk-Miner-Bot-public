# features/currency_panel.py - read the mine HUD's "Currencies" panel (cart button, top right)
"""The cart button in the top-right HUD opens a panel titled "Currencies": a
row of six tabs over a list of rows, each row an icon, a name and its
numbers. Measured live 2026-12-18 (fixtures in tests/data/currency_panel/):

    tab 1  chests    Item Chests, Relic Chests, Mythic Chests, Divine Chests,
                     Drone Points, Skill Points and the twelve vein counts
                     (27 slots, one number each)
    tab 2  ores_w1   the 26 World 1 ores: ore count and bar count
    tab 3  ores_w2   the 20 World 2 ores: ore count and bar count
    tab 4  ores_w3   the World 3 ores found so far (18 of 20 on 2026-12-28):
                     ore count and bar count. Locked before World 3
    tab 5            locked: a dark button, a tap selects nothing
    tab 6  stars     Super Stars and the 14 signs found so far (24 slots)

The panel draws a slot for every entry the tab holds; entries not found yet
are empty slots without text (tab 1: 18 filled of 27 on 2026-12-23, tab 6: 15 of 24 on 2026-12-25), so a
smaller filled count is not a shorter list. The panel is opened by the cart
button and closed only by its own X at the bottom of the panel (about
(450,1362), features/ui_nav.py PANEL_CLOSE_*); the shared menu X is not on it.

scan() opens the panel from the mine, taps only the requested tabs (the
`tabs` argument, or all five readable ones), reads their rows and publishes
the dataset to state.currency_panel, the way features/detect_level.py
publishes state.current_level (web/state_builder.py: "currency_panel").
Callers hold the action lock (this taps). The workflow step
`read_currency_panel` (features/workflows.py) runs it from a workflow.
"""
import threading
import time
from pathlib import Path

import cv2
import numpy as np

import config.app_state as state
from core.digit_reader import parse_amount, read_cost_text
from core.file_logger import bot_log
from core.poll import poll_frames
from core.vision import find_template
from features import ui_nav

BASE_DIR = Path(__file__).resolve().parent.parent
NAMES_DIR = BASE_DIR / "images" / "currency_panel" / "names"

# The cart button on the mine HUD and the panel title (ui_nav holds the title
# and close constants: it names the screen and closes it).
CART_TPL = "workflows/hud/currency_cart_tpl.png"
CART_ROI = (790, 15, 895, 100)            # top right, left of the screen edge
TITLE_TPL = ui_nav.CURRENCY_PANEL_TPL
TITLE_ROI = ui_nav.CURRENCY_PANEL_ROI
CLOSE_TPL = ui_nav.PANEL_CLOSE_TPL
CLOSE_ROI = ui_nav.PANEL_CLOSE_ROI
THRESHOLD = 0.85                          # the title and the cart score 1.000, the next best 0.58
CLOSE_THRESHOLD = 0.9                     # 1.000 on both panels, 0.285 on the next best fixture

# The six tab buttons: x centre of each, y centre of the row. 4 and 5 are
# drawn dark and do nothing.
TAB_Y = 173
TAB_X = {1: 296, 2: 379, 3: 463, 4: 546, 5: 630, 6: 713}
TAB_ROW = (138, 198)                      # y range of the tab row
TAB_BOX = 36                              # half width of a tab button
TABS = {1: "chests", 2: "ores_w1", 3: "ores_w2", 4: "ores_w3", 5: "locked_5", 6: "stars"}
READABLE = ("chests", "ores_w1", "ores_w2", "ores_w3", "stars")
ORE_TABS = ("ores_w1", "ores_w2", "ores_w3")   # two numbers per row: ore and bars
TAB_NUMBER = {name: number for number, name in TABS.items()}

# A selected tab loses its red border and keeps a grey-brown icon; an
# unselected one has a red border (830+ red pixels in its box, the selected 0)
# and a locked one is dark all over (mean 9.5 against 28..50 selected).
TAB_RED_MAX = 100                         # red pixels: selected and locked 0, unselected 830+
TAB_MIN_MEAN = 15.0                       # box mean (BGR): selected 28..50, locked 9.4

# Rows: the dark row box at x=115, top to bottom; the first slot starts at
# y=218, the pitch 33-34 px (27 slots in the tallest tab, tab 1).
ROW_SCAN_Y = (200, 1300)
ROW_KEY_X = 115
ROW_BOX = (25, 20, 15)                    # BGR fill of a row box
ROW_BOX_TOL = 6
ROW_MIN_H = 20
# A settled list always draws the same grid: the first box at ROW_TOP, every
# box the same height, every box the same distance from the one above it
# (218, 31-32 and 33-34 on all five fixture frames).
ROW_TOP = 218
ROW_TOP_TOL = 3
ROW_H = (28, 36)
ROW_PITCH = (31, 37)
# The tallest tab (tab 1) draws 27 slots; every tab draws one slot per entry
# it holds. A tab that fills all 27 slots may hold rows below the visible
# list: read_rows sets `truncated` for it (the 26 World 1 ores do not).
MAX_SLOTS = 27
NAME_X = (110, 296)                       # the name text, left of the icon column
NAME_INK = 140                            # grey threshold of the label text (white 255 on 25,20,15)
NAME_MIN_INK = 15                         # pixels: below that the slot is empty
LABEL_MIN_SCORE = 0.75                    # 1 - XOR / union of two binary masks; the same glyphs score 1.000
# The number columns of each tab, as (field, (x1, x2)); left column = ore,
# right column = bars (World 1 and World 2 tabs), one value per row otherwise.
VALUE_COLUMNS = {
    "chests": (("value", (400, 560)),),
    "ores_w1": (("ore", (328, 470)), ("bars", (512, 700))),
    "ores_w2": (("ore", (328, 470)), ("bars", (512, 700))),
    "ores_w3": (("ore", (328, 470)), ("bars", (512, 700))),
    "stars": (("value", (328, 470)),),
}

# Every row the tabs show, top to bottom, as (slug, display name). Used by
# tools/cut_currency_names.py to cut the label templates; read_rows() names a
# row by its template and reports when the rows read differ from this table.
TAB_ROWS = {
    "chests": [
        ("item_chests", "Item Chests"), ("relic_chests", "Relic Chests"),
        ("mythic_chests", "Mythic Chests"), ("divine_chests", "Divine Chests"),
        ("drone_points", "Drone Points"), ("skill_points", "Skill Points"),
        ("stone_veins", "Stone Veins"), ("magma_veins", "Magma Veins"),
        ("virtual_veins", "Virtual Veins"), ("space_veins", "Space Veins"),
        ("cloud_veins", "Cloud Veins"), ("atomic_veins", "Atomic Veins"),
        ("deepsea_veins", "Deepsea Veins"), ("beach_veins", "Beach Veins"),
        ("valley_veins", "Valley Veins"), ("jungle_veins", "Jungle Veins"),
        ("volcano_veins", "Volcano Veins"),     # shown since the Volcano unlock (2026-12-19)
        ("jurassic_veins", "Jurassic Veins"),   # World 3, seen 2026-12-23
        ("roman_veins", "Roman Veins"),         # unlocked 2026-12-28
        ("industrial_veins", "Industrial Veins"),   # unlocked 2026-12-30
        ("warfront_veins", "Warfront Veins"),       # unlocked 2027-01-02
    ],
    "ores_w1": [
        ("tin", "Tin"), ("copper", "Copper"), ("mithril", "Mithril"), ("adamant", "Adamant"),
        ("runite", "Runite"), ("citrine", "Citrine"), ("amethyst", "Amethyst"), ("topaz", "Topaz"),
        ("obsidian", "Obsidian"), ("demonite", "Demonite"), ("vr_tin", "VR-Tin"),
        ("vr_amethyst", "VR-Amethyst"), ("vr_demonite", "VR-Demonite"), ("vr_error", "VR-ERROR"),
        ("lunarium", "Lunarium"), ("earth_c_137", "Earth-C-137"), ("meteorite", "Meteorite"),
        ("singularity", "Singularity"), ("halium", "Halium"), ("blasphemite", "Blasphemite"),
        ("angelite", "Angelite"), ("elysium", "Elysium"), ("enemite", "Enemite"),
        ("beepboopium", "Beepboopium"), ("radion_73", "Radion-73"), ("cranium", "Cranium"),
    ],
    "ores_w2": [
        ("lapis", "Lapis"), ("quartz", "Quartz"), ("glacialite", "Glacialite"),
        ("twinklestone", "Twinklestone"), ("sandcasium", "Sandcasium"), ("clamite", "Clamite"),
        ("thunderstone", "Thunderstone"), ("crabrock", "Crabrock"), ("hailstone", "Hailstone"),
        ("frostbite", "Frostbite"), ("icebloom", "Icebloom"), ("pinguinus", "Pinguinus"),
        ("macawrock", "Macawrock"), ("cocore", "Cocore"), ("rafflenium", "Rafflenium"),
        ("carnivorian", "Carnivorian"), ("infernite", "Infernite"), ("blood_onyx", "Blood-Onyx"),
        ("cyrogem", "Cyrogem"), ("pinnaclite", "Pinnaclite"),
    ],
    "ores_w3": [         # all found by 2027-01-01
        ("omeletite", "Omeletite"), ("resinite", "Resinite"), ("impactium", "Impactium"),
        ("tricerastone", "Tricerastone"), ("duelysium", "Duelysium"), ("arcusite", "Arcusite"),
        ("phalanxite", "Phalanxite"), ("guardium", "Guardium"), ("cognite", "Cognite"),
        ("telophite", "Telophite"), ("steamstone", "Steamstone"), ("equinine", "Equinine"),
        ("dynamite", "Dynamite"), ("genevium", "Genevium"), ("manhattite", "Manhattite"),
        ("rationium", "Rationium"), ("vaporium", "Vaporium"), ("palmite", "Palmite"),
        ("ransomite", "Ransomite"), ("mvpd_1988", "MVPD-1988"),
    ],
    "stars": [
        ("super_stars", "Super Stars"), ("aries", "Aries"), ("taurus", "Taurus"),
        ("gemini", "Gemini"), ("cancer", "Cancer"), ("leo", "Leo"), ("virgo", "Virgo"),
        ("libra", "Libra"), ("scorpio", "Scorpio"), ("sagittarius", "Sagittarius"),
        ("capricorn", "Capricorn"), ("aquarius", "Aquarius"),
        ("pisces", "Pisces"), ("ophiuchus", "Ophiuchus"),   # Ophiuchus seen 2026-12-24
        ("orion", "Orion"),                                 # seen 2026-12-25
        ("hercules", "Hercules"),                           # seen 2026-12-28
        ("draco", "Draco"),                                 # seen 2026-12-31
    ],
}

POLL_S = 0.15            # between frames while waiting for a tab or the panel
# A tab first draws the numbers of the last time it was shown. The game redrew
# them 0.2 to 0.83 s later (2027-01-02, 7 openings filmed), while the row boxes
# stood still: 5.45e6 Warfront veins were read with 14.71e6 held.
REDRAW_S = 1.0
SETTLE_TIMEOUT_S = 1.5   # the tab shown to the row list standing still
OPEN_TIMEOUT_S = 1.5     # the cart tap to show the panel
TAB_TIMEOUT_S = 1.2      # a tab tap to select that tab
CLOSE_TIMEOUT_S = 1.5    # the X tap to close the panel and show the mine
# ui_nav.locate() names for a frame that shows no known page: a transition
# frame reads like this, so it must not be taken as the final answer.
_UNREADABLE = ("unknown", "no screenshot")

_label_templates = None
_label_lock = threading.Lock()


def _log(msg, log=None, level="TXT"):
    if log is not None:
        log(msg)
    else:
        bot_log(msg, level)


def parse_tabs(value):
    """The tab names a call asks for: one of READABLE ("chests", "ores_w1",
    "ores_w2", "ores_w3", "stars"), a list/tuple of them, or a comma-separated string.
    None or blank = all of them. Raises ValueError for a name that is not one of
    the readable tabs (an unknown tab must not read nothing silently)."""
    if value is None:
        return tuple(READABLE)
    if isinstance(value, (list, tuple, set)):
        items = [str(v).strip().lower() for v in value]
    else:
        items = [part.strip().lower() for part in str(value).split(",")]
    items = [item for item in items if item]
    if not items:
        return tuple(READABLE)
    unknown = [item for item in items if item not in READABLE]
    if unknown:
        raise ValueError(f"unknown tab(s) {', '.join(unknown)}: the readable tabs are "
                         f"{', '.join(READABLE)} (tab 5 is locked)")
    return tuple(name for name in READABLE if name in items)


def dataset():
    """The last scan's dataset (state.currency_panel) or None: {tab: rows}."""
    return getattr(state, "currency_panel", None)


def value(tab, name, field="value"):
    """One value of the last scan, or None: field "value" for the single-column
    tabs (chests, stars), "ore" or "bars" for the ore tabs."""
    data = dataset() or {}
    row = (data.get(tab) or {}).get(name)
    if isinstance(row, dict):
        return row.get(field)
    return row if field == "value" else None


def _gray(img):
    if img is None:
        return None
    return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def title_visible(img):
    """True when a frame shows the Currencies panel title."""
    gray = _gray(img)
    return gray is not None and bool(
        find_template(gray, TITLE_TPL, roi=TITLE_ROI, threshold=THRESHOLD)["found"])


def cart_button(img):
    """The cart button match on a mine frame, or None."""
    gray = _gray(img)
    if gray is None:
        return None
    m = find_template(gray, CART_TPL, roi=CART_ROI, threshold=THRESHOLD)
    return m if m["found"] else None


def _tab_red(box):
    """Red pixels of a tab button box (BGR): the border of an unselected tab."""
    b, g, r = (box[..., i].astype(int) for i in range(3))
    return int(((r >= 130) & (g <= 110) & (b <= 110)).sum())


def selected_tab(img):
    """Number of the selected tab (1..6), or None when no tab or more than one
    looks selected (a frame mid-fade, or one not showing the tab row)."""
    if img is None or img.ndim != 3:
        return None
    found = []
    for number, cx in TAB_X.items():
        box = img[TAB_ROW[0]:TAB_ROW[1], cx - TAB_BOX:cx + TAB_BOX]
        if _tab_red(box) < TAB_RED_MAX and float(box.mean()) >= TAB_MIN_MEAN:
            found.append(number)
    return found[0] if len(found) == 1 else None


def row_slots(img):
    """(top, bottom) of every row box the tab draws, top to bottom. Empty
    slots are drawn like filled ones (the game lists every entry of the tab)."""
    if img is None or img.ndim != 3:
        return []
    col = img[ROW_SCAN_Y[0]:ROW_SCAN_Y[1], ROW_KEY_X].astype(int)
    dark = np.abs(col - np.array(ROW_BOX)).max(axis=1) <= ROW_BOX_TOL
    slots, y = [], 0
    while y < len(dark):
        if dark[y]:
            start = y
            while y < len(dark) and dark[y]:
                y += 1
            if y - start >= ROW_MIN_H:
                slots.append((start + ROW_SCAN_Y[0], y - 1 + ROW_SCAN_Y[0]))
        else:
            y += 1
    return slots


def grid_regular(slots):
    """True when the row boxes look fully drawn. The panel fades in and a tab
    switch slides its list, and on such a frame boxes merge or are missing,
    which `row_slots` cannot tell from a shorter list (2026-12-23 live: a
    target read ores_w3 as 10 of 17 slots, Tricerastone and Duelysium gone
    from the middle of the list; the next read had all 12 of 20 back)."""
    if not slots:
        return False
    if abs(slots[0][0] - ROW_TOP) > ROW_TOP_TOL:
        return False
    if any(not ROW_H[0] <= bottom - top + 1 <= ROW_H[1] for top, bottom in slots):
        return False
    return all(ROW_PITCH[0] <= slots[i + 1][0] - slots[i][0] <= ROW_PITCH[1]
               for i in range(len(slots) - 1))


def settled_frame(screen, sleep, cancelled=None, timeout_s=None):
    """A frame whose row grid is regular and unchanged from the frame before,
    or None within timeout_s. Every read waits for one: a row missed on a
    half-drawn frame is published as a resource that is gone, not as one that
    was not read, and a reader cannot tell the two apart."""
    timeout_s = SETTLE_TIMEOUT_S if timeout_s is None else timeout_s
    previous, deadline = None, time.monotonic() + timeout_s
    while True:
        img = screen()
        slots = row_slots(img) if img is not None else []
        regular = grid_regular(slots)
        if regular and slots == previous:
            return img
        previous = slots if regular else None
        if time.monotonic() >= deadline or (cancelled and cancelled()):
            return None
        sleep(POLL_S)


def row_label_mask(img, top, bottom):
    """The row's name text as a binary mask cropped to its ink, or None for an
    empty slot (no text in the name column)."""
    name = _gray(img[top + 2:bottom - 1, NAME_X[0]:NAME_X[1]])
    if name is None:
        return None
    ink = name >= NAME_INK
    if int(ink.sum()) < NAME_MIN_INK:
        return None
    rows = np.where(ink.any(axis=1))[0]
    cols = np.where(ink.any(axis=0))[0]
    return ink[rows.min():rows.max() + 1, cols.min():cols.max() + 1]


def label_templates():
    """{slug: binary mask} of images/currency_panel/names/<slug>.png (loaded
    once; 255 = ink)."""
    global _label_templates
    with _label_lock:
        if _label_templates is not None:
            return _label_templates
        templates = {}
        for path in sorted(NAMES_DIR.glob("*.png")):
            mask = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
            if mask is None:
                continue
            templates[path.stem] = mask >= 128
        _label_templates = templates
        return templates


def match_label(mask, templates=None):
    """(slug, score) of the closest label template, or (None, 0.0). The masks
    are compared over the union of their ink (1 - XOR / union): the same
    glyphs score 1.000, a different name far less."""
    templates = label_templates() if templates is None else templates
    best_slug, best_score = None, 0.0
    rows, cols = mask.shape
    for slug, tpl in templates.items():
        if abs(tpl.shape[0] - rows) > 1 or abs(tpl.shape[1] - cols) > 2:
            continue
        h, w = min(tpl.shape[0], rows), min(tpl.shape[1], cols)
        a, b = tpl[:h, :w], mask[:h, :w]
        union = int((a | b).sum())
        if not union:
            continue
        score = 1.0 - float((a != b).sum()) / union
        if score > best_score:
            best_slug, best_score = slug, score
    return best_slug, best_score


def read_rows(img, tab):
    """Read one tab's rows from a frame showing it: (rows, info). `rows` maps
    the row's slug to its number (chests, stars) or to {"ore", "bars"} (the
    two-column ore tabs); a row whose name matches no template is keyed
    "row<index>" and reported in info["unnamed"]. `info` also holds the slot
    and filled counts, `truncated` (every slot filled: the list may go on
    below) and `unexpected` (the rows read differ from TAB_ROWS[tab])."""
    expected = [slug for slug, _display in TAB_ROWS.get(tab, ())]
    columns = VALUE_COLUMNS[tab]
    templates = label_templates()
    rows, unnamed, missing = {}, [], []
    slots = row_slots(img)
    filled = 0
    for index, (top, bottom) in enumerate(slots):
        mask = row_label_mask(img, top, bottom)
        if mask is None:
            continue
        filled += 1
        slug, score = match_label(mask, templates)
        if slug is None or score < LABEL_MIN_SCORE:
            unknown = f"row{index}"
            unnamed.append({"slot": index, "best": slug, "score": round(score, 3)})
            slug = unknown
        values = {}
        for field, (x1, x2) in columns:
            text = read_cost_text(img, (x1, top + 1, x2, bottom))
            amount = parse_amount(text) if text is not None else None
            if amount is None:
                missing.append({"row": slug, "field": field, "slot": index, "text": text})
            values[field] = amount
        rows[slug] = values["value"] if len(columns) == 1 else values
    info = {
        "slots": len(slots),
        "filled": filled,
        "truncated": filled >= MAX_SLOTS,
        "unnamed": unnamed,
        "unread": missing,
        "unexpected": [slug for slug in rows if slug not in expected],
    }
    return rows, info


def _wait_frame(screen, want, timeout_s, sleep, cancelled=None):
    """Poll fresh frames until want(img) or the timeout; the last frame.

    2026-12-25: this was a hand-rolled copy of core.poll.poll_frames. It is now
    that helper with check_first, which keeps the one behaviour that differed -
    an answer from the very first frame, with no leading sleep - because these
    callers ask "is the tab selected / the title up yet" rather than waiting on
    a tap of their own."""
    img, _matched = poll_frames(screen, want, timeout_s, step_s=POLL_S,
                                sleep=sleep, cancelled=cancelled, check_first=True)
    return img


def _close_panel(screen, tap, sleep, log, cancelled=None):
    """Close the panel with its own X (ui_nav.locate) and wait for the mine.
    Returns the page seen after the attempt."""
    img = screen()
    page, close = ui_nav.locate(img)
    if page in _UNREADABLE:
        # A frame caught while the panel fades reads "unknown". Giving up on it
        # left the panel open, and the next workflow then tapped into the panel
        # instead of the menu and aborted (2026-12-24 20:13, 2026-12-25 14:34).
        # Wait for a frame that names a page, then close it as usual.
        later = _wait_frame(screen, lambda i: ui_nav.locate(i)[0] not in _UNREADABLE,
                            CLOSE_TIMEOUT_S, sleep, cancelled)
        if later is not None and ui_nav.locate(later)[0] not in _UNREADABLE:
            img = later
            page, close = ui_nav.locate(img)
    if page in ("currency_panel", "stat_pages") and close:
        # 2026-12-25: one tap, and whatever the next frame said was taken as the
        # answer. The close now goes through ui_nav.close_and_confirm, which
        # taps again on a frame captured after the first attempt and reports
        # whether it ever took, rather than leaving the caller to infer it.
        def _still_open(img):
            # The retry's point comes from this frame, never from the stale one:
            # if the panel has gone, there is no X and no tap.
            page_now, close_now = ui_nav.locate(img)
            return close_now if page_now in ("currency_panel", "stat_pages") else None

        ok, img, taps = ui_nav.close_and_confirm(
            screen, tap, sleep, close, lambda i: ui_nav.where(i) == "mine",
            CLOSE_TIMEOUT_S, relocate=_still_open, cancelled=cancelled,
            log=lambda m: _log(m, log), what="the currency panel")
        if not ok:
            _log(f"[CURRENCY] the panel was still open after {taps} close tap(s)", log)
    elif page not in ("currency_panel", "stat_pages"):
        return page
    else:
        _log("[CURRENCY] the panel's close X was not found", log)
    return ui_nav.where(img) if img is not None else "no screenshot"


def _read_tabs(result, names, img, screen, tap, sleep, log, cancelled):
    """Open the panel if needed, read the requested tabs into result. Sets
    result["error"] on a failure to open; a tab that does not select is
    recorded in result["info"] and the next tab is tried."""
    if not title_visible(img):
        button = cart_button(img)
        if button is None:
            result["error"] = "cart button not found"
            return
        tap(button["cx"], button["cy"])
        img = _wait_frame(screen, title_visible, OPEN_TIMEOUT_S, sleep, cancelled)
        if img is None or not title_visible(img):
            result["error"] = "the Currencies panel did not open"
            return
    dataset = {}
    for name in names:
        number = TAB_NUMBER[name]
        if selected_tab(img) != number:
            tap(TAB_X[number], TAB_Y)
            img = _wait_frame(screen, lambda i: selected_tab(i) == number,
                              TAB_TIMEOUT_S, sleep, cancelled)
            if img is None or selected_tab(img) != number:
                result["info"][name] = {"error": f"tab {number} ({name}) did not select"}
                _log(f"[CURRENCY] tab {number} ({name}) did not select", log)
                continue
        # The tab button settles before the list below it, so the frame that
        # shows the tab may still be drawing its rows: wait for a settled one.
        sleep(REDRAW_S)
        settled = settled_frame(screen, sleep, cancelled)
        if settled is None:
            result["info"][name] = {"error": f"the {name} rows did not settle"}
            _log(f"[CURRENCY] the {name} rows did not settle; not read", log)
            continue
        rows, info = read_rows(settled, name)
        img = settled
        dataset[name] = rows
        result["info"][name] = info
        notes = []
        if info["unnamed"]:
            notes.append(f"{len(info['unnamed'])} row(s) not named")
        if info["unread"]:
            notes.append(f"{len(info['unread'])} value(s) unread")
        if info["truncated"]:
            notes.append(f"all {info['slots']} slots filled, rows may continue below")
        if info["unexpected"]:
            notes.append("rows not in TAB_ROWS: " + ", ".join(info["unexpected"]))
        _log(f"[CURRENCY] {name}: {info['filled']} of {info['slots']} slots filled, "
             f"{len(rows)} rows" + (f" ({'; '.join(notes)})" if notes else ""), log)
    result["tabs"] = list(dataset)
    result["dataset"] = dataset
    if dataset:
        result["ok"] = True
    elif not result["error"]:
        result["error"] = "no tab could be read"


def _publish(result, started, log):
    """Store the scan in state (like detect_level's current_level) and log it.
    The rows are stored when they were read, also when the scan then failed
    (a tab that would not select, a panel that would not close): the error is
    kept in currency_panel_last_error next to them."""
    now = time.time()
    with state.currency_panel_lock:
        if result["dataset"]:
            # 2026-12-19: tabs merge, each with its own timestamp, so a read of one
            # tab (the sale's ores_w2) keeps the others (the targets' chests) and
            # features/game_data.py can share a fresh tab between readers.
            merged = dict(getattr(state, "currency_panel", None) or {})
            merged.update(result["dataset"])
            state.currency_panel = merged
            # The scan replaced these rows, and with them what the mine had shown.
            state.currency_panel_value_ts = {key: ts for key, ts in state.currency_panel_value_ts.items()
                                             if key[0] not in result["dataset"]}
            state.currency_panel_ts = now
            state.currency_panel_seen_ts = {**(getattr(state, "currency_panel_seen_ts", None) or {}),
                                            **{tab: now for tab in result["dataset"]}}
            state.currency_panel_tabs = list(result["tabs"])
            # `started` is time.monotonic() (scan); `now` is the wall clock for the age checks
            _log(f"[CURRENCY] read {', '.join(result['tabs'])} in {time.monotonic() - started:.1f}s", log)
        stamps = dict(getattr(state, "currency_panel_tab_ts", None) or {})
        for tab in result.get("requested") or result["tabs"]:
            # A failed scan's rows are not trusted (econ.world2_count), so every
            # tab it asked for loses its timestamp; a good scan stamps its tabs.
            if result["ok"] and tab in (result["dataset"] or {}):
                stamps[tab] = now
            else:
                stamps.pop(tab, None)
        state.currency_panel_tab_ts = stamps
    if result["ok"]:
        state.currency_panel_last_error = ""
    else:
        state.currency_panel_last_error = result["error"] or "unknown error"
        _log(f"[CURRENCY] read failed: {state.currency_panel_last_error}", log)
    return result


def scan(screen, tap, sleep, log=None, tabs=None, cancelled=None):
    """Read the requested tabs of the Currencies panel and publish them to
    state.currency_panel. Starts and ends on the mine; never taps on a screen
    it does not know. Returns {"ok", "dataset", "tabs", "ended_on", "error",
    "info"}: `dataset` is what was published ({tab: rows}; also when `ok` is
    false with the error next to it), `info` per tab the counts and warnings of
    read_rows. `ok` needs the rows read and the panel closed again. Raises
    ValueError for an unknown tab name (parse_tabs)."""
    names = parse_tabs(tabs)
    started = time.monotonic()
    result = {"ok": False, "dataset": None, "tabs": [], "requested": list(names),
              "ended_on": None, "error": None, "info": {}}
    img = screen()
    if img is None:
        result["error"] = "no screenshot"
        return _publish(result, started, log)

    page = ui_nav.where(img)
    if page not in ("mine", "currency_panel"):
        page = ui_nav.back_to_mine(screen, tap, sleep, log)
        img = screen()
        if page != "mine" or img is None:
            result["error"] = f"not on the mine ({page})"
            result["ended_on"] = page
            return _publish(result, started, log)

    try:
        _read_tabs(result, names, img, screen, tap, sleep, log, cancelled)
    except Exception as exc:                       # a tap or a capture failed
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            result["ended_on"] = _close_panel(screen, tap, sleep, log, cancelled)
        except Exception as exc:
            result["ended_on"] = f"unknown ({type(exc).__name__}: {exc})"
        if result["ended_on"] not in (None, "mine"):
            note = f"the panel did not close (ended on {result['ended_on']})"
            result["ok"] = False
            result["error"] = f"{result['error']}; {note}" if result["error"] else note
            _log(f"[CURRENCY] {note}", log)
    return _publish(result, started, log)
