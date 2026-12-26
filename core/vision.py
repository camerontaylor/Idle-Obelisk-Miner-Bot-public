# core/vision.py - Template matching helpers
"""
OpenCV template-matching wrappers used by features to find UI elements.

Coordinate convention for ROIs: (x1, y1, x2, y2) in screen pixels.
All images are handled in grayscale.
"""
import os
import cv2
from core.image_io import read_image

from config.settings import BASE_DIR

IMG_DIR = os.path.join(str(BASE_DIR), "images")
DETAIL_MAX_PLACES = 100               # most non-overlapping places find_template_detail lists


def to_gray(img):
    """A gray image for template matching: 3- or 4-channel colour is converted.

    cv2.matchTemplate needs the image and template to have the same type, so a
    BGR Frame handed to a gray matcher would raise instead of matching.
    """
    if img is None or getattr(img, "ndim", 0) != 3:
        return img
    code = cv2.COLOR_BGRA2GRAY if img.shape[2] == 4 else cv2.COLOR_BGR2GRAY
    return cv2.cvtColor(img, code)


def _load_template_gray(template):
    """A grayscale template: a path under images/ (or absolute), or an image
    already in memory. The in-memory form is for a template cut at runtime
    rather than shipped as a file - an agent job matching a rectangle from
    its own capture (features/agent_jobs.py). Returns None on failure.

    (features/upgrade_rows._blurred_match has used the same idiom on its own
    crops; this moves it to the one load point so find_template and
    find_template_detail accept both.)"""
    if template is None or isinstance(template, str):
        rel_path = template
        if not rel_path:
            return None
        full = rel_path if os.path.isabs(rel_path) else os.path.join(IMG_DIR, rel_path)
        return read_image(full, cv2.IMREAD_GRAYSCALE)
    return to_gray(template)


def _crop_roi(img, roi):
    x1, y1, x2, y2 = roi
    h, w = img.shape[:2]
    x1 = max(0, min(int(x1), w))
    y1 = max(0, min(int(y1), h))
    x2 = max(x1, min(int(x2), w))
    y2 = max(y1, min(int(y2), h))
    if x2 <= x1 or y2 <= y1:
        return None, (0, 0)
    return img[y1:y2, x1:x2], (x1, y1)


def find_template(img_gray, template_path, roi=None, threshold: float = 0.8):
    """Search for a template inside `img_gray` (optionally restricted to ROI).

    Returns dict:
        {"found": bool, "score": float, "cx": int, "cy": int,
         "x": int, "y": int, "w": int, "h": int}
    cx/cy = center of match in full-image coords. x/y = top-left.
    """
    result = {"found": False, "score": 0.0, "cx": 0, "cy": 0, "x": 0, "y": 0, "w": 0, "h": 0}
    if img_gray is None:
        return result
    img_gray = to_gray(img_gray)

    tpl = _load_template_gray(template_path)
    if tpl is None:
        return result

    th, tw = tpl.shape[:2]
    if roi is not None:
        area, (ox, oy) = _crop_roi(img_gray, roi)
        if area is None or area.shape[0] < th or area.shape[1] < tw:
            return result
        search = area
    else:
        ox, oy = 0, 0
        if img_gray.shape[0] < th or img_gray.shape[1] < tw:
            return result
        search = img_gray

    res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    x = int(max_loc[0] + ox)
    y = int(max_loc[1] + oy)

    result["score"] = float(max_val)
    result["x"], result["y"] = x, y
    result["w"], result["h"] = tw, th
    result["cx"], result["cy"] = x + tw // 2, y + th // 2
    result["found"] = max_val >= threshold
    return result


