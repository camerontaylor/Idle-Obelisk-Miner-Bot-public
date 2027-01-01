"""Where the game's pages are and how an agent job may look at them.

Pure data plus small lookups: no cv2, no settings, no feature imports, so the
job validator and the web API can read it without starting anything.
docs/AGENT_JOBS.md explains how jobs use it; docs/AUTOPLAY.md "Game screen map"
is where the coordinates come from.

One entry per page:

    open      ("menu", x, y, template or None)  a main-menu tile: the main menu
                                                is opened first, then the tile is
                                                tapped by its template, else at
                                                (x, y) from the screen map
              ("hud", x, y, None)               a button on the mine itself
    marker    (template, roi, threshold) or None. The ONE thing that proves
              this page is open. Without it the page is "unconfirmed": a job
              may capture it but never tap on it (docs/AGENT_JOBS.md "Pages"),
              because the tile tap only proves that some menu page is open.
    taps      name -> tap, each ("template", template, roi) or ("xy", x, y),
              with an optional "marker" of its own that proves the tap arrived.
    scroll    the drag strip for scroll_capture, well away from any button.
    track     (y0, y1) of the page's scrollbar thumb, or None when the page has
              no scrollbar (core.scrollbar.thumb reads it). Measured with
              scrollbar.thumb on the list frames saved by the 2026-12-26 agent
              jobs: the rows the thumb is drawn in, from the list's top edge
              to its bottom edge, not the header or the tab strip.
    list_tops (y, least height) of the thumb when the list is at its top, or
              None. Read the same way on frames of the list at its top, one
              pair per tab that has a list of its own. Take it from a frame that
              shows the first row, not from the edge of the list: the bar need
              not reach the edge (Cards stops at 540 in a track from 494). The height tells the
              tabs apart: an Upgrades thumb (about 129 px) that rests at the
              Idols top is not the top of the Idols list (279 px).
    px_per_thumb  how many px the list moves per px the thumb's top moves, or
              None when it has not been measured. A hint only, used when the
              pixels allow more than one shift (core.list_motion). Cards: 6.1
              to 6.6 px on every measured pair (2026-12-27).
    no_tap    boxes a job's taps must stay out of (buy and spend buttons).
    body      "locked" (default) or "mapped". A locked page allows a job's
              taps only in the header (y 100-215) and tab strip (y 1360-1470),
              however many no_tap boxes it lists. "mapped" is a claim that
              someone looked at the page and every button in its body that
              must not be pressed is in no_tap, on every tab of the page.
    note      one line for `agent_job.py pages`.

Only markers that the bot already relies on elsewhere are listed, so a
confirmed page means what it says. Adding a marker (cut from a job's own
capture) is how a page graduates from unconfirmed to tappable.
"""

# The left buff column of the mine HUD grows by one row (about 37 px) per buff,
# so its bottom edge is not fixed: every reader of the column takes this one
# bound. Measured 2027-01-02: 10 rows end at y 1003, 12 rows at about 1070. With
# the old bound of 1000 each Bomb Recharge buff pushed the Super Star icon 3 px
# out of the search area, and the bot left the star floor for its target.
BUFF_COLUMN_BOTTOM = 1180

# The main menu's tile grid (docs/AUTOPLAY.md): four columns, rows 250 px apart.
MENU_COLUMNS = (167, 333, 500, 667)
MENU_ROWS = (250, 400, 550, 700, 932)
# The "Miscellaneous" row below them has its own spacing: Stats 167, Cloud 283,
# Options 400, Logs 517 (measured on ten recorded menus, 2026-12-26).
MENU_MISC_Y = 1200
MENU_BUTTON = (450, 1508)        # opens the main menu from the mine
MENU_TILE_ROI = (10, 100, 890, 1300)     # all six rows: a tile outside it can never match its template

# Shared close controls (features/ui_nav.py).
CLOSE_TPL = "workflows/menu/close_menu_tpl.png"        # the shared X of every menu page
CLOSE_ROI = (405, 1471, 658, 1546)
PANEL_CLOSE_TPL = "workflows/hud/panel_close_tpl.png"  # the X of the Currencies / Stat Pages panel
PANEL_CLOSE_ROI = (405, 1320, 495, 1410)

