"""How far a list moved between two frames, from the list's own pixels.

The scrollbar thumb only says that a drag moved a list, not that two frames
overlap. The list acts like a joystick: it moves for as long as the finger is
away from its press point, faster the farther away, so moved px is about
0.0039 * distance * duration_ms / 2 (game fact from observation, 2026-12-27).
A long drag can move the content farther than the visible list: job
1227-0402-buk moved the Cards list about 1450 px with a 500 px / 1500 ms drag
in an 866 px list area (estimate), so the next frame can show entirely new
rows. `list_motion` looks for narrow horizontal bands of the previous frame
inside the same columns of the new frame. Several bands must agree on one
vertical shift before that shift is believed.

Two rules keep a wrong shift from passing as an overlap. A drag that went
farther than can be measured leaves only wrong shifts to find, so "take the
largest" is not safe:
- Repeated rows (the "Unlock World 4" rows of Contracts, 150 px apart) match at
  every multiple of their pitch. More than one supported shift means unknown.
- The one shift must explain the frames: nearly every band that it leaves in
  view has to match there, not only a few that look alike.

When more than one shift is supported, the caller may pass `expected`: the
distance the scrollbar thumb suggests (features/agent_jobs.py reads it from
the page's px_per_thumb). Only shifts within MOTION_EXPECTED_PX of it are kept.
The thumb only chooses between shifts that the pixels support and that lie well
apart; it never supplies a distance. Two shifts that both fit it stay unknown. Its
direction alone would not do: a 900 px move over rows repeating every 600 px fits
+300 and -300 px, and "forward" would pick the wrong +300.

Pure: no settings, no device, no feature state.
"""
import cv2
import numpy as np

BAND_HEIGHT = 120               # tall enough to be distinctive, short enough to repeat
BAND_STEP = 60                  # overlapping bands
MOTION_X = (60, 600)            # list columns checked, away from the scrollbar
MOTION_SCORE = 0.9              # normalized correlation floor for one band
MOTION_MIN_STD = 10.0           # flat bands are skipped
MOTION_AGREE_PX = 2             # shifts this close agree
MOTION_MIN_BANDS = 3            # fewer agreeing bands can be repeated rows or noise
MOTION_EXPLAINED = 0.7          # share of the bands still in view that must match at the shift
MOTION_EXPECTED_PX = 40         # a supported shift this close to the thumb's hint is kept


def _gray(img):
    if img is None or not isinstance(img, np.ndarray):
        return None
    if img.dtype != np.uint8:
        return None
    if img.ndim == 2:
        return img
    if img.ndim == 3 and img.shape[2] == 3:
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if img.ndim == 3 and img.shape[2] == 4:
        return cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)
    return None


def list_motion(previous, img, area, toward, expected=None):
    """Vertical distance in pixels the list moved from `previous` to `img`.

    `area` is the list rectangle [x1, y1, x2, y2] in screen pixels.
    `toward` is "bottom" or "top". Returns an integer distance (0 for an
    unchanged view), or None when it is not known: too few bands agree,
    repeated rows allow several shifts, or the shift does not explain the
    rest of the frame. Invalid images or areas also return None.

    `expected` is the distance in `toward` that the scrollbar suggests (it may
    be negative), or None. It is used only when several shifts are supported:
    the one shift within MOTION_EXPECTED_PX of it is then taken, if there is
    one; the rules above still apply to it. With one supported shift or no
    `expected` the answer is the same as without it.
    """
    if toward not in ("bottom", "top"):
        raise ValueError("toward: expected 'bottom' or 'top'")
    prev_gray, now_gray = _gray(previous), _gray(img)
    if prev_gray is None or now_gray is None:
        return None
    if previous.shape != img.shape:
        return None
    try:
        ax1, ay1, ax2, ay2 = (int(v) for v in area)
    except (TypeError, ValueError):
        return None
    height, width = prev_gray.shape[:2]
    ax1, ay1 = max(0, ax1), max(0, ay1)
    ax2, ay2 = min(width, ax2), min(height, ay2)
    if ax2 - ax1 < 2 or ay2 - ay1 < BAND_HEIGHT:
        return None
    x1, x2 = max(ax1, MOTION_X[0]), min(ax2, MOTION_X[1])
    y1, y2 = ay1, ay2
    if x2 - x1 < 2:
        return None

    search = now_gray[y1:y2, x1:x2]
    observations, bands = [], []
    for band_index, y0 in enumerate(range(y1, y2 - BAND_HEIGHT + 1, BAND_STEP)):
        patch = prev_gray[y0:y0 + BAND_HEIGHT, x1:x2]
        if float(patch.std()) < MOTION_MIN_STD:
            continue
        bands.append(y0)
        scores = cv2.matchTemplate(search, patch, cv2.TM_CCOEFF_NORMED)[:, 0]
        candidates = np.flatnonzero(np.isfinite(scores) & (scores >= MOTION_SCORE))
        if candidates.size == 0:
            continue
        order = candidates[np.argsort(scores[candidates])[::-1]]
        peaks = []
        for index in order:
            new_y = y1 + int(index)
            distance = y0 - new_y if toward == "bottom" else new_y - y0
            if any(abs(distance - kept) <= MOTION_AGREE_PX for kept in peaks):
                continue
            peaks.append(distance)
            observations.append((distance, band_index))

    if not observations:
        return None
    clusters = []
    for distance, band_index in sorted(observations):
        if clusters and distance - clusters[-1]["low"] <= MOTION_AGREE_PX:
            cluster = clusters[-1]
            cluster["high"] = distance
            cluster["bands"].add(band_index)
        else:
            clusters.append({"low": distance, "high": distance,
                             "bands": {band_index}})
    supported = [cluster for cluster in clusters
                 if len(cluster["bands"]) >= MOTION_MIN_BANDS]
    if len(supported) > 1 and expected is not None:
        supported = [cluster for cluster in supported
                     if abs(cluster["high"] - expected) <= MOTION_EXPECTED_PX]
    # A shift the other way is no answer, but it does make this one doubtful:
    # rows repeating every 600 px show a 900 px move as 300 px and as -300 px.
    if len(supported) != 1 or supported[0]["high"] < 0:
        return None
    distance = supported[0]["high"]
    in_view = sum(1 for y0 in bands
                  if (y0 - distance >= y1 if toward == "bottom"
                      else y0 + distance + BAND_HEIGHT <= y2))
    if len(supported[0]["bands"]) < MOTION_EXPLAINED * in_view:
        return None
    return distance
