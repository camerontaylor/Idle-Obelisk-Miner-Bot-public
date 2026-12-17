"""Run the in-game stats export once, outside the bot (features/stats_export.py).

    uv run python tools/stats_export.py --device emulator-5554 --paused
    uv run python tools/stats_export.py --summary [FILE]   # no device: summarise a saved export

It taps the game, so run it only while the bot is paused ("Pause after
current", idle, action lock free); `--paused` is the confirmation. Taps are
zero-distance swipes of 120 ms over adb, screenshots are adb screencap, the
clipboard is read over the emulator's gRPC endpoint. Saves to
temp/stats_export/ like the workflow step and prints the summary.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _adb(device, *args, binary=False):
    import config.settings as s
    adb = os.environ.get("ADB") or getattr(s, "ADB", "adb")   # the bot's resolved adb (settings.py)
    out = subprocess.run([adb, "-s", device, *args], capture_output=True, timeout=15, check=True)
    return out.stdout if binary else out.stdout.decode("utf-8", "replace")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--device", help="adb serial of the emulator (emulator-<port>)")
    ap.add_argument("--paused", action="store_true", help="confirm the bot is paused and idle")
    ap.add_argument("--summary", nargs="?", const=True, help="summarise a saved export (default latest.json) and exit")
    args = ap.parse_args(argv)

    from features import stats_export as se
    if args.summary:
        path = se.OUT_DIR / "latest.json" if args.summary is True else Path(args.summary)
        print(json.dumps(se.summarize(json.loads(path.read_text())), indent=2))
        return 0
    if not args.device or not args.paused:
        ap.error("--device and --paused are required to run the export (it taps the game)")
    if os.environ.get("OBELISK_NO_DEVICE") == "1":
        ap.error("OBELISK_NO_DEVICE=1 is set")

    import cv2
    import numpy as np

    def screen():
        png = _adb(args.device, "exec-out", "screencap", "-p", binary=True)
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
        if img is None or img.shape[:2] != (1600, 900):
            return None
        return img

    def tap(x, y):
        x, y = int(x), int(y)
        _adb(args.device, "shell", "input", "swipe", str(x), str(y), str(x), str(y), "120")

    def swipe(area, distance, ms):
        x1, y1, x2, y2 = area
        cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        _adb(args.device, "shell", "input", "swipe", str(cx), str(cy + distance // 2),
             str(cx), str(cy - distance // 2), str(int(ms)))

    def log(message):
        print(time.strftime("%H:%M:%S"), message, flush=True)

    from features import ui_nav
    page = ui_nav.where(screen())
    if page != "mine":       # someone may be in the game by hand: never close their page
        log(f"not on the mine ({page}): nothing tapped")
        return 2
    result = se.export(screen, tap, swipe, time.sleep, log, clipboard=se.GrpcClipboard(args.device))
    print(json.dumps(result, indent=2, default=str))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
