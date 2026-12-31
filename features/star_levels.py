# features/star_levels.py - buy a star's next level once enough of its stars are collected
"""Stargazing -> Stars: each sign costs stars of its own to level (owner
2026-12-25: collect a star's upgrade when it has enough for a level; "Don't
poll/check the page. Base the calculation off the resources and open when
needed.").

The calculation (`plan`), without any input:

    level    the stats export (`stars_star_level_array`, permanent, so an
             export from before a prestige counts) or a later read off the page
    cap      zodiac.BASE_CAPS + the bought "Star Level Caps", or the higher
             cap a row of the page showed (zodiac.note_cap: other sources
             raise single stars and the export has none of them)
    cost     game/star_costs.py
    balance  the Currencies panel's stars tab, shared with every other reader

The Stargazing page is opened when a balance covers a cost, and every
`caps_read_s` (owner 2026-12-31: "we need to occasionally read caps (30m)")
to read the cap of every row: the first time right after the start. The balance
itself is read from the Currencies panel (about 1 s) when the last two reads
say the next level could be paid for, at the earliest `min_read_s` and at the
latest `max_read_s` after the last one, and never while every star is capped.

The mine's own resource panel (features/resource_panel.py, read passively by
its watcher) shows a star's total for a while after a pickup, with the same
digits as the Currencies panel. Since 2026-12-31 a total that two reads agree
on is a balance like a read one (game_data.note_totals) and can open the page
by itself. A total not recorded that way still brings the read forward
(`passive_due`), no earlier than `min_read_s` after the last read.

On the page the row itself decides, not the calculation. Measured 2026-12-25
(tests/data/star_levels/): only stars below their cap have a row; a purchase
takes the cost, keeps the rest, raises "Lvl N/M" at once and flashes the row
for under a second; at the cap the row goes and the ones below move up. The
list drifts after a swipe. So every tap needs two equal fresh frames, a row
named by its own label, a lit button and "have" >= cost, and rows under the
fixed header are ignored: its "Discover New Star" button costs thousands of
gems and sits in the same column.
"""
import re
import time

import cv2
import numpy as np

import config.app_state as state
from core.digit_reader import parse_amount, read_cost_text
from core.poll import poll_frames
from core.scroll import scroll
from features import currency_panel, game_data, targets, ui_nav, zodiac
from game import star_costs

TAB = "stars"                     # the Currencies panel tab with the balances
PAGE = "stargazing_stars"         # targets.TILES / TABS

MIN_READ_S = 300.0                # step defaults: earliest / latest next balance read
MAX_READ_S = 1800.0
FIRST_READ_S = 900.0              # no second read yet, so no rate
RETRY_S = 300.0                   # a read or a page visit that failed
PASSIVE_MAX_AGE_S = 30.0          # a resource panel row older than this says nothing about now
BLOCK_S = 3600.0                  # affordable by the numbers, but the page did not sell it
MAX_BUYS = 12                     # per visit; the rest is due again at the next check
MAX_SCROLLS = 6
CAPS_READ_S = 1800.0              # step default: the whole Stars page is read for the caps this often
CAPS_SCROLLS = 20                 # a cap read goes down the whole list (it stops where the list stops)

# A row, as offsets from the top of its name box (first row at y 478).
BOX = (25, 20, 15)                # BGR fill of the text boxes
CARD = (108, 48, 19)              # BGR of the card right below the name box
BOX_TOL = 8
BOX_H = (38, 46)
BOX_X = (345, 760)                # inside the name box / inside the level box
NAME_X = (340, 560)
LEVEL_X = (600, 768)
TEXT_DY = (3, 37)                 # the text line of the name and level boxes
HAVE_BOX = (646, 212, 760, 246)
COST_BOX = (620, 304, 750, 332)
BUY = (683, 304)
ROW_MIN_Y = 340                   # the fixed header with "Discover New Star" ends at 331
ROW_MAX_Y = 1000                  # the Buy button (to +349) clear of the tab bar at 1362
NAME_MIN = 0.50                   # ink overlap: the right name 0.61+, any other 0.35 at most
NAME_MARGIN = 0.15
COST_MIN_SCORE = 0.80             # the dark "0" of 10408 scores under the default 0.85
SCROLL_AREA = (150, 350, 590, 1340)
SCROLL_PX = 500                   # moves the list about 410 px, less than one screen of rows
SCROLL_MS = 600
SETTLE_S = 2.0
BUY_WAIT_S = 2.5

