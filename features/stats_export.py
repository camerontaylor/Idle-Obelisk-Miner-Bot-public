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


# Owner 2026-12-17: GAME_SPEED (the phase timing's auto-fire period, 1250 ms /
# speed; docs/AUTOPLAY.md "When the game speed changes") is set from the
# period measured on the mine after each export, not from the export: the
# export's game_speed_multi read 2.2248 while the menu showed 2.26 and the
# auto-fire clears were 553.8 ms apart (2.257x) at 13:43; at 18:18 it read
# 2.2572 against 553.5 ms. It can lag, cause unknown. Both values are logged.
AUTO_FIRE_BASE_MS = 1250.0
GAME_SPEED_MIN, GAME_SPEED_MAX = 1.0, 10.0       # the GAME_SPEED setting's bounds
MEASURE_S = 12.0                                  # ~21 clears at 2.26x
MEASURE_MIN_CLEARS = 8
MEASURE_RATIO = (0.97, 1.08)                      # measured / export speed accepted (2026-12-17: 1.016)
GAP_TOLERANCE = 0.15                              # a gap off a whole number of periods by more: noise
# The bar rises in ~18 ms steps over most of a tick, so its rise implies the
# period on its own. FILL_SHARE: the 0.2 -> 0.8 reading rate against the
# clear period, calibrated live 2026-12-17 (554 ms clears read as a 604-609
# ms rise at 1.0, so 0.78 for a ratio of 1).
FILL_SHARE = 0.78
RISE_LOW, RISE_HIGH = (0.15, 0.35), (0.65, 0.85)   # per tick: first reading in LOW, last in HIGH
FILL_RATIO = (0.75, 1.35)                         # clear period / fill-rate period accepted


