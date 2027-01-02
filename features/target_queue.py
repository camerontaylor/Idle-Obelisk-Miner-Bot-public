# features/target_queue.py - which build target runs now
"""Turns the owner's list (config/build_targets.json) into work for
features/targets.py: fills in the facts from game/upgrade_catalog.py, puts the
targets in run order, runs one pass over them (workflow step `build_targets`)
and describes them for the dashboard. docs/BUILD_TARGETS.md has the rules.
"""
import json
import os
import time

import config.app_state as state
from config import build_targets as store
from config import config_workflows
from features import targets
from game import upgrade_catalog as catalog

CHECK_EVERY_S = 300.0
CHECK_EVERY_BUY_ONLY_S = 900.0
ORDER_KEY = "_order"     # temp/targets.json: the list the armed target was picked from
PASSES_AFTER_BUY = 3      # more passes in one run, while purchases leave no target armed
LIST_CHANGED = "the list changed"      # stale_hold: another target takes over
RUN_ENDED_KEY = "_list_run_ended"     # a prestige the unreadable list has not taken in yet

_last_result = {}     # target name -> (result of its last look, time)
_quiet = {}           # target name -> the queued/done line last logged


# --- one target -------------------------------------------------------------------

def target_name(target):
    """The name progress and logs use: the upgrade id; a challenge also names
    its ore, so each challenge has its own progress."""
    if target["upgrade"] == catalog.CHALLENGE:
        return f"{catalog.CHALLENGE}_{str(target.get('ore') or '').lower()}"
    return target["upgrade"]


