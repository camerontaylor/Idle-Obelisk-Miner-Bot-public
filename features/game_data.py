# features/game_data.py - the shared game data: stats export and Currencies balances
"""One place for the data the bot collects about the account, so one grab
serves every reader (owner 2026-12-19: "consolidate data collection so that
single data grabs are shared between places that use it").

Two sources:

  stats export   temp/stats_export/latest.json, written by the `stats_export`
                 workflow (features/stats_export.py, hourly). Levels and
                 counts of what was bought (upgrade arrays, statues, vein
                 research); no balances. Parsed once per file change.
  Currencies     the HUD cart panel (features/currency_panel.py): ore, bar,
                 vein, chest and star balances. Published to
                 state.currency_panel with one timestamp per tab
                 (state.currency_panel_tab_ts), so a reader asks for "no
                 older than N s" and a fresh read from someone else counts.
                 Between two scans the mine's own resource panel updates
                 single values (`note_totals`, owner 2026-12-31), each with
                 a timestamp of its own.

Gold, gems and XP come off the mine HUD once a second (`hud_detect`).

Readers: the targets (features/targets.py: met/short of each cost, done from
the export), the Craft + Buy sale (features/econ.py: World 2 bars), star
chasing (features/zodiac.py: star levels), the `read_currency_panel` step
(`max_age_s`: skip the panel while the tabs are fresh).

Missing means unknown: every getter returns None for data that is absent,
stale or from a failed read, never 0.
"""
import fnmatch
import json
import os
import time
from pathlib import Path

import config.app_state as state
import config.settings as s
from core.two_reads import TwoReads

# --- prestige cutoff ----------------------------------------------------------

def prestiged_at():
    """When the game last prestiged (features/run_tracker.py), 0.0 if unknown.
    Owner 2026-12-19: any data read before it counts as missing."""
    try:
        from features import run_tracker
        return run_tracker.prestiged_at()
    except Exception:
        return 0.0


def after_prestige(ts):
    """True when a read taken at `ts` is newer than the last prestige."""
    return bool(ts) and float(ts) >= prestiged_at()


# --- stats export -----------------------------------------------------------

_EXPORT_PATH = None          # tests set a path; None = temp/stats_export/latest.json
_export_cache = {"mtime": None, "data": None, "taken": None}


def export_path():
    return _EXPORT_PATH if _EXPORT_PATH is not None else Path(s.TEMP_DIR) / "stats_export" / "latest.json"


def export():
    """The latest stats export ({"stats": {...}, "time", "version"}) or None,
    re-read only when the file changes. None under OBELISK_NO_DEVICE unless a
    test set _EXPORT_PATH (tests must not read the live export)."""
    if _EXPORT_PATH is None and os.environ.get("OBELISK_NO_DEVICE"):
        return None
    path = export_path()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return None
    if _export_cache["mtime"] != mtime:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return None
        _export_cache.update(mtime=mtime, data=data if isinstance(data, dict) else None,
                             taken=_taken_at(data, mtime))
    if not after_prestige(_export_cache.get("taken")):
        return None              # taken before the last prestige: missing
    return _export_cache["data"]


def _taken_at(data, mtime):
    """When the export was taken: its own `time` (GameMaker days, UTC), else
    the file time."""
    try:
        from features import stats_export
        when = stats_export.export_time(data) if isinstance(data, dict) else None
        if when is not None:
            return when.timestamp()
    except Exception:
        pass
    return mtime


def export_age_s(now=None):
    """Seconds since the usable export was taken, or None (none, or taken
    before the last prestige)."""
    if export() is None:
        return None
    return max(0.0, (now if now is not None else time.time()) - float(_export_cache["taken"] or 0.0))


def ensure_export(max_age_s, screen, tap, sleep, log=None, cancelled=None):
    """Owner 2026-12-19: run the stats export now when a workflow needs its
    data and the usable export is missing, from before the last prestige or
    older than max_age_s. The caller holds the action lock and is on the mine.
    Returns True when a usable export is there afterwards."""
    age = export_age_s()
    if age is not None and age <= float(max_age_s):
        return True
    from core.scroll import scroll
    from features import stats_export

    def swipe(area, distance, duration_ms):
        if not scroll("up", area=area, distance=distance, duration_ms=duration_ms):
            raise stats_export.ExportError("scroll failed")
    why = "none usable" if age is None else f"{int(age)} s old"
    if log:
        log(f"[STATS] export needed ({why}, wanted within {int(max_age_s)} s); exporting now")
    try:
        result = stats_export.export(screen, tap, swipe, sleep, log or (lambda m: None), cancelled=cancelled)
    except Exception as exc:
        if log:
            log(f"[STATS] on-demand export failed: {type(exc).__name__}: {exc}")
        return False
    if not result.get("ok") and log:
        log(f"[STATS] on-demand export failed: {result.get('error')}")
    return export_age_s() is not None


