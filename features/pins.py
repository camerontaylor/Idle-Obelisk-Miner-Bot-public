# features/pins.py - the bottom bar's three page pins (shortcut buttons)
"""The bottom bar left of the main menu button holds three pins: shortcuts
to menu pages the owner picks in "Setup Pins" (game v2.2.61, 900 x 1600,
2026-12-06). They show on the mine and on every menu page, at button
centres (100, 1511), (200, 1511) and (300, 1511). A tap opens the page
directly, so a route that would go main menu -> tile can take the pin
instead when the frame in hand shows it (owner 2026-12-06).

Which page sits on which pin is the owner's choice and changes (2026-12-06:
Craft, Upgrades, Sell in the morning; Craft, Upgrades, Drones by 13:30), so
each page's pin icon is searched over all three places. The templates are
the icons' 50 x 50 centres, cut from live frames (1.00 on the frames they
came from, at most 0.38 on another icon). The upstream `pins/craft_tpl.png`
etc. come from another setup and score only ~0.9 here.

Callers hold the action lock when they tap.
"""
import cv2

from features import floors

ROI = (40, 1465, 360, 1560)
THRESHOLD = 0.9
TEMPLATES = {
    "craft": "workflows/pins/craft_pin_tpl.png",
    "upgrades": "workflows/pins/upgrades_pin_tpl.png",
    "drones": "workflows/pins/drones_pin_tpl.png",
    "sell": "workflows/pins/sell_pin_tpl.png",
}


def find(img, page):
    """(x, y) of the pin for `page` on a frame (BGR or gray), or None."""
    if img is None or page not in TEMPLATES:
        return None
    gray = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    m = floors._found(gray, TEMPLATES[page], ROI, THRESHOLD)
    return (m["cx"], m["cy"]) if m["found"] else None
