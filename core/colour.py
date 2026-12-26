"""How far the colours at a place differ between a BGR patch and a BGR frame.

Template matching is done in grey, and shapes repeat in other colours (the
silver and green bars on Cards, whole cards; features/agent_jobs.py
`scroll_until`). At a place a grey match found, this measures the colour
difference: both pictures are blurred 5x5, the per-pixel maximum channel
difference is averaged over 8x8 px blocks, and the largest block mean is kept,
taking the smallest value over sub-pixel alignments (dx -1, 0, 1; dy -1, -0.5,
0, 0.5, 1).
"""
import cv2
import numpy as np

BLUR = (5, 5)
BLOCK = 8                            # 8x8 px blocks, half overlapping
SHIFTS = tuple((dx, dy) for dx in (-1, 0, 1)
               for dy in (-1.0, -0.5, 0.0, 0.5, 1.0))
PAD = 2                              # px of frame kept around the place for the shifts


def colour_diff(patch, frame, x, y):
    """The worst-block colour difference between BGR `patch` and BGR `frame`
    at place `(x, y)` (the patch's top-left in the frame), or None when it
    cannot be computed: no image, not 3-channel BGR, smaller than a block, or
    the patch does not fit inside the frame."""
    if patch is None or frame is None:
        return None
    if (getattr(patch, "ndim", 0) != 3 or patch.shape[2] != 3
            or getattr(frame, "ndim", 0) != 3 or frame.shape[2] != 3):
        return None
    h, w = patch.shape[:2]
    if w <= BLOCK or h <= BLOCK:
        return None
    fh, fw = frame.shape[:2]
    if x < 0 or y < 0 or x + w > fw or y + h > fh:
        return None
    p = cv2.blur(patch.astype(np.float32), BLUR)
    padded = cv2.copyMakeBorder(frame, PAD, PAD, PAD, PAD, cv2.BORDER_REPLICATE)
    region = padded[y:y + h + 2 * PAD, x:x + w + 2 * PAD].astype(np.float32)
    best = None
    for dx, dy in SHIFTS:
        matrix = np.float32([[1, 0, -(PAD + dx)], [0, 1, -(PAD + dy)]])
        moved = cv2.warpAffine(region, matrix, (w, h), flags=cv2.INTER_LINEAR,
                               borderMode=cv2.BORDER_REPLICATE)
        diff = cv2.absdiff(cv2.blur(moved, BLUR), p).max(2)
        blocks = cv2.blur(diff, (BLOCK, BLOCK))
        half = BLOCK // 2
        value = float(blocks[half:-half, half:-half].max())
        if best is None or value < best:
            best = value
    return best