def export_with_mtime():
    """(export, mtime) from one cache state, so a caller caching something
    derived from the export never files old data under a newer mtime."""
    data = export()
    return (data, _export_cache["mtime"]) if data is not None else (None, None)


def export_permanent_with_mtime():
    """(export, mtime) for values a prestige does not reset (star levels, the
    bought level caps): an export taken before the last prestige still counts,
    where export() withholds it. (None, None) when none was read at all."""
    data = export()
    if data is None and not (_EXPORT_PATH is None and os.environ.get("OBELISK_NO_DEVICE")):
        data = _export_cache["data"]     # just read by export(), only too old for run values
    return (data, _export_cache["mtime"]) if data is not None else (None, None)


def export_permanent():
    """The export even when it predates the last prestige; see
    export_permanent_with_mtime."""
    return export_permanent_with_mtime()[0]


def export_value(key, permanent=False):
    """One value of the export's `stats`: "name", "name[index]" for an array
    entry, or "statue_*_set2>=1" for how many of the matching values reach the
    number. A number (float) or None when absent or not a number.
    `permanent`: a prestige does not reset the value, so an export from before
    the last one still counts."""
    data = export_permanent() if permanent else export()
    if not data:
        return None
    name, index = str(key).strip(), None
    if ">=" in name:
        pattern, _, least = name.partition(">=")
        found = [v for k, v in (data.get("stats") or {}).items() if fnmatch.fnmatchcase(k, pattern)]
        if not found or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in found):
            return None
        return float(sum(v >= float(least) for v in found))
    if name.endswith("]") and "[" in name:
        name, _, rest = name.partition("[")
        try:
            index = int(rest[:-1])
        except ValueError:
            return None
    value = (data.get("stats") or {}).get(name)
    if index is not None:
        if not isinstance(value, list) or not 0 <= index < len(value):
            return None
        value = value[index]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def reset_export_cache():
    _export_cache.update(mtime=None, data=None, taken=None)


# --- Currencies panel balances ---------------------------------------------

def tab_ts(tab):
    """When `tab` was last read without error (epoch seconds), 0.0 if never
    or before the last prestige (owner 2026-12-19: then it counts as missing)."""
    ts = float((getattr(state, "currency_panel_tab_ts", None) or {}).get(tab, 0.0) or 0.0)
    return ts if after_prestige(ts) else 0.0


def tab_age_s(tab, now=None):
    """Seconds since `tab` was last read without error, or None."""
    ts = tab_ts(tab)
    if ts <= 0:
        return None
    return max(0.0, (now if now is not None else time.time()) - ts)


def tab_fresh(tab, max_age_s, now=None):
    age = tab_age_s(tab, now)
    return age is not None and age <= float(max_age_s)


def stale_tabs(tabs, max_age_s, now=None):
    """The tabs of `tabs` that are older than max_age_s (or never read).
    After a failed scan every tab counts as stale: panel_value trusts no
    balance until a good read, so a fresh-looking tab must be read again."""
    if getattr(state, "currency_panel_last_error", ""):
        return list(tabs)
    return [tab for tab in tabs if not tab_fresh(tab, max_age_s, now)]


def invalidate(tabs=None):
    """Forget when `tabs` (None = every tab) were read: a purchase spent from
    them, so the next reader reads the panel again instead of sharing a
    balance from before the purchase."""
    with state.currency_panel_lock:
        stamps = dict(getattr(state, "currency_panel_tab_ts", None) or {})
        for tab in (list(stamps) if tabs is None else tabs):
            stamps.pop(tab, None)
        state.currency_panel_tab_ts = stamps
        state.currency_panel_value_ts = {key: ts for key, ts in state.currency_panel_value_ts.items()
                                         if tabs is not None and key[0] not in tabs}
        # A frame captured before the purchase may still be on its way to note_totals.
        from features.currency_panel import READABLE
        now = time.time()
        state.currency_panel_spent_ts = {**state.currency_panel_spent_ts,
                                         **{tab: now for tab in (READABLE if tabs is None else tabs)}}


