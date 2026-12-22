# features/menu_guard.py - shared full-screen menu test for colour guards
"""A full-screen menu is open when its red X replaces the main-menu button."""
from pathlib import Path

import cv2
import numpy as np

MENU_CLOSE_TEMPLATE = Path(__file__).resolve().parents[1] / "images" / "workflows" / "menu" / "close_menu_tpl.png"
MENU_CLOSE_ROI = (400, 1440, 700, 1590)
_menu_tpl = None


def menu_open(img) -> bool:
    """A full-screen menu is open (its red X replaces the main-menu button).
    Matched directly with OpenCV on a real 900 x 1600 frame; anything else
    counts as no menu."""
    global _menu_tpl
    if not isinstance(img, np.ndarray) or img.ndim not in (2, 3) or img.shape[0] < MENU_CLOSE_ROI[3]:
        return False
    if _menu_tpl is None:
        _menu_tpl = cv2.imread(str(MENU_CLOSE_TEMPLATE), cv2.IMREAD_GRAYSCALE)
        if _menu_tpl is None:
            return False
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    x1, y1, x2, y2 = MENU_CLOSE_ROI
    area = gray[y1:y2, x1:x2]
    if area.shape[0] < _menu_tpl.shape[0] or area.shape[1] < _menu_tpl.shape[1]:
        return False
    return float(cv2.minMaxLoc(cv2.matchTemplate(area, _menu_tpl, cv2.TM_CCOEFF_NORMED))[1]) >= 0.9
