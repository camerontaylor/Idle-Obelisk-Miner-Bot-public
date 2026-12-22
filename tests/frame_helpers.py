"""Build a Frame for detector and watch-list tests."""
from core.frames import Frame


def make_frame(img, ts=100.0, on_mine=True, gray=None, before=None):
    ts = float(ts)
    return Frame(img, gray, bool(on_mine), ts - 0.1 if before is None else float(before), ts)
