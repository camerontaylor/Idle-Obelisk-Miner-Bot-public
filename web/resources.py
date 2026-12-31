# web/resources.py - data of the dashboard's Resources tab (GET /api/resources)
"""The account's balances as the bot last read them, with the game's names and
icons (web/static/images/game/, cut by tools/cut_resource_icons.py).

Read-only and passive: it shows what other readers already stored and never
opens a menu. Unlike features/game_data.py, which returns nothing for a value a
decision must not rely on (older than a purchase, a prestige or a failed scan),
this shows the last value with its age.

Sources:
  Currencies panel   state.currency_panel, one read time per tab; single
                     values are newer when the mine's resource panel showed
                     them since (`live_age_s`: the newest of the tab)
  gold, gems         the level scan and the metrics (features/metrics.py)
  level, XP          state.current_level, features/run_tracker.py
  bomb charges       the bomb panel reads in the metrics
  star levels        the stats export
"""
import time

import config.app_state as state

# Bomb panel order, with the names the game shows. Founders is not listed.
BOMBS = (
    ("gem", "Gem Bomb"), ("cherry", "Cherry Bomb"), ("battery", "Battery Bomb"),
    ("d20", "D20 Bomb"), ("veinmorph", "Veinmorpher Bomb"), ("basic", "Basic Bomb"),
    ("chain", "Chain Bomb"), ("plenty", "Bomb of Plenty"), ("exp", "Exp Bomb"),
    ("mega", "Megabomb"), ("infinity", "Infinity Bomb"), ("transmuter", "Transmuter Bomb"),
)
TITLES = {"chests": "Chests, points and veins", "ores_w1": "World 1 ores and bars",
          "ores_w2": "World 2 ores and bars", "ores_w3": "World 3 ores and bars",
          "stars": "Stars"}


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _age(ts, now):
    return round(max(0.0, now - ts), 1) if ts else None


def _metric(key):
    """(value, ts) of a metric, (None, 0.0) without a number."""
    from features import metrics
    entry = metrics.entry(key)
    value = _number(entry.get("value"))
    return (value, float(entry.get("ts") or 0.0)) if value is not None else (None, 0.0)


def _newest(*readings):
    return max(readings, key=lambda reading: reading[1])


def _account(now):
    from features import game_data, run_tracker
    rows = []
    for key, name in (("gold", "Gold"), ("gems", "Gems")):
        value, ts = _newest(game_data.hud_reading(key), _metric(key))
        rows.append({"slug": key, "name": name, "icon": key, "value": value, "age_s": _age(ts, now)})
    level_ts = float(getattr(state, "current_level_ts", 0.0) or 0.0)
    rows.append({"slug": "level", "name": "Level", "icon": None,
                 "value": getattr(state, "current_level", None), "age_s": _age(level_ts, now)})
    xp = run_tracker.latest_xp()
    row = {"slug": "xp", "name": "XP", "icon": "xp", "value": None, "age_s": None}
    if xp:
        ts, level, have, need = xp
        row.update(value=have, need=need, level=level, age_s=_age(ts, now),
                   fraction=run_tracker.level_fraction(have, need))
    rows.append(row)
    return rows


def _bombs(now):
    rows = []
    for slug, name in BOMBS:
        value, ts = _metric("bombs." + slug)
        rows.append({"slug": slug, "name": name, "icon": "bomb_" + slug,
                     "value": value, "age_s": _age(ts, now)})
    return rows


def _panel_rows(tab, data):
    """The tab's rows in the game's order; a row the reader could not name
    (a resource unlocked since) comes last with its slot number."""
    from features.currency_panel import ORE_TABS, TAB_ROWS
    ores = tab in ORE_TABS
    names = dict(TAB_ROWS[tab])
    rows = []
    for slug in [slug for slug in names if slug in data] + [slug for slug in data if slug not in names]:
        known, value = slug in names, data[slug]
        row = {"slug": slug, "name": names[slug] if known else f"Not named yet ({slug})"}
        if ores:
            value = value if isinstance(value, dict) else {}
            row.update(icon=f"{slug}_ore" if known else None, value=_number(value.get("ore")),
                       bar_icon=f"{slug}_bar" if known else None, bars=_number(value.get("bars")))
        else:
            row.update(icon=slug if known else None, value=_number(value))
        rows.append(row)
    return rows


def icon_of(name):
    """The icon (web/static/images/game/) of a target's cost, or None. A cost in
    ore is paid in bars."""
    from features import game_data
    key = str(name or "").strip().lower()
    if key in ("gold", "gems"):
        return key
    source = game_data.resource_source(name)
    if source is None:
        return None
    _tab, slug, field = source
    return f"{slug}_bar" if field == "bars" else slug


def build_resources(now=None):
    from features import game_data, zodiac
    from features.currency_panel import READABLE
    now = time.time() if now is None else now
    panel = dict(getattr(state, "currency_panel", None) or {})
    seen = dict(getattr(state, "currency_panel_seen_ts", None) or {})
    groups = [{"id": "bombs", "title": "Bomb charges", "rows": _bombs(now),
               "note": None, "age_s": None}]
    capacity = game_data.export_value("bomb_capacity")
    if capacity:
        groups[0]["capacity"] = capacity
    levels = zodiac.levels()
    for tab in READABLE:
        ts = float(seen.get(tab) or 0.0)
        group = {"id": tab, "title": TITLES[tab], "rows": _panel_rows(tab, panel.get(tab) or {}),
                 "read_ts": ts, "age_s": _age(ts, now),
                 "live_age_s": _age(game_data.live_ts(tab), now), "note": None}
        if group["rows"] and game_data.shows_old_run(tab):
            group["note"] = "read before the last prestige"
        if tab == "stars":
            for row in group["rows"]:
                if row["slug"] in levels:
                    row["level"] = levels[row["slug"]]
        groups.append(group)
    return {"account": _account(now), "groups": groups,
            "error": getattr(state, "currency_panel_last_error", "") or ""}