def resolve(target):
    """One target of the list as features/targets.py takes it (`cfg`): the
    owner's choices plus the catalog's facts at the current level."""
    upgrade = catalog.BY_ID[target["upgrade"]]
    t = store.with_defaults(target)
    name = target_name(t)
    final = t["level_this_prestige"] or t["level"]
    level = targets.level_read(name) if upgrade.resets else targets.level_of(name)
    turn = t["take_turns"]
    # `take_turns`: stop at the next multiple, then the neighbours get a turn.
    wanted = min(final, ((level or 0) // turn + 1) * turn) if turn else final
    costs = [t["ore"]] if upgrade.id == catalog.CHALLENGE else list(upgrade.costs_at((level or 0) + 1))
    if upgrade.row == "all_upgrade_pickaxe":
        costs = [targets.read_bar(name) or costs[0]]     # read off the row's icon
    farm = t["mode"] != store.BUY_ONLY
    return {
        "name": name, "label": upgrade.label, "page": upgrade.page, "costs": costs,
        "level": wanted, "final_level": final, "farm": farm, "buy": t["mode"] != store.COLLECT_ONLY,
        "row_template": upgrade.template, "label_dy": upgrade.label_dy, "row": upgrade.row,
        "min_charges": t["bombs_to_start"], "arm_floor": t["start_at_floor"], "farm_floor": t["farm_floor"],
        "skip_unreached": t["skip_if_floor_locked"], "on_done": t["when_done"],
        "check_every_s": CHECK_EVERY_S if farm else CHECK_EVERY_BUY_ONLY_S,
        "export_max_age_s": upgrade.export_max_age_s, "needs": upgrade.needs_at(min((level or 0) + 1, final)), "take_turns": turn,
    }


# --- the queue ----------------------------------------------------------------------

def queue():
    """The enabled targets in run order. Raises ValueError when the list could
    never be read."""
    cfgs = [resolve(t) for t in store.load() if t.get("enabled", True)]
    # Neighbours that take turns run by turns completed, then list order.
    out, group = [], []
    for cfg in cfgs + [None]:
        if cfg is not None and cfg["take_turns"]:
            group.append(cfg)
            continue
        out.extend(sorted(group, key=lambda c: (targets.current_level(c) or 0) // c["take_turns"]))
        group = []
        if cfg is not None:
            out.append(cfg)
    return out


def find(name):
    """The enabled target called `name`, or None."""
    return next((cfg for cfg in queue() if cfg["name"] == name), None)


def before(name):
    """The enabled targets with a higher priority than `name`."""
    cfgs = queue()
    names = [cfg["name"] for cfg in cfgs]
    return cfgs[:names.index(name)] if name in names else []


def bars_needed():
    """Every bar an unfinished target still needs, up to its wanted level."""
    out = []
    for cfg in queue():
        level = targets.current_level(cfg) or 0
        if level >= cfg["final_level"]:
            continue
        upgrade = catalog.BY_ID.get(cfg["name"])
        costs = list(cfg["costs"])
        if upgrade is not None and isinstance(upgrade.costs, dict):
            costs = [c for lv in range(level + 1, cfg["final_level"] + 1) for c in upgrade.costs_at(lv)]
        out.extend(c for c in costs if catalog.is_bar(c) and c not in out)
    return out


def waits_for(cfg, cfgs, armed):
    """Why `cfg` does not run now, or "". One target farms at a time: the armed
    one, else the first that is not finished. A target that only waits (for
    gems, for its next look) does not hold up the ones behind it, and one that
    farms nothing (buy only, or collected) waits for nobody."""
    if missing_need(cfg):
        return f"{cfg['label']} needs {missing_need(cfg)} first"
    if not cfg["farm"] or targets.is_collected(cfg["name"]) or targets.target_done(cfg) or armed == cfg["name"]:
        return ""
    if armed:
        return f"{cfg['name']} queued behind {armed} (armed)"
    for other in cfgs:
        if other is cfg or other["name"] == cfg["name"]:
            return ""
        if other["farm"] and not targets.target_done(other) and not targets.waiting_nonbar(other["name"]) \
                and not missing_need(other):
            return f"{cfg['name']} queued behind {other['name']}"
    return ""


def missing_need(cfg):
    """The first upgrade that must still be bought before this one, as the
    dashboard and the log name it ("Gild Statues level 9"; a one-level upgrade
    without its level), or ""."""
    for upgrade_id, level in cfg["needs"]:
        if targets.level_of(upgrade_id) < level:
            upgrade = catalog.BY_ID[upgrade_id]
            return upgrade.label + (f" level {level}" if upgrade.cap > 1 else "")
    return ""


def _order(cfgs):
    """What the owner asked for, apart from progress: the farming targets in
    list order (not by turns), each with its level."""
    levels = {cfg["name"]: cfg["final_level"] for cfg in cfgs if cfg["farm"]}
    names = [target_name(t) for t in store.load()]
    return [[name, levels[name]] for name in names if name in levels]


def _put_in_front(name, armed, before, now):
    """The owner moved `name` ahead of `armed`, switched it on there, or
    changed its level there. Edits to other targets do not count."""
    def place(order):
        names = [entry[0] for entry in order]
        return names.index(name) < names.index(armed) if name in names and armed in names else None
    if not place(now):
        return False
    return not place(before) or dict(map(tuple, before))[name] != dict(map(tuple, now))[name]


def stale_hold(cfgs):
    """Why the armed target must let go of prestige and the floor, or "": it
    was switched off or removed, only buys now, or the owner put another
    target in front of it. The armed target otherwise keeps priority (its bars
    are lost on prestige), also over an earlier one whose wait ends."""
    armed = targets.armed_name()
    if not armed:
        return ""
    names = [cfg["name"] for cfg in cfgs]
    if armed not in names:
        return f"{armed} is switched off or removed"
    if not cfgs[names.index(armed)]["farm"]:
        return f"{armed} only buys now"
    if missing_need(cfgs[names.index(armed)]):     # its next level, after a purchase
        return f"{armed} needs {missing_need(cfgs[names.index(armed)])} first"
    saved, now = targets.saved(ORDER_KEY), _order(cfgs)
    if saved is None or saved == now:
        return ""
    for cfg in cfgs[:names.index(armed)]:
        if cfg["farm"] and _put_in_front(cfg["name"], armed, saved, now) and not targets.target_done(cfg) \
                and not targets.waiting_nonbar(cfg["name"]) and not missing_need(cfg):
            return f"{LIST_CHANGED}: {cfg['name']} goes first"
    return ""


def workflows_running_it():
    """The workflows with a `build_targets` step that is not switched off.

    Both halves of "switched off" count: the step's own `_disabled` flag and
    the workflow's `enabled` toggle. This is the one place the rule lives,
    because every caller asks the same question - may a saved target still
    hold the floor and the prestige? Reading only the step left a target
    holding the prestige after its workflow had been switched off, which
    refused every Auto-Prestige run (`prestige_check: held - targeted
    upgrade ...`, live 2026-12-25 23:04).

    The toggle read here is the runtime mirror, which is what the owner's
    dashboard switch writes and what `workflows._saved_target_enabled` has
    always read. It is deliberately not the strategy store, although the
    scheduler reads the store for the five `POLICY_SWITCHES` and
    `target_upgrade` is one of them (`activities.target_farm`). The two can
    diverge after a store edit the mirror has not received, but `activities`
    does not carry `target_farm` by default, so answering from the store
    would leave a default install unable to hold a target at all - a wider
    failure than the hand-edit it would fix (CodeRabbit on PR 173).

    Only a workflow the runtime registry knows and reports as off is dropped.
    A slug the registry does not carry is unknown, not off - the engine may
    not have started, or a test may define a workflow it never registers - and
    unknown keeps the hold, the same way an unreadable target list does.
    """
    def off(slug):
        entry = (getattr(state, "workflows", None) or {}).get(slug)
        return isinstance(entry, dict) and "enabled" in entry and not entry["enabled"]

    return [slug for slug, workflow in (config_workflows.WORKFLOWS or {}).items()
            if any(isinstance(step, dict) and step.get("type") == "build_targets" and not step.get("_disabled")
                   for step in workflow.get("steps") or []) and not off(slug)]


def request_pass(why):
    """Queue a pass now instead of at the next minute (owner 2026-12-27). Safe
    from any thread. origin "watcher": dropped when the workflow's Auto is off."""
    from features import workflows
    for slug in workflows_running_it():
        workflows.queue_run(slug, priority="urgent", expires_s=60.0, source=why, origin="watcher")


def idle():
    """A short summary when a pass would do nothing in game now, else "".
    Owner 2026-12-13: a pass takes the action lock, and one a minute for
    nothing broke the transmute+pulse presses and the drone pause."""
    try:
        cfgs = queue()
        if stale_hold(cfgs) or (targets.saved(RUN_ENDED_KEY) and not store.error()):
            return ""
        armed, counts = targets.armed_name(), {}
        for cfg in cfgs:
            waits = waits_for(cfg, cfgs, armed)
            why = "queued" if waits else targets.idle_reason(cfg)
            if not why:
                return ""
            kind = why.split(" (")[0]
            counts[kind] = counts.get(kind, 0) + 1
    except Exception:
        return ""
    return ", ".join(f"{n} {k}" for k, n in counts.items()) or "no targets"


def run(screen, tap, sleep, log, cancelled=None, hit=None):
    """One pass over the targets (workflow step `build_targets`). `hit(text)`
    is called when a target was armed, moved or bought."""
    cancelled = cancelled or (lambda: False)
    hit = hit or (lambda text: None)
    try:
        store.ensure_file()
        if targets.saved(RUN_ENDED_KEY) and not store.error():
            after_prestige()
        cfgs = queue()
    except (OSError, ValueError) as exc:
        log(f"[WF] target_upgrade: {exc}")
        return
    if store.error():
        _log_once("", f"[WF] target_upgrade: {store.error()}; the last good list stays in use", log)
    stale = stale_hold(cfgs)
    if stale.startswith(LIST_CHANGED) and not targets.mine_shows(screen, sleep):
        # The next target can only arm on the mine: until then the armed one
        # keeps the floor (2027-01-01 21:42: reordered with a menu open, and the
        # Deep Delve went from floor 97 to 39). The saved order stays, so the
        # next pass finds the change again.
        _log_once("", f"[WF] target_upgrade: {stale} once the mine shows", log)
        return
    if stale:
        targets.release(log, stale)
        _quiet.pop("", None)
    targets._set_saved(ORDER_KEY, _order(cfgs))
    # A purchase that ends a target (or its turn) lets go of the floor: the next
    # one takes it in this run. 2027-01-01: the minute until the next timer let
    # the Deep Delve jump from floor 102 to 42, after every level bought.
    for _ in range(PASSES_AFTER_BUY + 1):
        if not _one_pass(cfgs, screen, tap, sleep, log, cancelled, hit) or targets.armed_name():
            return
        targets.mine_shows(screen, sleep)      # the page just closed; arming needs the mine


def _one_pass(cfgs, screen, tap, sleep, log, cancelled, hit):
    """Every target once, in order. True when a level was bought."""
    bought = False
    for name in [cfg["name"] for cfg in cfgs]:
        if cancelled():
            return False
        cfgs = queue()        # a purchase above may have moved the turn or the level
        cfg = next((c for c in cfgs if c["name"] == name), None)
        if cfg is None:
            continue
        waits = waits_for(cfg, cfgs, targets.armed_name())
        if waits:
            _last_result[name] = (waits, time.time())
            _log_once(name, f"[WF] target_upgrade: {waits}", log)
            continue
        level, was_armed = targets.current_level(cfg), targets.armed_name() == name
        result = str(targets.tick(screen, tap, sleep, log, cfg, cancelled=cancelled))
        _last_result[name] = (result, time.time())
        if result.startswith("done ("):
            _log_once(name, f"[WF] target_upgrade: {result}", log)
        else:
            _quiet.pop(name, None)         # acting again: its next queued/done line logs
            log(f"[WF] target_upgrade: {result}")
        now = targets.current_level(cfg)
        if now is not None and level is not None and now > level:
            hit(f"bought {cfg['label']} {now}")
            bought = True
        elif not was_armed and targets.armed_name() == name:
            hit(f"armed {cfg['label']}")
    return bought


def _log_once(name, line, log):
    """Queued and done lines repeat every minute: only a changed one is logged."""
    if _quiet.get(name) != line:
        _quiet[name] = line
        log(line)


def after_prestige():
    """Per-prestige targets start again (config/build_targets.after_prestige).
    While a hand edit is broken, only the list in use changes; the file
    follows on the first pass after the edit is repaired."""
    try:
        changed = store.after_prestige()
    except (OSError, ValueError):
        targets._set_saved(RUN_ENDED_KEY, True)
        return []
    targets._set_saved(RUN_ENDED_KEY, None)
    return changed


# --- progress saved under the old step names --------------------------------------

# Until 2026-12-23 every target was a workflow step and its purchases were
# counted under the step's name, which carried the level ("Workshop W3 Bomb
# Damage 5"). name -> (upgrade id, level of the upgrade before the first
# purchase counted under that name).
_OLD_NAMES = {
    "Transmuter Bomb Multi 9x>10x": ("transmuter_bomb_multi_10x", 0),
    "Gild Statue (World 1)": ("gild_statues", 1),
    "Gild Statue 3 (VR-Demonite)": ("gild_statues", 2),
    "Gild Statue 5 (Angelite)": ("gild_statues", 4),
    "Gild Statue 6 (Radion-73)": ("gild_statues", 5),
    "Gild Statue 7 (Copper)": ("gild_statues", 6),
    "Gild Statue 8 (VR-Tin)": ("gild_statues", 7),
    "Gild Statue 9 (Enemite)": ("gild_statues", 8),
    "Unlock Deepsea Zone Veins": ("unlock_deepsea_veins", 0),
    "Deepsea Vein Spawn Rate 2x": ("deepsea_vein_spawn_rate", 0),
    "Megabomb Damage Mark": ("megabomb_damage_mark", 1),
    "Workshop Bomb Damage": ("workshop_w2_bomb_damage", 9),
    "Transmuter applies Plenty": ("transmuter_applies_plenty", 0),
    "Unlock Beach Zone Veins": ("unlock_beach_veins", 0),
    "Unlock Jungle Zone Veins": ("unlock_jungle_veins", 0),
    "Unlock Volcano Zone Veins": ("unlock_volcano_veins", 0),
    "Volcano Vein Spawn Rate 2x": ("volcano_vein_spawn_rate", 0),
    "Unlock Jurassic Zone Veins": ("unlock_jurassic_veins", 0),
    "World 3 Monument": ("world_3_monument", 0),
    "Platinize Statue 1 (Stone)": ("platinize_statues", 0),
    "Platinize Statue 4 (Space)": ("platinize_statues", 3),
    "Platinize Statue 8 (Beach)": ("platinize_statues", 7),
    "Platinize Statue 9 (Valley)": ("platinize_statues", 8),
    "Super Star 10x Chance 10": ("super_star_10x_chance", 9),
    "Super Star 10x Chance 20": ("super_star_10x_chance", 10),
    "Challenge: 666e6 Demonite Ore": (f"{catalog.CHALLENGE}_demonite", 0),
    "Challenge: mine floor 61": (f"{catalog.CHALLENGE}_macawrock", 0),
}
for _label, _id in (("Bomb Damage", "workshop_w3_bomb_damage"), ("Morph Chance", "workshop_w3_morph_chance"),
                    ("Pickaxe Damage", "workshop_w3_pickaxe_damage")):
    for _end in {*range(5, 31, 5), catalog.BY_ID[_id].cap}:
        _OLD_NAMES[f"Workshop W3 {_label} {_end}"] = (_id, (_end - 1) // 5 * 5)
_OLD_LEVELS = {     # the level read on the Upgrades page, by step name
    "Triple Contract Chance": "triple_contract_chance", "Fuel Save Chance": "fuel_save_chance",
    "Rainbow Vein Chance": "rainbow_vein_chance", "Rainbow Floor Multi": "rainbow_floor_multi",
    "W3 Pickaxe Damage": "pickaxe_damage_w3", "Upgrade Pickaxe": "upgrade_pickaxe",
}


def _run_id(name):
    """"Triple Contract Chance 17" -> "triple_contract_chance"; None if unknown."""
    label, _, level = str(name).rpartition(" ")
    return _OLD_LEVELS.get(label) if level.isdigit() else None


def migrated(data):
    """temp/targets.json with the progress under upgrade ids. The amounts read
    off the pages (`_needs`) are dropped: the next look reads them again."""
    out = {k: v for k, v in data.items()
           if k not in _OLD_NAMES and k != "_needs" and not k.startswith("_on_done:")
           and k not in ("_upgrade_levels", "_armed_page", "_bar_read")}
    for name, (upgrade_id, base) in _OLD_NAMES.items():
        count = data.get(name)
        if isinstance(count, int) and count > 0:
            out[upgrade_id] = max(int(out.get(upgrade_id, 0)), base + count)
    levels = {}
    for name, level in (data.get("_upgrade_levels") or {}).items():
        upgrade_id = _run_id(name) or (name if name in catalog.BY_ID else None)
        if upgrade_id and isinstance(level, int):
            levels[upgrade_id] = max(levels.get(upgrade_id, 0), level)
    if levels:
        out["_upgrade_levels"] = levels
    for key in ("_armed", "_challenge_started"):
        name = data.get(key)
        if name in _OLD_NAMES or _run_id(name or ""):
            out[key] = _OLD_NAMES[name][0] if name in _OLD_NAMES else _run_id(name)
    return out


def has_old_names(data):
    return any(k in _OLD_NAMES or k == "_armed_page" for k in data) or data.get("_armed") in _OLD_NAMES \
        or any(_run_id(k) for k in [data.get("_armed"), *(data.get("_upgrade_levels") or {})])


def migrate_file(path, data):
    """Rewrite temp/targets.json once; a copy of the old file stays beside it."""
    new = migrated(data)
    if targets._PROGRESS is None and os.environ.get("OBELISK_NO_DEVICE"):
        return new           # a test process never rewrites the live file
    try:
        path.with_name("targets.before_upgrade_ids.json").write_text(json.dumps(data, indent=1))
        targets._save(new)
    except OSError:
        pass                 # not saved: the next read migrates again
    return new


# --- for the dashboard and agents (/api/targets) ------------------------------------

def describe():
    """Every target of the list, in priority order, with its live progress."""
    listed = store.load()
    cfgs = queue()
    by_name = {cfg["name"]: cfg for cfg in cfgs}
    armed = targets.armed_name()
    return [_describe_one(t, by_name.get(target_name(t)), cfgs, armed) for t in listed]


def _describe_one(target, active, cfgs, armed):
    upgrade = catalog.BY_ID[target["upgrade"]]
    filled = store.with_defaults(target)
    cfg = active or resolve(target)
    name = cfg["name"]
    level = targets.current_level(cfg)
    done = level is not None and level >= cfg["final_level"]
    result, looked = _last_result.get(name, ("", 0.0))
    if done:
        status, text = "done", ""
    elif active is None:
        status, text = "off", ""
    elif armed == name:
        status, text = "active", result or "armed; prestige held"
    elif waits_for(cfg, cfgs, armed):
        waits = waits_for(cfg, cfgs, armed)
        status, text = "queued", "" if "queued behind" in waits else waits
    else:
        idle_why = targets.idle_reason(cfg)
        status = "collected" if targets.is_collected(name) else "waiting"
        text = result if result and "queued behind" not in result else idle_why
        if text.startswith("done ("):          # `take_turns`: this turn's levels, not the last one
            text = "bought its levels for this turn"
    return {
        **filled, "label": upgrade.label + (f" ({filled['ore']})" if filled["ore"] else ""),
        "per_prestige": upgrade.resets, "cap": upgrade.cap, "defaults": store.with_defaults({
            "upgrade": upgrade.id, **({"ore": filled["ore"]} if filled["ore"] else {})}),
        "current_level": level, "wanted_level": cfg["final_level"], "turn_level": cfg["level"],
        "status": status, "status_text": text, "last_look": looked, "costs": targets.cost_status(cfg),
        "last_run_level": (targets.saved(targets.LAST_RUN_LEVELS_KEY) or {}).get(name) if upgrade.resets else None,
    }


def catalog_list():
    """What can be added to the list."""
    return [{"upgrade": u.id, "label": u.label, "page": u.page, "cap": u.cap, "per_prestige": u.resets,
             "costs": list(u.costs_at(1)), "needs_ore": u.id == catalog.CHALLENGE,
             "level_from_game": bool(u.resets or u.export)} for u in catalog.ALL]