_balance = {}                     # {sign: (stars, read at)}
_rate = {}                        # {sign: stars per second between the last two reads}
_blocked = {}                     # {sign: not before}
_next_read = 0.0
_hint_ts = 0.0                    # the last read a resource panel total brought forward
_next_caps = 0.0                  # the next read of the whole page for the caps
_last_text = ""


def reset():
    """Forget the readings (tests)."""
    global _next_read, _last_text, _hint_ts, _next_caps
    for store in (_balance, _rate, _blocked):
        store.clear()
    _next_read, _last_text, _hint_ts, _next_caps = 0.0, "", 0.0, 0.0


# --- the calculation ---------------------------------------------------------

def open_stars():
    """{sign: cost of its next level} for the stars below their cap whose level
    and cost are known; None without any star level (no stats export yet)."""
    levels, bonus = zodiac.permanent_levels(), zodiac.permanent_cap_bonus()
    if not levels:
        return None
    out = {}
    for sign, level in levels.items():
        cap = zodiac.cap(sign, bonus)
        cost = star_costs.cost(sign, level)
        if cap is not None and level < cap and cost is not None:
            out[sign] = cost
    return out


def note_balance(sign, value, ts, rate=True):
    """Keep a balance; two reads without a purchase between give the rate.
    `rate` False (a total off the mine): the star is being collected right
    now, so its rise says nothing about the average."""
    before = _balance.get(sign)
    if before is not None:
        if ts <= before[1]:
            return
        if rate and value >= before[0] and ts - before[1] >= 60:
            _rate[sign] = (value - before[0]) / (ts - before[1])
    _balance[sign] = (float(value), ts)


def _take_panel():
    """Take over the stars tab, whoever read it, and what the mine showed
    since. Returns the tab's read time."""
    ts = game_data.tab_ts(TAB)
    for sign in zodiac.SIGNS:
        read = game_data.value_ts(TAB, sign)
        value = game_data.panel_value(TAB, sign) if read else None
        if value is not None:
            note_balance(sign, value, read, rate=read == ts)
    return ts


def due(stars, now):
    """The signs whose balance covers the next level, in panel order."""
    return [sign for sign, cost in stars.items()
            if _balance.get(sign, (0.0, 0.0))[0] >= cost and now >= _blocked.get(sign, 0.0)]


def _panel_sign(icon):
    """"star_cancer_2" -> "cancer"; None for anything that is not a sign."""
    name = re.sub(r"_\d+$", "", str(icon or ""))
    sign = name[5:] if name.startswith("star_") else ""
    return sign if sign in zodiac.SIGNS else None


def passive_due(stars, now):
    """The signs whose total on the mine's resource panel covers the next
    level. A hint only: one read of the panel, the exact read decides."""
    try:
        from features import resource_panel
        rows = resource_panel.latest(PASSIVE_MAX_AGE_S)
    except Exception:
        return []
    out = []
    for row in rows:
        sign = _panel_sign(row.icon) if row.kind == "star" and row.known_icon else None
        if sign in stars and row.total is not None and row.total >= stars[sign] \
                and now >= _blocked.get(sign, 0.0) and sign not in out:
            out.append(sign)
    return out


def read_wait(stars, min_s, max_s, now):
    """Seconds until the balances are worth reading again: until the first
    star would have enough at its rate, within min_s..max_s. Signs come and go
    with the star rotation, so a rate of 0 only means "as late as allowed"."""
    waits = []
    for sign, cost in stars.items():
        rate = _rate.get(sign)
        if now < _blocked.get(sign, 0.0):
            continue
        if rate is None:
            waits.append(FIRST_READ_S)
        elif rate > 0:
            waits.append(max(0.0, cost - _balance[sign][0]) / rate)
    return max(min(min(waits, default=max_s), max_s), min_s)      # inverted limits: the minimum wins


# --- the page ----------------------------------------------------------------

def _is(pixels, colour):
    return np.abs(pixels.astype(int) - np.array(colour)).max(axis=-1) <= BOX_TOL