# Page markers already used by the bot, so they are known to hold live.
_CONTRACTS = ("workflows/menu/this_prestige/contracts/auto_complete_tpl.png", (40, 150, 330, 235), 0.9)
_CRAFT = ("workflows/menu/this_prestige/craft/craft_all_tpl.png", (480, 1395, 780, 1470), 0.85)
_SELL = ("workflows/menu/this_prestige/sell/sell_all_label_tpl.png", (380, 1380, 640, 1480), 0.9)
_UPGRADES = ("workflows/menu/this_prestige/upgrades/buy_all_tpl.png", (600, 1395, 880, 1470), 0.85)
_ARCH = ("workflows/archaeology/digsite_tab_tpl.png", (130, 1415, 320, 1475), 0.85)
_CARDS = ("workflows/archaeology/card_odds_tpl.png", (600, 100, 800, 165), 0.85)
_STATS = ("workflows/menu/misc/stats_header_tpl.png", (150, 100, 750, 160), 0.85)
_CURRENCIES = ("workflows/hud/currency_panel_tpl.png", (85, 145, 265, 195), 0.85)
_STAT_PAGES = ("workflows/hud/stat_pages_tpl.png", (370, 145, 610, 195), 0.85)

# The list strip of a full-page list and of the HUD panels: right of every row
# button, where a drag that degraded into a tap hits nothing
# (features/archaeology.py uses the same x).
LIST_STRIP = (845, 260, 875, 1340)
PANEL_STRIP = (845, 220, 875, 1300)

# Where the game draws the new-floor banner over a menu page, for about a second
# per floor (docs/DEVELOPMENT_NOTES.md "Floor banner over menus").
MENU_BANNER = (20, 100, 335, 306)

# Boxes no job tap may land in. Prices and confirmations live here.
_ARCH_NO_TAP = ((160, 214, 340, 1360),      # the stat panels' "-" and "+"
                (640, 214, 900, 1360))      # level boxes and the gem/fragment cost buttons
_ROW_BUTTONS = ((600, 200, 900, 1390),)     # the buy column of a rows page
_BOTTOM_BUTTONS = ((0, 1380, 900, 1470),)   # Buy All / Craft All / Buy Max ...


def _page(open_how, marker=None, taps=None, scroll=None, no_tap=(), note="", capture_only=False,
          body="locked", track=None, list_tops=None, px_per_thumb=None):
    if body not in ("locked", "mapped"):
        raise ValueError(f"body: expected 'locked' or 'mapped', got {body!r}")
    return {"open": open_how, "marker": marker, "taps": dict(taps or {}),
            "scroll": scroll, "no_tap": tuple(no_tap), "note": note,
            "capture_only": bool(capture_only), "body": body,
            "track": tuple(track) if track else None,
            "list_tops": tuple(list_tops) if list_tops else None,
            "px_per_thumb": float(px_per_thumb) if px_per_thumb is not None else None}


def _menu(column, row, template=None):
    return ("menu", MENU_COLUMNS[column], MENU_ROWS[row], template)


def _menu_misc(x, template):
    return ("menu", x, MENU_MISC_Y, template)