def note_totals(readings, ts):
    """Record single balances read off the mine: `readings` is {(tab, slug,
    field): value}, `ts` when the frame's capture began. Only a value that
    differs is written; an equal one only becomes fresh again. A reading older
    than the tab's last scan or purchase is ignored. Returns the keys that changed."""
    changed = []
    with state.currency_panel_lock:
        seen = getattr(state, "currency_panel_seen_ts", None) or {}
        stamps = dict(state.currency_panel_value_ts)
        panel = getattr(state, "currency_panel", None) or {}
        for key, value in readings.items():
            tab, slug, field = key
            if ts <= max(seen.get(tab, 0.0), stamps.get(key, 0.0), state.currency_panel_spent_ts.get(tab, 0.0)):
                continue
            stamps[key] = float(ts)
            row = (panel.get(tab) or {}).get(slug)
            if (row if field == "value" else (row or {}).get(field)) == value:
                continue
            # Readers hold on to the published dicts, so none is changed in place.
            row = float(value) if field == "value" else {"ore": None, "bars": None, **(row or {}),
                                                         field: float(value)}
            panel = {**panel, tab: {**(panel.get(tab) or {}), slug: row}}
            changed.append(key)
        state.currency_panel_value_ts = stamps
        if changed:
            state.currency_panel = panel
    return changed


def recorded(tab, slug, field="value"):
    """The balance last stored, however old or spent from (None: never). Not
    for decisions; it only vouches for the size of a new reading."""
    row = ((getattr(state, "currency_panel", None) or {}).get(tab) or {}).get(slug)
    value = row.get(field) if isinstance(row, dict) else (row if field == "value" else None)
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def value_ts(tab, slug, field="value"):
    """When this balance was last read: off the mine since the tab's last scan,
    else with that scan. 0.0 if never, spent from since, or before the last
    prestige."""
    ts = float(state.currency_panel_value_ts.get((tab, slug, field), 0.0))
    return ts if after_prestige(ts) else tab_ts(tab)


def live_ts(tab):
    """The newest read off the mine of any balance of `tab` in this run, 0.0
    without one."""
    return max((ts for key, ts in state.currency_panel_value_ts.items()
                if key[0] == tab and after_prestige(ts)), default=0.0)


def shows_old_run(tab):
    """True when a balance kept for `tab` was read before the last prestige
    (display: web/resources.py)."""
    seen = (getattr(state, "currency_panel_seen_ts", None) or {}).get(tab)
    stamps = [ts for key, ts in state.currency_panel_value_ts.items() if key[0] == tab]
    return any(not after_prestige(ts) for ts in stamps + ([seen] if seen else []))


def panel_value(tab, slug, field="value", max_age_s=None, now=None):
    """One balance of the Currencies panel: `field` "value" (chests, stars) or
    "ore"/"bars" (the ore tabs); None when unread, unparsed or (with
    max_age_s) stale."""
    with state.currency_panel_lock:              # the value and its timestamp from one write
        ts, scanned = value_ts(tab, slug, field), tab_ts(tab)
        row = ((getattr(state, "currency_panel", None) or {}).get(tab) or {}).get(slug)
    if ts <= 0:
        return None
    if max_age_s is not None and (time.time() if now is None else now) - ts > float(max_age_s):
        return None
    if ts == scanned and getattr(state, "currency_panel_last_error", ""):
        # The last scan failed: its rows, and an earlier read, are not trusted.
        # A value the mine showed since does not depend on that scan.
        return None
    value = row.get(field) if isinstance(row, dict) else (row if field == "value" else None)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _names():
    from features.currency_panel import TAB_ROWS
    out = {}
    for tab, rows in TAB_ROWS.items():
        for slug, display in rows:
            out.setdefault(display.lower(), (tab, slug))
    return out


# --- mine HUD: gold and gems ------------------------------------------------

GEMS_ROI = (540, 40, 670, 76)    # HUD gem count right of the gold box (2026-12-19 frames: 419, 495)
_hud = {}                        # {"gold": (value, ts), "gems": (value, ts)}
_hud_agreed = TwoReads()


def hud_detect(frame):
    """Watcher `hud_balances` (never a hit): gold, gems and XP off one mine
    frame, every second like the level and the resource totals (owner
    2026-12-31). In memory only; the once-a-minute sample in temp/metrics.csv
    is written by features/detect_level.py. A value needs two reads that
    agree. Follows the level detection switch."""
    if not getattr(state, "detect_level_enabled", True):
        return None
    from core.digit_reader import read_xp
    from features import detect_level, run_tracker
    img = frame.gray if frame.gray is not None else frame.img
    ts = float(frame.ts)
    read_hud(img, ts, agreed=_hud_agreed)
    xp, level = read_xp(img), detect_level.current_level(ts)
    if xp and level is not None:
        fits = [_hud_agreed.accept(key, value, ts) for key, value in zip(("xp", "xp_needed"), xp)]
        if all(fits):
            run_tracker.note_live_xp(level, xp[0], xp[1], ts)
    return None


