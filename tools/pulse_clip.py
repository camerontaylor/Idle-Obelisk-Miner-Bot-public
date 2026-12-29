"""Lossless clips of the rock field and the bomb panel, for the detector of the
reactive Transmuter pulse (features/rock_frame.py, docs/TRANSMUTE_REACT_PLAN.md).

A clip is one xz stream: a JSON line (floor, note, frame times), then for every
frame its two crops as RGB bytes, XORed with the frame before. Nothing else of the
screen is kept: no names, balances or timers. Raw full-screen recordings (`.bin`:
time and sequence number, then 900 x 1600 RGB) are read too.
"""
import json
import lzma
import os
import struct
import zlib

import numpy as np

CROPS = ((125, 180, 705, 1000), (80, 1030, 720, 1450))     # rock field | bomb panel with the timer bar
RAW = 900 * 1600 * 3


def crop(rgb):
    return b"".join(rgb[y1:y2, x1:x2].tobytes() for x1, y1, x2, y2 in CROPS)


SIZE = sum((x2 - x1) * (y2 - y1) * 3 for x1, y1, x2, y2 in CROPS)


def pack(data):
    """A crop kept small in memory while recording (`save` takes either)."""
    return zlib.compress(data, 1)


def save(path, frames, floor=None, note="", preset=6):
    """frames: [(time, crop bytes or their pack())]."""
    last = np.zeros(SIZE, np.uint8)
    with lzma.open(path, "wb", preset=preset) as fh:
        head = {"floor": floor, "note": note, "ts": [round(t, 6) for t, _data in frames]}
        fh.write(json.dumps(head).encode() + b"\n")
        for _t, data in frames:
            now = np.frombuffer(data if len(data) == SIZE else zlib.decompress(data), np.uint8)
            fh.write((now ^ last).tobytes())
            last = now


def head(path):
    if path.endswith(".bin"):
        return {"floor": None, "note": "raw", "ts": []}
    with lzma.open(path, "rb") as fh:
        return json.loads(fh.readline())


def load(path):
    """(time, full-size RGB frame) of each frame, black outside the crops. The array
    is reused: copy what is kept."""
    if path.endswith(".bin"):
        with open(path, "rb") as fh:
            for _ in range(os.path.getsize(path) // (RAW + 16)):
                ts, _seq = struct.unpack("<dQ", fh.read(16))
                yield ts, np.frombuffer(fh.read(RAW), np.uint8).reshape(1600, 900, 3)
        return
    rgb, last = np.zeros((1600, 900, 3), np.uint8), np.zeros(SIZE, np.uint8)
    with lzma.open(path, "rb") as fh:
        for ts in json.loads(fh.readline())["ts"]:
            last = last ^ np.frombuffer(fh.read(SIZE), np.uint8)
            at = 0
            for x1, y1, x2, y2 in CROPS:
                shape = (y2 - y1, x2 - x1, 3)
                rgb[y1:y2, x1:x2] = last[at:at + np.prod(shape)].reshape(shape)
                at += np.prod(shape)
            yield ts, rgb