PAGES = {
    # --- pages the bot already knows how to recognise -------------------------
    "archaeology": _page(
        _menu(0, 3, "workflows/archaeology/arch_tile_tpl.png"), _ARCH,
        # The tab strip is drawn on every Archaeology tab, so a tab template
        # proves the page, not which tab is selected: these taps have no
        # marker and settle instead. A capture after the tap shows which tab
        # came up; that is what the job is for.
        taps={"digsite": ("xy", 225, 1430, None),
              "upgrades": ("xy", 375, 1430, None),
              "idols": ("xy", 525, 1430, None),
              "stats_popup": ("template", "workflows/archaeology/stats_button_tpl.png",
                              (95, 110, 200, 205),
                              ("workflows/archaeology/popup_tpl.png", (80, 212, 330, 262), 0.85))},
        # Locked: the boxes were drawn from the Upgrades tab, and the page marker
        # does not say which tab is up. On Idols the lit "Epic Idol" button
        # (x 468-617, y 267-315, spends fragments) sits between them.
        scroll=LIST_STRIP, no_tap=_ARCH_NO_TAP,
        track=(216, 1360), list_tops=((216, 0), (497, 230)),   # Upgrades tab, Idols tab
        note="opens on Upgrades; `arch_read` reads all of it into temp/archaeology/latest.json"),
    "cards": _page(
        _menu(0, 2, "workflows/archaeology/cards_tile_tpl.png"), _CARDS,
        scroll=(845, 520, 875, 1340),
        track=(494, 1360), list_tops=((540, 0),),   # seen: job 1227-0111-cb7
        px_per_thumb=6.5,
        no_tap=((0, 100, 900, 180),      # Card Odds in the header
                (0, 415, 900, 492)),     # the strip under the card panel (Gild)
        body="mapped",
        note="Card Odds in the header costs nothing, but is not tapped by jobs"),
    "stats": _page(
        _menu_misc(167, "workflows/menu/misc/stats_tile_tpl.png"), _STATS,
        scroll=LIST_STRIP, no_tap=_BOTTOM_BUTTONS + ((0, 1350, 900, 1380),),
        note="the in-game summary; `stats_export` already saves its JSON hourly"),
    "contracts": _page(_menu(3, 4, "workflows/menu/this_prestige/contracts_tpl.png"), _CONTRACTS,
                       scroll=(850, 420, 900, 1380),
                       track=(445, 1378), list_tops=((445, 0),),
                       no_tap=_ROW_BUTTONS + _BOTTOM_BUTTONS
                       + ((600, 180, 900, 200),    # Respec button's top edge
                          (100, 200, 200, 260),    # Auto Complete checkbox
                          (130, 335, 225, 390)),   # the contract's floor button
                       note="buy buttons everywhere: read only"),
    "craft": _page(_menu(0, 4, "workflows/menu/this_prestige/craft_tpl.png"), _CRAFT,
                   scroll=LIST_STRIP, no_tap=_ROW_BUTTONS + _BOTTOM_BUTTONS),
    "upgrades": _page(_menu(1, 4, "workflows/menu/this_prestige/upgrades_tpl.png"), _UPGRADES,
                      scroll=LIST_STRIP, no_tap=_ROW_BUTTONS + _BOTTOM_BUTTONS),
    "sell": _page(_menu(2, 4, "workflows/menu/this_prestige/sell_tpl.png"), _SELL,
                  scroll=LIST_STRIP, no_tap=_ROW_BUTTONS + _BOTTOM_BUTTONS),
    "currencies": _page(
        ("hud", 837, 48, None), _CURRENCIES,
        taps={"chests": ("xy", 296, 173, None), "ores_w1": ("xy", 379, 173, None),
              "ores_w2": ("xy", 463, 173, None), "stars": ("xy", 713, 173, None)},
        scroll=PANEL_STRIP,
        note="balances; `currency_panel` reads them every 15 min"),
    "stat_pages": _page(("hud", 755, 48, None), _STAT_PAGES, scroll=PANEL_STRIP),

    # --- unconfirmed: a job may capture and scroll, never tap -----------------
    # The tile opens them, but nothing on the frame proves which page it is, so
    # the result says page_confirmed false. Add a marker above to change that.
    "prestige": _page(_menu(0, 0, "workflows/menu/permanent/prestige_tpl.png"), None,
                      scroll=(850, 300, 900, 1300), capture_only=True,
                      note="a drag that ends on the Prestige button arms it: capture only, right margin"),
    "drones": _page(_menu(1, 0, "workflows/menu/permanent/drones_tpl.png"), None, scroll=LIST_STRIP),
    "chests": _page(_menu(2, 0, "workflows/menu/permanent/chests_tpl.png"), None, scroll=LIST_STRIP),
    "relics": _page(_menu(3, 0, "workflows/menu/permanent/relics_tpl.png"), None, scroll=LIST_STRIP,
                    note="never Reroll (200 gems)"),
    "store": _page(_menu(0, 1, "workflows/menu/permanent/store_tpl.png"), None, capture_only=True,
                   note="capture only: a Store scroll opened a Google Play purchase on 2026-12-11"),
    "workshop": _page(_menu(1, 1, "workflows/menu/permanent/workshop_tpl.png"), None, scroll=LIST_STRIP),
    "skill_tree": _page(_menu(2, 1, "workflows/menu/permanent/Skilltree_tpl.png"), None, scroll=LIST_STRIP,
                        note="purchases are the owner's"),
    "challenges": _page(_menu(3, 1, "workflows/menu/permanent/challenges_tpl.png"), None, scroll=LIST_STRIP,
                        track=(216, 1360), list_tops=((216, 0),)),
    "pets": _page(_menu(1, 2), None, scroll=LIST_STRIP, note="no tile template yet: tapped by position"),
    "construct": _page(_menu(2, 2, "workflows/menu/permanent/construct_tpl.png"), None, scroll=LIST_STRIP),
    "stargazing": _page(_menu(3, 2, "workflows/menu/permanent/stargazing_tpl.png"), None, scroll=LIST_STRIP),
    "fishing": _page(_menu(1, 3), None, scroll=LIST_STRIP, note="no tile template yet: tapped by position"),
    "options": _page(_menu_misc(400, "workflows/menu/misc/options_tpl.png"), None, scroll=LIST_STRIP,
                     capture_only=True, note="settings of the game itself: capture only"),
}