def read_hud(img, now=None, agreed=None):
    """Read gold and gems off a mine frame and keep them (owner 2026-12-19:
    "gold and gems can be grabbed when levels are"). Unread values keep the
    earlier ones. `agreed` (a TwoReads): keep only what it accepts."""
    if img is None or getattr(img, "ndim", 0) not in (2, 3):
        # The level scan passes the cached gray frame (2026-12-19: gems read as
        # "?" live because only BGR frames were taken); both readers take gray.
        return {}
    from core.digit_reader import parse_amount, read_gold, read_xp_text
    now = time.time() if now is None else now
    out = {}
    gold = read_gold(img)
    text = read_xp_text(img, GEMS_ROI)
    gems = parse_amount(text) if text and "/" not in text else None
    for key, value in (("gold", gold), ("gems", gems)):
        if isinstance(value, (int, float)) and (agreed is None or agreed.accept(key, value, now)):
            _hud[key] = (float(value), now)
            out[key] = float(value)
    return out


def forget_hud(*keys):
    """Drop HUD balances a purchase just spent (e.g. "gold" after an Upgrades
    Buy), so no reader shares the pre-buy value until the next HUD read."""
    for key in keys:
        _hud.pop(key, None)


def hud_reading(key):
    """(value, ts) of the last gold or gems read, however old; (None, 0.0) if
    none. For display (web/resources.py); decisions use hud_value."""
    return _hud.get(key, (None, 0.0))


def hud_value(key, max_age_s=None, now=None):
    """Gold or gems from the last HUD read, or None (unread, stale, or read
    before the last prestige)."""
    value, ts = _hud.get(key, (None, 0.0))
    if value is None or not after_prestige(ts):
        return None
    if max_age_s is not None and (now if now is not None else time.time()) - ts > float(max_age_s):
        return None
    return value


def resource_source(name):
    """Where the panel shows a target cost: (tab, slug, field) or None.
    "Infernite" -> ("ores_w2", "infernite", "bars") (a cost names the bar),
    "Jungle veins" -> ("chests", "jungle_veins", "value"). Gems and gold are
    not on the panel."""
    key = str(name or "").strip().lower()
    if not key:
        return None
    hit = _names().get(key)
    if hit is None:
        return None
    from features.currency_panel import ORE_TABS
    tab, slug = hit
    return (tab, slug, "bars") if tab in ORE_TABS else (tab, slug, "value")


def balance(name, max_age_s=None, now=None):
    """The balance behind a cost name ("Infernite" bars, "Jungle veins",
    "gems" and "gold" from the mine HUD), or None (unread, stale or from
    before the last prestige)."""
    if str(name or "").strip().lower() in ("gems", "gold"):
        return hud_value(str(name).strip().lower(), max_age_s=max_age_s, now=now)
    src = resource_source(name)
    if src is None:
        return None
    tab, slug, field = src
    return panel_value(tab, slug, field, max_age_s=max_age_s, now=now)


def last_reading(name):
    """(value, ts) of the balance behind a cost name as last read, however old,
    spent from or from before the last prestige; (None, 0.0) if never read.
    For display only: decisions use `balance`."""
    key = str(name or "").strip().lower()
    if key in ("gems", "gold"):
        from features import metrics
        entry = metrics.entry(key)
        sample = entry.get("value")
        known = isinstance(sample, (int, float)) and not isinstance(sample, bool)
        sampled = (float(sample), float(entry.get("ts") or 0.0)) if known else (None, 0.0)
        return max(hud_reading(key), sampled, key=lambda reading: reading[1])
    src = resource_source(name)
    if src is None:
        return None, 0.0
    with state.currency_panel_lock:              # the value and its timestamp from one write
        value = recorded(*src)
        ts = max(float(state.currency_panel_value_ts.get(src, 0.0)),
                 float((getattr(state, "currency_panel_seen_ts", None) or {}).get(src[0]) or 0.0))
    return (value, ts) if value is not None and ts else (None, 0.0)


def tabs_for(names):
    """The panel tabs that hold these cost names (in panel order)."""
    from features.currency_panel import READABLE
    tabs = {src[0] for src in (resource_source(n) for n in names) if src}
    return [tab for tab in READABLE if tab in tabs]


def refresh(tabs, max_age_s, screen, tap, sleep, log=None, cancelled=None):
    """Read the tabs of `tabs` that are older than max_age_s in one panel
    visit (the caller holds the action lock). Returns the tabs still stale
    afterwards ([] = every tab fresh). Fresh tabs are not read again: a read
    made by another workflow a moment ago is shared."""
    stale = stale_tabs(tabs, max_age_s)
    if not stale:
        return []
    from features import currency_panel
    currency_panel.scan(screen, tap, sleep, log, tabs=stale, cancelled=cancelled)
    return stale_tabs(tabs, max_age_s)