def _name(img, top):
    """The sign in the name box at `top`, or None. Compared with the Currencies
    panel's labels: the same font, drawn here in yellow at another sub-pixel
    position, so by overlap at the best shift, not exactly."""
    box = cv2.cvtColor(img[top + TEXT_DY[0]:top + TEXT_DY[1], NAME_X[0]:NAME_X[1]], cv2.COLOR_BGR2GRAY)
    ink = box >= 125
    if int(ink.sum()) < currency_panel.NAME_MIN_INK:
        return None
    ys, xs = np.where(ink)
    mask = ink[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    library, scores = currency_panel.label_templates(), []
    for sign in zodiac.SIGNS:
        tpl = library.get(sign)
        if tpl is None or abs(tpl.shape[0] - mask.shape[0]) > 3 or abs(tpl.shape[1] - mask.shape[1]) > 3:
            continue
        h, w = max(tpl.shape[0], mask.shape[0]) + 4, max(tpl.shape[1], mask.shape[1]) + 4
        fixed = np.zeros((h, w), bool)
        fixed[2:2 + tpl.shape[0], 2:2 + tpl.shape[1]] = tpl
        best = 0.0
        for dy in range(h - mask.shape[0] + 1):
            for dx in range(w - mask.shape[1] + 1):
                moved = np.zeros((h, w), bool)
                moved[dy:dy + mask.shape[0], dx:dx + mask.shape[1]] = mask
                best = max(best, float((fixed & moved).sum()) / float((fixed | moved).sum()))
        scores.append((best, sign))
    scores.sort(reverse=True)
    if not scores or scores[0][0] < NAME_MIN:
        return None
    if len(scores) > 1 and scores[0][0] - scores[1][0] < NAME_MARGIN:
        return None
    return scores[0][1]


def _level(img, top):
    """(level, cap) from "Lvl 20/21", or (None, None). The text is centred, so
    the number starts after the first wide gap, not at a fixed x."""
    y1, y2 = top + TEXT_DY[0], top + TEXT_DY[1]
    box = cv2.cvtColor(img[y1:y2, LEVEL_X[0]:LEVEL_X[1]], cv2.COLOR_BGR2GRAY)
    cols = np.where((box >= 110).any(axis=0))[0]
    start = next((int(b) for a, b in zip(cols, cols[1:]) if b - a >= 10), None)
    if start is None:
        return None, None
    text = read_cost_text(img, (LEVEL_X[0] + start - 3, y1, LEVEL_X[1], y2))
    m = re.fullmatch(r"(\d{1,3})/(\d{1,3})", text or "")
    return (int(m[1]), int(m[2])) if m and int(m[1]) <= int(m[2]) else (None, None)


def _amount(img, top, box, min_score):
    x1, y1, x2, y2 = box
    text = read_cost_text(img, (x1, top + y1, x2, top + y2), min_score)
    return parse_amount(text) if text else None


def read_rows(img):
    """The star rows of a Stars page frame whose name and Buy button are both
    clear of the header and the tab bar, top to bottom:
    {"sign", "y", "level", "cap", "have", "cost", "lit"}; unread values None."""
    if img is None or img.ndim != 3 or img.shape[:2] != (1600, 900):
        return []
    dark = _is(img[:, BOX_X[0]], BOX) & _is(img[:, BOX_X[1]], BOX)
    rows, y = [], ROW_MIN_Y
    while y <= ROW_MAX_Y:
        if not dark[y] or dark[y - 1]:
            y += 1
            continue
        top = y
        while dark[y]:
            y += 1
        if not (BOX_H[0] <= y - top <= BOX_H[1] and _is(img[y + 3, BOX_X[0]], CARD)
                and _is(img[y + 3, BOX_X[1]], CARD)):
            continue
        level, cap = _level(img, top)
        rows.append({"sign": _name(img, top), "y": top, "level": level, "cap": cap,
                     "have": _amount(img, top, HAVE_BOX, 0.85),
                     "cost": _amount(img, top, COST_BOX, COST_MIN_SCORE),
                     "lit": bool(targets.buy_lit(img, BUY[0], top + BUY[1]))})
    return rows


def affordable(row):
    """Everything about the row was read, and it can be paid for."""
    return (None not in (row["sign"], row["level"], row["cap"], row["have"], row["cost"])
            and row["lit"] and row["level"] < row["cap"] and row["have"] >= row["cost"])


def _settled_rows(screen, sleep, cancelled=None):
    """The rows once two fresh frames in a row read the same with every number
    read: a purchase flashes its row. After SETTLE_S rows that stand still are
    taken as they are, so one unreadable row does not stop the others
    (`affordable` wants every number of the row it buys). [] when they move.
    The balance is not compared: auto-catch raises it many times a second."""
    seen, still = [None], [False]

    def fixed(rows):
        return [{k: v for k, v in r.items() if k != "have"} for r in rows or ()]

    def same(img):
        rows = read_rows(img)
        still[0] = bool(rows) and fixed(rows) == fixed(seen[0])
        seen[0] = rows
        return still[0] and all(None not in (r["level"], r["have"], r["cost"]) for r in rows)
    poll_frames(screen, same, SETTLE_S, step_s=0.15, sleep=sleep, cancelled=cancelled)
    return seen[0] if still[0] else []


def _note_rows(rows, log=None):
    """The page is the best source there is: keep its levels, caps and
    balances. A cap that is new is logged."""
    now = time.time()
    for row in rows:
        if row["sign"] is None:
            continue
        if row["level"] is not None:
            zodiac.note_level(row["sign"], row["level"])
        if row["cap"] is not None and zodiac.note_cap(row["sign"], row["cap"]) and log is not None:
            log(f"[STARS] {row['sign']}: cap {row['cap']} read off the page"
                + (f" (level {row['level']})" if row["level"] is not None else ""))
        if row["have"] is not None:
            note_balance(row["sign"], row["have"], now)


def _buy(row, screen, tap, sleep):
    """Tap one row's Buy button. True once the page shows the new level (or,
    at the cap, no longer shows the star on two frames in a row)."""
    sign, level = row["sign"], row["level"]
    gone = [0]
    tap(BUY[0], row["y"] + BUY[1])

    def sold(img):
        rows = read_rows(img)
        mine = next((r for r in rows if r["sign"] == sign), None)
        if mine is not None:
            gone[0] = 0
            return mine["level"] == level + 1
        # A capped star's row goes. Only on the page itself, and only when
        # every row still there has a name, does its absence say so.
        page = ui_nav.where(img) == "menu_page" and all(r["sign"] for r in rows)
        gone[0] = gone[0] + 1 if page and level + 1 == row["cap"] else 0
        return gone[0] >= 3
    _img, ok = poll_frames(screen, sold, BUY_WAIT_S, step_s=0.2, sleep=sleep)
    return ok


def collect(wanted, screen, tap, sleep, log, cancelled=None, max_scrolls=MAX_SCROLLS):
    """Open the Stars page, buy every level it can sell and close it again.
    Returns (["libra 19 -> 20", ...], the `wanted` signs dealt with or seen
    unaffordable). (None, set()) when the page did not open. The list is
    followed down until every `wanted` sign was seen, it stops moving or
    `max_scrolls` swipes are done, and then back up to its top."""
    stop = cancelled or (lambda: False)
    img = targets._open_page(screen, tap, sleep, PAGE)
    if img is None:
        ui_nav.back_to_mine(screen, tap, sleep, log)      # the main menu may still be open
        return None, set()
    bought, seen = [], set()
    try:
        # The game opens the list where it was left (a cap read leaves it at
        # its end; live 2026-12-31 10:40: Gemini, the second row, had "no row
        # on the page" a minute after one). So the list is followed down, and
        # where it ends without every wanted sign it is followed back up to
        # the top, once.
        scrolls, last, direction, limit = 0, None, "up", max_scrolls
        while len(bought) < MAX_BUYS and not stop():
            rows = _settled_rows(screen, sleep, cancelled)
            _note_rows(rows, log)
            seen.update(r["sign"] for r in rows if r["sign"])
            row = next((r for r in rows if affordable(r)), None)
            if row is not None and not stop():
                step = f"{row['sign']} {row['level']} -> {row['level'] + 1}"
                if not _buy(row, screen, tap, sleep):
                    log(f"[STARS] {step}: Buy tapped, no new level seen; leaving the page")
                    seen.discard(row["sign"])
                    break
                zodiac.note_level(row["sign"], row["level"] + 1)
                note_balance(row["sign"], row["have"] - row["cost"], time.time())
                log(f"[STARS] bought {step} for {row['cost']:.0f} (had {row['have']:.0f})")
                bought.append(step)
                continue
            here = [(r["sign"], r["y"]) for r in rows]
            if set(wanted) <= seen:
                break
            if scrolls >= limit or (scrolls and here == last) or not rows:
                if direction == "down":
                    break
                scrolls, here, direction, limit = 0, None, "down", CAPS_SCROLLS
            last, scrolls = here, scrolls + 1
            if not scroll(direction, area=SCROLL_AREA, distance=SCROLL_PX, duration_ms=SCROLL_MS):
                break
    finally:
        ui_nav.back_to_mine(screen, tap, sleep, log)
        game_data.invalidate([TAB])          # spent from: nobody shares the old balance
    return bought, seen


# --- the workflow step -------------------------------------------------------

def _say(text, log):
    """Log a state once, not every minute."""
    global _last_text
    if text != _last_text:
        _last_text = text
        log(f"[STARS] {text}")


def read_caps(screen, tap, sleep, log, caps_read_s, cancelled=None):
    """Go down the whole Stars page so every row's cap is read (and a level
    its row can sell is bought on the way, as on any visit). Returns the
    levels bought. The next one is `caps_read_s` later, RETRY_S when the page
    did not open."""
    global _next_caps
    # every sign is "wanted": no visit sees them all (a star at its cap has no
    # row), so the list is followed to its end and back to its top, where the
    # next visit finds it
    bought, seen = collect(zodiac.SIGNS, screen, tap, sleep, log, cancelled, max_scrolls=CAPS_SCROLLS)
    if bought is None:
        _next_caps = time.time() + RETRY_S
        log("[STARS] cap read: the Stars page did not open")
        return []
    _next_caps = time.time() + float(caps_read_s)
    caps = zodiac.caps()
    log("[STARS] cap read: " + (", ".join(f"{sign} {caps[sign]}" for sign in zodiac.SIGNS if sign in seen)
                                or "no star row on the page"))
    return bought


def tick(screen, tap, sleep, log, min_read_s=MIN_READ_S, max_read_s=MAX_READ_S, cancelled=None,
         caps_read_s=0.0):
    """One check. Returns the levels bought ([] for none). No input and no
    screenshot unless a balance read, a purchase or a cap read is due.
    `caps_read_s`: how often the whole page is read for the caps (0: never;
    the workflow step gives CAPS_READ_S)."""
    global _next_read, _hint_ts
    now = time.time()
    if getattr(state, "automation_paused", False):
        return []
    if float(caps_read_s or 0) > 0 and now >= _next_caps:
        # Before the calculation: a star it takes for capped is what the read
        # is for. Busy elsewhere: the next check is a minute away.
        if ui_nav.where(screen()) != "mine":
            return []
        return read_caps(screen, tap, sleep, log, caps_read_s, cancelled)
    stars = open_stars()
    if stars is None:
        _say("no star levels yet: waiting for a stats export", log)
        return []
    if not stars:
        _say("every star is at its cap; nothing to read or buy", log)
        return []
    _take_panel()
    ready = due(stars, now)
    if not ready and now < _next_read:
        hint = passive_due(stars, now)
        # Counted from the last read or the last hint, so a read that fails
        # (tab_ts stays) is not tried again every minute.
        if not hint or now - max(game_data.tab_ts(TAB) or 0.0, _hint_ts) < float(min_read_s):
            return []
        if ui_nav.where(screen()) != "mine":
            return []
        _hint_ts = now
        log(f"[STARS] the resource panel shows enough for {', '.join(hint)}: reading the balances now")
    if ui_nav.where(screen()) != "mine":
        return []                            # busy elsewhere: the next check is soon
    if not ready:
        before = game_data.tab_ts(TAB)
        game_data.refresh([TAB], 0, screen, tap, sleep, log, cancelled)
        if _take_panel() <= before:
            _next_read = now + RETRY_S       # not read; the panel reader logged why
            return []
        ready = due(stars, now)
        wait = read_wait(stars, float(min_read_s), float(max_read_s), now)
        _next_read = now + wait
        if not ready:
            _say("collecting: " + ", ".join(f"{sign} {_balance.get(sign, (0, 0))[0]:.0f}/{cost}"
                                            for sign, cost in stars.items()), log)
            return []
    log("[STARS] enough for a level: " + ", ".join(
        f"{sign} {_balance[sign][0]:.0f}/{stars[sign]}" for sign in ready))
    bought, seen = collect(ready, screen, tap, sleep, log, cancelled)
    now = time.time()
    if bought is None:
        log("[STARS] the Stars page did not open")
        for sign in ready:
            _blocked[sign] = now + RETRY_S
        return []
    left = due(open_stars() or {}, now)
    for sign in ready:
        # Still due although the page was open: no row for it, an unread row or
        # a dark button. Leave it for an hour instead of opening every minute.
        if sign in left and len(bought) < MAX_BUYS and not (cancelled and cancelled()):
            _blocked[sign] = now + BLOCK_S
            log(f"[STARS] {sign} looked affordable but was not bought "
                f"({'seen' if sign in seen else 'no row'} on the page); next try in {BLOCK_S / 60:.0f} min")
    return bought