# Never reachable by a job, whatever an agent asks for.
FORBIDDEN = {
    "cloud": "the Cloud page leads to Delete Cloud Save",
    "obelisk": "starting a fight is the owner's decision",
    "event": "the event grid is played by `event_collect`",
}

# Readers the bot already has, offered by `agent_job.py pages` before a job is
# written: slug of the workflow -> (what it reads, the file it leaves).
READERS = {
    "archaeology": ("arch_read", "temp/archaeology/latest.json"),
    "stats": ("stats_export", "temp/stats_export/latest.json"),
    "currencies": ("currency_panel", "temp/resource_panel.csv"),
}


def get(name):
    """The entry of `name`, or None."""
    return PAGES.get(str(name or "").strip().lower())


def why_not(name):
    """Why a job may not go to `name` (unknown or forbidden), else ""."""
    key = str(name or "").strip().lower()
    if key in FORBIDDEN:
        return f"page '{key}' is not reachable by a job: {FORBIDDEN[key]}"
    if key not in PAGES:
        return (f"unknown page '{key}'; known: " + ", ".join(sorted(PAGES)))
    return ""


def confirmable(name) -> bool:
    """Does this page prove itself with a marker of its own?"""
    page = get(name)
    return bool(page and page["marker"])


def tap_point(name, tap_name):
    """The tap entry of a page, or None."""
    page = get(name)
    return page["taps"].get(str(tap_name or "").strip().lower()) if page else None


def in_no_tap(name, x, y) -> str:
    """The no-tap box (x1,y1,x2,y2) a point falls into as text, else ""."""
    page = get(name)
    for box in (page["no_tap"] if page else ()):
        if box[0] <= x <= box[2] and box[1] <= y <= box[3]:
            return f"({box[0]},{box[1]},{box[2]},{box[3]})"
    return ""


def describe():
    """Pages, their taps and limits for `agent_job.py pages` and the API."""
    out = {}
    for name, page in sorted(PAGES.items()):
        out[name] = {"opens": page["open"][0], "confirmed": bool(page["marker"]),
                     "taps": sorted(page["taps"]), "scrollable": bool(page["scroll"]),
                     "capture_only": page["capture_only"], "reader": READERS.get(name, (None, None))[0],
                     "body": page["body"], "note": page["note"]}
    return out
