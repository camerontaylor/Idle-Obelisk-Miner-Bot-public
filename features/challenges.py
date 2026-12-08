# features/challenges.py - passive "challenge ready" check on the mine frames
"""Owner 2026-12-09: a yellow dot on the main-menu button (and on the menu's
Challenges tile) means the current challenge can be collected. The watcher
reads the dot from the frame the Stars worker already took (no taps, no
lock) and triggers the helper workflow `challenge_claim`, which re-checks
under the action lock: menu -> Challenges -> Complete Challenge -> close.

The dot is a solid yellow disc (BGR about 0,255,255, 20 px) at the top-left
corner of the menu button, (405-424, 1472-1491) on 900x1600. It sits on the
bottom bar, so nothing else on the mine is drawn there; counting yellow
pixels in a small box is enough (310 with the dot, 0 without on live frames
in tests/data/challenges/). Whether the dot can mean anything other than a
challenge is unknown: the workflow taps nothing when the Complete button is
missing, and the trigger cooldown keeps a false hint from looping.
"""
import cv2

DOT_ROI = (395, 1462, 435, 1502)        # x1, y1, x2, y2 around the menu-button dot
DOT_HSV_LO = (25, 150, 200)
DOT_HSV_HI = (35, 255, 255)
DOT_MIN_PX = 150                        # full dot: ~310 px
TRIGGER = "challenge_claim"


def dot_pixels(img) -> int:
    """Yellow pixels in DOT_ROI of a BGR frame (0 when the frame is too small)."""
    if img is None or img.ndim != 3:
        return 0
    x1, y1, x2, y2 = DOT_ROI
    h, w = img.shape[:2]
    if h < y2 or w < x2:
        return 0
    hsv = cv2.cvtColor(img[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    return int((cv2.inRange(hsv, DOT_HSV_LO, DOT_HSV_HI) > 0).sum())


def detect(img, _gray=None, _now=None):
    """Watcher detector: a hint string when the menu button shows the dot."""
    n = dot_pixels(img)
    return f"menu button yellow dot ({n} px): challenge ready" if n >= DOT_MIN_PX else None


def register_watcher():
    """Register the passive watcher (idempotent; replaces by name)."""
    from features import watchers
    watchers.register(watchers.Watcher(
        "challenge_ready", detect,
        every_s=30.0,
        needs_mine=True,
        trigger=TRIGGER,
        cooldown_s=600.0,           # a hint the workflow could not act on retries in 10 min
        error_log="[CHALLENGE] watcher error"))
