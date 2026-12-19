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

Readers: the targets (features/targets.py: met/short of each cost, done from
the export), the Craft + Buy sale (features/econ.py: World 2 bars), star
chasing (features/zodiac.py: star levels), the `read_currency_panel` step
(`max_age_s`: skip the panel while the tabs are fresh).

Missing means unknown: every getter returns None for data that is absent,
stale or from a failed read, never 0.
"""
import json
import os
import time
from pathlib import Path

import config.app_state as state
import config.settings as s

# --- stats export -----------------------------------------------------------

_EXPORT_PATH = None          # tests set a path; None = temp/stats_export/latest.json
_export_cache = {"mtime": None, "data": None}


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
        _export_cache.update(mtime=mtime, data=data if isinstance(data, dict) else None)
    return _export_cache["data"]


def export_with_mtime():
    """(export, mtime) from one cache state, so a caller caching something
    derived from the export never files old data under a newer mtime."""
    data = export()
    return (data, _export_cache["mtime"]) if data is not None else (None, None)


def export_mtime():
    """When the export file was written (epoch seconds), or None."""
    return export_with_mtime()[1]


def export_value(key):
    """One value of the export's `stats`: "name" or "name[index]" for an
    array entry. A number (float) or None when absent or not a number."""
    data = export()
    if not data:
        return None
    name, index = str(key).strip(), None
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
    _export_cache.update(mtime=None, data=None)


# --- Currencies panel balances ---------------------------------------------

def tab_ts(tab):
    """When `tab` was last read without error (epoch seconds), 0.0 if never."""
    return float((getattr(state, "currency_panel_tab_ts", None) or {}).get(tab, 0.0) or 0.0)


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
    stamps = dict(getattr(state, "currency_panel_tab_ts", None) or {})
    for tab in (list(stamps) if tabs is None else tabs):
        stamps.pop(tab, None)
    state.currency_panel_tab_ts = stamps


def panel_value(tab, slug, field="value", max_age_s=None, now=None):
    """One balance of the Currencies panel: `field` "value" (chests, stars) or
    "ore"/"bars" (the ore tabs); None when unread, unparsed or (with
    max_age_s) stale."""
    if max_age_s is not None and not tab_fresh(tab, max_age_s, now):
        return None
    if tab_ts(tab) <= 0 or getattr(state, "currency_panel_last_error", ""):
        # The last scan failed: its rows, and an earlier read, are not trusted.
        return None
    row = ((getattr(state, "currency_panel", None) or {}).get(tab) or {}).get(slug)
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
    tab, slug = hit
    return (tab, slug, "bars") if tab in ("ores_w1", "ores_w2") else (tab, slug, "value")


def balance(name, max_age_s=None, now=None):
    """The balance behind a cost name ("Infernite" bars, "Jungle veins"), or
    None (not on the panel, unread or stale)."""
    src = resource_source(name)
    if src is None:
        return None
    tab, slug, field = src
    return panel_value(tab, slug, field, max_age_s=max_age_s, now=now)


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
