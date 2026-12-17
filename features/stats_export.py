# features/stats_export.py - in-game "Export Stats To JSON", read via the clipboard
"""Main menu -> Stats -> scroll to the bottom -> "Export Stats To JSON" (two
taps: the first arms the button, the second copies the JSON to the Android
clipboard), then read the clipboard over the emulator's gRPC endpoint
(core/emu_grpc.py getClipboard) and save it under temp/stats_export/.

Verified live 2026-12-17 (v2.2.64, frames in tests/data/stats_export/):
- the Stats page opens scrolled to where it was left; the button sits below
  the last row (about (124,1064) when scrolled to the bottom);
- the armed button turns orange (BGR ~61,131,229 against ~67,57,177);
- after the copy Android 14 shows a clipboard preview bubble over the bottom
  left corner (Craft and pin buttons) and the status bar for 3-4 s, and each
  gRPC read shows a "Shell pasted from your clipboard" toast. The close X at
  (550,1512) is not covered, so the way back needs no wait.

A sentinel is written to the clipboard before the export, so an old
clipboard (an earlier export) never passes for a fresh one.

What the export holds (283 keys under `stats`, plus `time` and `version`):
derived multipliers and chances (game_speed_multi, experience_multi,
pickaxe_damage, ...), level arrays (regular_upgrades_array, contracts_array,
gem_upgrades_array, workshop_array, pet_array, relics_array, ...),
current_floor and obelisk_level. It holds no balances: no ores, bars, gold,
gems or XP. `time` is UTC days since 1899-12-30 (GameMaker's date format).

Callers hold the action lock (this navigates).
"""
import datetime as _dt
import json
import time
import uuid
from pathlib import Path

import numpy as np

from config.json_store import atomic_write_json
from features import floors, ui_nav

MAIN_MENU_TPL = "workflows/menu/main_menu_tpl.png"
MAIN_MENU_ROI = (375, 1451, 528, 1574)
STATS_TILE_TPL = "workflows/menu/misc/stats_tile_tpl.png"   # misc/stats_tpl.png is an older crop that no longer matches
STATS_TILE_ROI = (60, 1100, 300, 1320)
STATS_HEADER_TPL = "workflows/menu/misc/stats_header_tpl.png"   # "View a summary of all your stats here!"
STATS_HEADER_ROI = (150, 100, 750, 160)
EXPORT_TPL = "workflows/menu/misc/export_stats_json_tpl.png"
EXPORT_ROI = (0, 150, 450, 1340)
THRESHOLD = 0.85

SCROLL_AREA = (60, 300, 660, 1300)   # the left list; the right column scrolls on its own
SCROLL_DISTANCE, SCROLL_MS = 950, 300
MAX_SCROLLS = 12                     # 7 swipes reached the bottom from the top (2026-12-17)
ARMED_MIN_GREEN = 100                # mean green on the button: ~57 idle, ~131 armed
CLIPBOARD_WAIT_S = 5.0

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = BASE_DIR / "temp" / "stats_export"
_GM_EPOCH = _dt.datetime(1899, 12, 30, tzinfo=_dt.timezone.utc)


class ExportError(RuntimeError):
    pass


def _gray(img):
    return floors._gray(img) if img is not None and img.ndim == 3 else img


def _find(img, tpl, roi):
    if img is None:
        return {"found": False, "score": 0.0}
    return floors._found(_gray(img), tpl, roi, THRESHOLD)


def is_armed(img, match) -> bool:
    """The export button at `match` is orange (armed), from a colour frame."""
    if img is None or img.ndim != 3 or not match.get("found"):
        return False
    cx, cy = int(match["cx"]), int(match["cy"])
    patch = img[max(cy - 20, 0):cy + 20, max(cx - 70, 0):cx + 70]
    return patch.size > 0 and float(np.mean(patch[:, :, 1])) >= ARMED_MIN_GREEN


def parse_export(text: str) -> dict:
    """The export JSON, or ExportError when `text` is not one."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ExportError(f"clipboard is not JSON ({exc})") from None
    if not isinstance(data, dict) or not isinstance(data.get("stats"), dict) or not data["stats"]:
        raise ExportError("clipboard JSON has no stats object")
    return data


def export_time(data: dict):
    """The export's `time` as an aware UTC datetime, or None."""
    try:
        return _GM_EPOCH + _dt.timedelta(days=float(data.get("time")))
    except (TypeError, ValueError, OverflowError):
        return None


def summarize(data: dict) -> dict:
    """Headline values for the log and the dashboard."""
    st = data.get("stats", {})

    def levels(key):
        v = st.get(key)
        return int(sum(x for x in v if isinstance(x, (int, float)) and not isinstance(x, bool))) if isinstance(v, list) else None

    when = export_time(data)
    return {
        "version": data.get("version"),
        "exported_utc": when.isoformat(timespec="seconds") if when else None,
        "game_speed_multi": st.get("game_speed_multi"),
        "current_floor": st.get("current_floor"),
        "obelisk_level": st.get("obelisk_level"),
        "xp_level_cap": st.get("xp_level_cap"),
        "pickaxe_damage": st.get("pickaxe_damage"),
        "contract_levels": levels("contracts_array"),
        "upgrade_levels": levels("regular_upgrades_array"),
        "gem_upgrade_levels": levels("gem_upgrades_array"),
        "keys": len(st),
    }


def save(data: dict, now=None, out_dir=None) -> Path:
    """Write the export to stats_<local time>.json and latest.json (atomic)."""
    out = Path(out_dir) if out_dir else OUT_DIR
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now if now is not None else time.time()))
    path = out / f"stats_{stamp}.json"
    atomic_write_json(path, data)
    atomic_write_json(out / "latest.json", data)
    return path


