# core/rotate.py - numbered backups for files that are appended to
"""Rotate an appended file at max_bytes, keeping backups .1 through .keep."""
import os


def rotate(path, max_bytes, keep):
    """When path is at least max_bytes, shift .1..keep-1 up and rename path to .1."""
    try:
        if os.path.getsize(path) < max_bytes:
            return
    except OSError:
        return
    for i in range(keep - 1, 0, -1):
        src = f"{path}.{i}"
        if os.path.exists(src):
            os.replace(src, f"{path}.{i + 1}")
    os.replace(path, f"{path}.1")