def _box(x, y, w, h, score):
    return {"x": int(x), "y": int(y), "w": int(w), "h": int(h),
            "cx": int(x + w // 2), "cy": int(y + h // 2), "score": float(score)}


def find_template_detail(img_gray, template_path, roi=None, threshold: float = 0.8,
                         places_from=None):
    """Like find_template, but explains the match (recognition inspector).

    Returns dict:
        {"found": bool, "score": float, "threshold": float,
         "best": {x, y, w, h, cx, cy, score} | None,
         "second": {...} | None,   # best candidate outside the best match's footprint
         "places": [...],          # every non-overlapping place at or above `places_from`
                                   # (default: the threshold), best first; a list of
                                   # DETAIL_MAX_PLACES may leave some out
         "roi": [x1, y1, x2, y2] | None,  # area actually searched (clamped to the image)
         "image_size": [w, h] | None, "template_size": [w, h] | None,
         "reason": None | "no_image" | "template_missing" | "roi_too_small" | "image_too_small"}
    No device access: it only reads `img_gray` and the template file.
    """
    out = {"found": False, "score": 0.0, "threshold": float(threshold), "best": None,
           "second": None, "places": [], "roi": None, "image_size": None, "template_size": None,
           "reason": None}
    if img_gray is None:
        out["reason"] = "no_image"
        return out
    img_gray = to_gray(img_gray)
    ih, iw = img_gray.shape[:2]
    out["image_size"] = [iw, ih]
    tpl = _load_template_gray(template_path)
    if tpl is None:
        out["reason"] = "template_missing"
        return out
    th, tw = tpl.shape[:2]
    out["template_size"] = [tw, th]
    if roi is not None:
        search, (ox, oy) = _crop_roi(img_gray, roi)
        if search is None:
            out["reason"] = "roi_too_small"
            return out
    else:
        search, (ox, oy) = img_gray, (0, 0)
    sh, sw = search.shape[:2]
    out["roi"] = [ox, oy, ox + sw, oy + sh]
    if sh < th or sw < tw:
        out["reason"] = "roi_too_small" if roi is not None else "image_too_small"
        return out

    res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    best = _box(max_loc[0] + ox, max_loc[1] + oy, tw, th, max_val)
    out["best"], out["score"] = best, best["score"]
    out["found"] = bool(max_val >= threshold)

    # Second candidate: blank every position whose window overlaps the best one, search again.
    masked = res.copy()
    bx, by = max_loc
    masked[max(0, by - th + 1):by + th, max(0, bx - tw + 1):bx + tw] = -2.0
    _, second_val, _, second_loc = cv2.minMaxLoc(masked)
    if second_val > -2.0:
        out["second"] = _box(second_loc[0] + ox, second_loc[1] + oy, tw, th, second_val)
    floor = threshold if places_from is None else places_from
    if max_val >= floor:
        places = [best]
        # Every place at or above the threshold, non-overlapping, best first:
        # the best grey match may be a look-alike in other colours.
        while (second_val > -2.0 and second_val >= floor
               and len(places) < DETAIL_MAX_PLACES):
            places.append(_box(second_loc[0] + ox, second_loc[1] + oy, tw, th, second_val))
            sx, sy = second_loc
            masked[max(0, sy - th + 1):sy + th, max(0, sx - tw + 1):sx + tw] = -2.0
            _, second_val, _, second_loc = cv2.minMaxLoc(masked)
        out["places"] = places
    return out


def annotate_detail(img_bgr, detail):
    """Copy of `img_bgr` with the ROI (blue), best match (green found / red below
    threshold) and second candidate (yellow) drawn and labelled with their scores."""
    out = img_bgr.copy()
    font = cv2.FONT_HERSHEY_SIMPLEX

    def label(text, x, y, color):
        y = y - 6 if y > 18 else y + 18
        cv2.putText(out, text, (x, y), font, 0.6, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(out, text, (x, y), font, 0.6, color, 1, cv2.LINE_AA)

    if detail.get("roi"):
        x1, y1, x2, y2 = detail["roi"]
        cv2.rectangle(out, (x1, y1), (x2 - 1, y2 - 1), (255, 128, 0), 2)
    second = detail.get("second")
    if second:
        cv2.rectangle(out, (second["x"], second["y"]),
                      (second["x"] + second["w"], second["y"] + second["h"]), (0, 215, 255), 2)
        label(f"2nd {second['score']:.3f}", second["x"], second["y"], (0, 215, 255))
    best = detail.get("best")
    if best:
        color = (0, 200, 0) if detail.get("found") else (0, 0, 255)
        cv2.rectangle(out, (best["x"], best["y"]),
                      (best["x"] + best["w"], best["y"] + best["h"]), color, 2)
        label(f"{best['score']:.3f} {'>=' if detail.get('found') else '<'} {detail['threshold']:.2f}",
              best["x"], best["y"], color)
    return out
