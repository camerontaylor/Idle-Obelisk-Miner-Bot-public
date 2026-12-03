# features/bomb_select.py - is the tapped bomb slot the selected one?
"""The bomb panel marks the selected bomb with a gold frame (BGR about
75,196,236, 5 px wide, about 80x80 px around the slot; measured 2026-12-04
on a Cherry selection). Fire All fires whatever bomb is selected, so a
selection tap that did not register would fire the previous selection
(owner 2026-12-04: a Bomb of Plenty stock was lost that way). A
click_template step with `verify_selected` checks the frame before the
workflow goes on to Fire All."""
import cv2
import numpy as np

GOLD = np.array([75, 196, 236])
TOL = 20
PANEL = (90, 1080, 740, 1300)      # slot area of the bomb panel
MIN_AREA = 500                     # a full frame is about 1100 px
NEAR_PX = 30                       # frame centre to the tapped slot centre


def selected_at(img, x, y):
    """(True when the gold selection frame surrounds (x, y), detail)."""
    if img is None or img.ndim != 3:
        return False, "no colour frame"
    x1, y1, x2, y2 = PANEL
    crop = img[y1:y2, x1:x2].astype(np.int16)
    mask = (np.abs(crop - GOLD).max(axis=2) <= TOL).astype(np.uint8)
    n, _labels, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n <= 1:
        return False, "no selection frame"
    best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    area = int(stats[best, cv2.CC_STAT_AREA])
    cx, cy = cents[best][0] + x1, cents[best][1] + y1
    ok = area >= MIN_AREA and abs(cx - x) <= NEAR_PX and abs(cy - y) <= NEAR_PX
    return ok, f"frame at ({cx:.0f},{cy:.0f}) area {area}"