def measure_period(screen, seconds=MEASURE_S, clock=time.monotonic, read_fill=None, cancelled=None):
    """The auto-fire period in ms from the timer bar on the mine (read only:
    fresh frames, no taps), or (None, reason). A clear is the bar falling by
    more than half; its time is the midpoint of the frames around it. The
    period is the least-squares slope of clear time against tick number
    (missed clears count as whole ticks). Returns (period_ms, clears)."""
    if read_fill is None:
        from features.hold_phase import read_fill
    clears, rates, prev, deadline = [], [], None, clock() + seconds
    low = high = None                       # this tick's rise: (ts, fill) near 0.2 and near 0.8

    def close_tick():
        if low and high and high[0] > low[0] and high[1] > low[1]:
            rates.append((high[1] - low[1]) / (high[0] - low[0]))   # bar fraction per second
    while clock() < deadline:
        if cancelled and cancelled():
            return None, "cancelled"
        img = screen()
        ts = clock()
        fill = read_fill(img) if img is not None else None
        if fill is not None and prev is not None and fill < prev[1] - 0.5:
            clears.append((prev[0] + ts) / 2.0)
            close_tick()
            low = high = None
        if fill is not None:
            if low is None and RISE_LOW[0] <= fill <= RISE_LOW[1]:
                low = (ts, fill)
            if low is not None and RISE_HIGH[0] <= fill <= RISE_HIGH[1]:
                high = (ts, fill)
        prev = (ts, fill) if fill is not None else None
    if len(clears) < MEASURE_MIN_CLEARS:
        return None, f"{len(clears)} clear(s) seen (auto-fire bar not readable?)"
    gaps = sorted(b - a for a, b in zip(clears, clears[1:]))
    base = gaps[len(gaps) // 2]
    if base <= 0:
        return None, "no spacing between clears"
    # Tick numbers gap by gap (a missed clear is a gap of two): the median
    # gap is only as exact as the frame spacing, so measuring every clear
    # from the first one against it would add the error up over the window.
    ticks, worst = [0], 0.0
    for a, b in zip(clears, clears[1:]):
        steps = round((b - a) / base)
        worst = max(worst, abs((b - a) / base - steps))
        if steps < 1:
            return None, "two clears inside one period"
        ticks.append(ticks[-1] + steps)
    if worst > GAP_TOLERANCE:
        return None, f"irregular clears (a gap {worst:.2f} of a period off)"
    n = len(ticks)
    mk, mc = sum(ticks) / n, sum(clears) / n
    slope = sum((k - mk) * (c - mc) for k, c in zip(ticks, clears)) / sum((k - mk) ** 2 for k in ticks)
    if len(rates) < MEASURE_MIN_CLEARS // 2:
        return None, "bar rise not readable"
    rates.sort()
    fill_period = 1.0 / (FILL_SHARE * rates[len(rates) // 2])   # the rise takes FILL_SHARE of a period
    if not FILL_RATIO[0] <= slope / fill_period <= FILL_RATIO[1]:
        return None, (f"clears {slope * 1000:.0f} ms apart but the bar fills like a "
                      f"{fill_period * 1000:.0f} ms period (hidden clears?)")
    return slope * 1000.0, n


def sync_game_speed(summary, measured, log, patch=None, settings=None, floor=None):
    """Log the export's game speed beside the measured one and set
    GAME_SPEED, the overall speed (World 1 and 2), from the measurement on
    `floor` without that floor's modifiers (saved to user_settings.json and applied
    live, like the dashboard's patch). `measured` is measure_period()'s
    (period_ms, clears) or (None, reason). Returns the new value or None."""
    if settings is None:
        import config.settings as settings
    try:
        export_speed = round(float((summary or {}).get("game_speed_multi")), 4)
    except (TypeError, ValueError):
        export_speed = None
    current = float(getattr(settings, "GAME_SPEED", 0.0) or 0.0)
    period_ms, info = measured if measured else (None, "not measured")
    head = f"[STATS] game speed: export {export_speed if export_speed is not None else '?'}"
    if period_ms is None or period_ms <= 0:
        log(f"{head}, measured - ({info}); GAME_SPEED {current:g} unchanged")
        return None
    speed = round(AUTO_FIRE_BASE_MS / period_ms, 2)       # the menu shows two decimals
    head += f", measured {speed:g} ({period_ms:.1f} ms over {info} clears)"
    if not GAME_SPEED_MIN <= speed <= GAME_SPEED_MAX:
        log(f"{head}; outside {GAME_SPEED_MIN}-{GAME_SPEED_MAX}, GAME_SPEED {current:g} unchanged")
        return None
    if export_speed and not MEASURE_RATIO[0] <= speed / export_speed <= MEASURE_RATIO[1]:
        log(f"{head}; {speed / export_speed:.3f}x the export (expected {MEASURE_RATIO[0]}-{MEASURE_RATIO[1]}), "
            f"GAME_SPEED {current:g} unchanged")
        return None
    if not bool(getattr(settings, "STATS_EXPORT_GAME_SPEED", True)):
        log(f"{head}; STATS_EXPORT_GAME_SPEED off, GAME_SPEED {current:g} unchanged")
        return None
    from features import ore_map
    factor = ore_map.speed_factor(floor)
    if factor is None:
        log(f"{head}; the floor is unknown, GAME_SPEED {current:g} unchanged")
        return None
    speed = round(AUTO_FIRE_BASE_MS / period_ms / factor, 2)
    head += f", overall {speed:g} (floor {floor} runs at {factor:g}x)"
    if not GAME_SPEED_MIN <= speed <= GAME_SPEED_MAX:
        log(f"{head}; outside {GAME_SPEED_MIN}-{GAME_SPEED_MAX}, GAME_SPEED {current:g} unchanged")
        return None
    if abs(speed - current) > 0.01 * current and any(
            abs(AUTO_FIRE_BASE_MS / period_ms / f - current) <= 0.01 * current for f in ore_map.SPEED_FACTORS):
        log(f"{head}; that is GAME_SPEED {current:g} on another kind of floor (floor misread?), unchanged")
        return None
    if abs(speed - current) < 0.005:
        log(f"{head}; GAME_SPEED {current:g} unchanged")
        return None
    if patch is None:
        from web.config_api import patch_settings as patch
    patch({"transmute_hold": {"GAME_SPEED": speed}}, source="stats export")
    log(f"{head}; GAME_SPEED {current:g} -> {speed:g}"
        + (f" (period {AUTO_FIRE_BASE_MS / current:.0f} -> {AUTO_FIRE_BASE_MS / speed:.0f} ms)" if current else ""))
    return speed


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