class GrpcClipboard:
    """The emulator's clipboard over gRPC (the device the bot is bound to)."""

    def __init__(self, device=None):
        from core import emu_grpc
        if device is None:
            from core.adb_helper import get_active_device
            device = get_active_device()
        self._client = emu_grpc.get_client(device)

    def get(self) -> str:
        return self._client.get_clipboard()

    def set(self, text: str):
        self._client.set_clipboard(text)


def _poll(screen, sleep, pred, timeout_s, step_s=0.25, cancelled=None):
    deadline = time.monotonic() + timeout_s
    img = None
    while True:
        img = screen()
        if img is not None and pred(img):
            return img, True
        if time.monotonic() >= deadline or (cancelled and cancelled()):
            return img, False
        sleep(step_s)


def _wait_clipboard(clipboard, sentinel, sleep, timeout_s, cancelled=None):
    deadline = time.monotonic() + timeout_s
    last_error = "clipboard unchanged"
    while True:
        text = clipboard.get()
        if text and text != sentinel:
            try:
                return parse_export(text)
            except ExportError as exc:
                last_error = str(exc)
        if time.monotonic() >= deadline or (cancelled and cancelled()):
            raise ExportError(f"no export on the clipboard after {timeout_s:.0f} s ({last_error})")
        sleep(0.25)


def _navigate_and_export(screen, tap, swipe, sleep, log, cancelled):
    img = screen()
    m = _find(img, MAIN_MENU_TPL, MAIN_MENU_ROI)
    if not m["found"]:
        raise ExportError(f"main menu button not found (score={m['score']:.3f})")
    tap(m["cx"], m["cy"])
    img, ok = _poll(screen, sleep, lambda i: _find(i, STATS_TILE_TPL, STATS_TILE_ROI)["found"], 2.0, cancelled=cancelled)
    if not ok:
        raise ExportError("Stats tile not found on the main menu")
    m = _find(img, STATS_TILE_TPL, STATS_TILE_ROI)
    tap(m["cx"], m["cy"])
    img, ok = _poll(screen, sleep, lambda i: _find(i, STATS_HEADER_TPL, STATS_HEADER_ROI)["found"], 2.5, cancelled=cancelled)
    if not ok:
        raise ExportError("Stats page did not open")
    button = _find(img, EXPORT_TPL, EXPORT_ROI)
    scrolls = 0
    while not button["found"]:
        if scrolls >= MAX_SCROLLS or (cancelled and cancelled()):
            raise ExportError(f"export button not found after {scrolls} scrolls")
        swipe(SCROLL_AREA, SCROLL_DISTANCE, SCROLL_MS)
        scrolls += 1
        sleep(0.6)                      # the list coasts after the release
        img = screen()
        if img is None or not _find(img, STATS_HEADER_TPL, STATS_HEADER_ROI)["found"]:
            raise ExportError("left the Stats page while scrolling")
        button = _find(img, EXPORT_TPL, EXPORT_ROI)
    sleep(0.4)                          # let the coast stop before tapping the button
    img = screen()
    button = _find(img, EXPORT_TPL, EXPORT_ROI)
    if not button["found"]:
        raise ExportError("export button moved after scrolling")
    if not is_armed(img, button):
        tap(button["cx"], button["cy"])            # first tap arms it
        img, ok = _poll(screen, sleep, lambda i: is_armed(i, _find(i, EXPORT_TPL, EXPORT_ROI)), 1.5, cancelled=cancelled)
        if not ok:
            raise ExportError("export button did not arm")
        button = _find(img, EXPORT_TPL, EXPORT_ROI)
    tap(button["cx"], button["cy"])                # second tap copies the JSON
    log(f"[STATS] export tapped after {scrolls} scroll(s)")


def export(screen, tap, swipe, sleep, log, cancelled=None, clipboard=None, now=None, out_dir=None):
    """Run the export and save it. Returns {"ok", "path", "summary", "error",
    "ended_on"}: "ok" is the export (read and saved), "ended_on" the page the
    way back reached ("mine" normally). Starts and ends on the mine; never
    taps on a screen it does not know."""
    result = {"ok": False, "path": None, "summary": None, "error": None, "ended_on": None}
    page = ui_nav.where(screen())
    if page != "mine":
        page = ui_nav.back_to_mine(screen, tap, sleep, log)
        if page != "mine":
            result["error"] = f"not on the mine ({page})"
            return result
    try:
        clipboard = clipboard or GrpcClipboard()
        sentinel = f"obelisk-stats-export-{uuid.uuid4().hex}"
        clipboard.set(sentinel)
    except Exception as exc:
        result["error"] = f"clipboard unavailable ({type(exc).__name__}: {exc})"
        return result
    try:
        _navigate_and_export(screen, tap, swipe, sleep, log, cancelled)
        data = _wait_clipboard(clipboard, sentinel, sleep, CLIPBOARD_WAIT_S, cancelled)
        path = save(data, now=now, out_dir=out_dir)
        result.update(ok=True, path=str(path), summary=summarize(data))
    except Exception as exc:
        result["error"] = str(exc) if isinstance(exc, ExportError) else f"{type(exc).__name__}: {exc}"
    finally:
        # Never let the way back replace the result; report where it ended.
        try:
            page = ui_nav.where(screen())
            if page != "mine":
                page = ui_nav.back_to_mine(screen, tap, sleep, log)
        except Exception as exc:
            page = f"unknown ({type(exc).__name__}: {exc})"
        result["ended_on"] = page
        if page != "mine":
            log(f"[STATS] did not get back to the mine (ended on {page})")
    return result


def latest_path():
    path = OUT_DIR / "latest.json"
    return path if path.is_file() else None

