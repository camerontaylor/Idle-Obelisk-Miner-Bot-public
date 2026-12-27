"""Dashboard preview: the real web app with a replayed state, no bot and no ADB.

For dashboard work on a host where the bot is live (saturn): this serves the
checkout's templates, scripts and API on another port, with the state pushed
every second taken from a snapshot. Nothing reaches the game: the bot thread is
never started and commands are consumed by a mock that only edits the snapshot
(pause, resume, feature switches, workflow Auto), so the pause button and the
switches can be tried end to end. Settings are saved in a temporary directory
(a copy of this checkout's config/user_settings.json when there is one) and
"live" settings change only this process.

Usage:
    python tools/dashboard_preview.py [--port 6099] [--from http://127.0.0.1:6001]
                                      [--state FILE.json] [--logs FILE.json]

--from reads /api/state and /api/logs once from a running bot (read-only GETs);
--state / --logs use saved copies of those responses. Without either, a small
built-in state is used. Screenshots at phone size: tools/dashboard_shots.mjs.
"""
import argparse
import copy
import json
import shutil
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from queue import Empty

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCAN = {"enabled": True, "next_check_ts": 0, "next_check_remaining": 45}


def _preview_workflows(now):
    """The shipped workflow list with replayed runtime for a few rows."""
    from config import config_workflows
    from web import state_builder
    defs = config_workflows._DEFAULT_WORKFLOWS
    says = state_builder._watcher_says()
    replay = {
        "craft_and_buy": {
            "enabled": True, "running": True, "next_remaining": 220,
            "last_hit_ts": now - 180, "last_hit": "bought 3 upgrades",
            "hits_today": 41, "run_count": 50, "last_status": "ok",
        },
        "freebies": {
            "enabled": True, "next_remaining": 7200,
            "trigger_pending": {"source": "watcher freebie_gauge", "priority": "normal",
                                "age_s": 3, "attempts": 1, "last": "busy"},
            "last_hit_ts": now - 1320, "last_hit": "claimed 3",
            "hits_today": 6, "run_count": 20, "last_status": "ok",
        },
        "lootbug": {
            "enabled": True, "trigger_pending": None,
            "last_hit_ts": now - 240, "last_hit": "bought", "hits_today": 12,
            "run_count": 18, "last_status": "ok",
        },
        "floor_manager": {"enabled": False},
    }
    items = sorted(((slug, wf) for slug, wf in defs.items() if isinstance(wf, dict)),
                   key=lambda kv: (int(kv[1].get("order", 999)), kv[0]))
    rows = []
    for slug, wf in items:
        triggers = copy.deepcopy(wf.get("triggers") or [])
        timer = next((t for t in triggers if isinstance(t, dict) and "every_s" in t), None)
        rt = replay.get(slug, {})
        enabled = bool(rt.get("enabled", wf.get("enabled_default", False)))
        remaining = int(rt.get("next_remaining",
                               timer.get("every_s", 0) if timer and enabled else 0) or 0)
        rows.append({
            "slug": slug,
            "name": wf.get("name", slug),
            "description": wf.get("description", ""),
            "order": int(wf.get("order", 999)),
            "triggers": triggers,
            "trigger_text": state_builder._trigger_text(triggers, says),
            "interval_s": float(timer.get("every_s", 0.0)) if timer else 0.0,
            "enabled": enabled,
            "next_due_ts": now + remaining if remaining else 0,
            "next_remaining": remaining,
            "last_run_ts": float(rt.get("last_run_ts", 0.0)),
            "last_status": rt.get("last_status", ""),
            "run_count": int(rt.get("run_count", 0)),
            "running": bool(rt.get("running", False)),
            "step_count": len([st for st in (wf.get("steps") or [])
                               if isinstance(st, dict) and not st.get("_disabled")]),
            "trigger_source": "", "trigger_last_wait_s": None,
            "trigger_last_outcome": "", "trigger_last_ts": 0.0,
            "trigger_pending": rt.get("trigger_pending"),
            "last_hit_ts": float(rt.get("last_hit_ts", 0.0)),
            "last_hit": rt.get("last_hit", ""),
            "hits_today": int(rt.get("hits_today", 0)),
            "last_late_s": None, "late_max_today_s": None,
        })
    return rows


def _preview_watchers(now):
    """All shipped watchers, with replayed diagnostics for the first few."""
    from features import watch_list
    replay = {
        "stars": {"runs": 900, "hits": 212, "hits_per_hour": 140, "errors": 0, "slow": 1,
                  "last_hit_ts": now - 40, "last_hit": "tapped 1",
                  "last_cost_ms": 0.4, "max_cost_ms": 2.1},
        "floor_banner": {"runs": 900, "hits": 2, "hits_per_hour": 1, "errors": 0, "slow": 0,
                         "last_hit_ts": now - 300, "last_hit": "floor 42",
                         "last_cost_ms": 0.9, "max_cost_ms": 3.4},
    }
    rows = []
    for index, watcher in enumerate(watch_list.watchers()):
        stats = replay.get(watcher.name)
        if stats is None:
            stats = {"runs": 120 + index, "hits": index % 4, "hits_per_hour": index % 5,
                     "errors": 1 if watcher.name == "stats_panel_closed" else 0, "slow": 0,
                     "last_hit_ts": now - 95 * (index + 1) if index % 3 else 0,
                     "last_hit": "seen" if index % 3 else "",
                     "last_cost_ms": 0.2 + (index % 5) * 0.3,
                     "max_cost_ms": 1.0 + (index % 7) * 0.4}
            if stats["errors"]:
                stats["last_error_ts"] = now - 180
                stats["last_error"] = "template missing"
        rows.append({"name": watcher.name, "every_s": watcher.every_s,
                     "says": watcher.says, **stats})
    return rows


def _seed_resources(state, now):
    """Fill what web/resources.py reads: the Currencies tabs from the snapshot,
    or from the panel fixtures for a tab it lacks, and a few sample readings."""
    import cv2
    import config.app_state as app_state
    from features import currency_panel, metrics, run_tracker
    data = ROOT / "tests" / "data" / "currency_panel"
    tabs = dict((state.get("currency_panel") or {}).get("tabs") or {})
    for tab in currency_panel.READABLE:
        if not tabs.get(tab):
            tabs[tab] = currency_panel.read_rows(cv2.imread(str(data / f"panel_{tab}.png")), tab)[0]
    app_state.currency_panel = tabs
    app_state.currency_panel_seen_ts = {tab: now - 150 * (i + 1) for i, tab in enumerate(tabs)}
    level = (state.get("detect_level") or {}).get("current") or 150
    app_state.current_level, app_state.current_level_ts = level, now
    run_tracker.note_xp(level, 1.2e20, 1.36e20, "exp", now)
    for key, value in {"gold": 5.07e15, "gems": 2220, "bombs.gem": 1997, "bombs.cherry": 1954,
                       "bombs.battery": 669, "bombs.d20": 897, "bombs.veinmorph": 14389, "bombs.basic": 14511,
                       "bombs.chain": 5335, "bombs.exp": 14519, "bombs.mega": 3232,
                       "bombs.infinity": 2759}.items():
        metrics.record(key, value, ts=now - 95, log=False)


# ============ BOMBS & DRONES (preview fake API) ============

PREVIEW_COMBO_BOMBS = [
    {"id": "plenty", "label": "Bomb of Plenty", "icon": "bomb_plenty"},
    {"id": "exp", "label": "Exp Bomb", "icon": "bomb_exp"},
    {"id": "mega", "label": "Megabomb", "icon": "bomb_mega"},
    {"id": "infinity", "label": "Infinity Bomb", "icon": "bomb_infinity"},
    {"id": "transmuter", "label": "Transmuter Bomb", "icon": "bomb_transmuter"},
    {"id": "veinmorph", "label": "Veinmorpher Bomb", "icon": "bomb_veinmorph"},
]
PREVIEW_COMBO_SUITS = [
    {"id": "bombbear", "label": "Bomb Bear"},
    {"id": "chain", "label": "Chain Bomber"},
    {"id": "midas", "label": "Midas"},
    {"id": "frogger", "label": "Frogger"},
    {"id": "veinseeker", "label": "Veinseeker"},
    {"id": "starburst", "label": "Starburst"},
    {"id": "elixir", "label": "Elixir"},
    {"id": "void", "label": "Void"},
    {"id": "angler", "label": "Angler"},
    {"id": "prism", "label": "Prism"},
    {"id": "minotaur", "label": "Minotaur"},
]
PREVIEW_COMBO_ROWS = [("star", "Star floor"), ("target_ore", "Target ore"),
                      ("target_veins", "Target veins"), ("other", "Everything else")]
PREVIEW_COMBO_ROW_IDS = tuple(row_id for row_id, _label in PREVIEW_COMBO_ROWS)
PREVIEW_COMBO_BOMB_IDS = {b["id"] for b in PREVIEW_COMBO_BOMBS}
PREVIEW_COMBO_SUIT_IDS = {s["id"] for s in PREVIEW_COMBO_SUITS}
PREVIEW_COMBO_CLICKS_MAX = 12
PREVIEW_COMBO_MAX_SUITS = 3
PREVIEW_COMBO_MAX_STEPS = 8


def _preview_combo_row(auto="plenty", pulse="transmuter", clicks=0,
                       drones=("elixir", "bombbear", "void"), steps=None):
    return {"auto": auto, "pulse": pulse, "extra": {"clicks": clicks},
            "drones": copy.deepcopy(drones if isinstance(drones, str) else list(drones)),
            "steps": copy.deepcopy(list(steps or []))}


def _preview_combo_error(value):
    """The same shape the real API checks (11.3): strict, plain text."""
    if not isinstance(value, dict):
        return "value: expected an object"
    allowed = {"auto", "pulse", "extra", "drones", "steps"}
    unknown = sorted(set(value) - allowed)
    if unknown:
        return f"unknown key '{unknown[0]}'"
    for part in ("auto", "pulse", "extra", "drones"):
        if part not in value:
            return f"{part}: missing"
    if value["auto"] not in PREVIEW_COMBO_BOMB_IDS:
        return "auto: unknown bomb"
    if value["pulse"] not in ("transmuter", "off"):
        return "pulse: expected 'transmuter' or 'off'"
    extra = value["extra"]
    if not isinstance(extra, dict) or set(extra) != {"clicks"}:
        return "extra: expected {\"clicks\": n}"
    clicks = extra["clicks"]
    if isinstance(clicks, bool) or not isinstance(clicks, int) or not 0 <= clicks <= PREVIEW_COMBO_CLICKS_MAX:
        return f"extra: clicks must be a whole number from 0 to {PREVIEW_COMBO_CLICKS_MAX}"
    error = _preview_combo_drones(value["drones"], "drones")
    if error:
        return error
    steps = value.get("steps", [])
    if not isinstance(steps, list) or len(steps) > PREVIEW_COMBO_MAX_STEPS:
        return f"steps: at most {PREVIEW_COMBO_MAX_STEPS}"
    seen = set()
    step_allowed = {"from", "auto", "pulse", "extra", "drones"}
    for step in steps:
        if not isinstance(step, dict):
            return "steps: expected objects"
        extra_keys = sorted(set(step) - step_allowed)
        if extra_keys:
            return f"step: unknown key '{extra_keys[0]}'"
        floor = step.get("from")
        if isinstance(floor, bool) or not isinstance(floor, int) or not 1 <= floor <= 999:
            return "step: from must be a whole floor from 1 to 999"
        if floor in seen:
            return f"step: floor {floor} is used twice"
        seen.add(floor)
        parts = set(step) - {"from"}
        if not parts:
            return f"step {floor}: changes nothing"
        if "auto" in step and step["auto"] not in PREVIEW_COMBO_BOMB_IDS:
            return f"step {floor}: unknown bomb"
        if "pulse" in step and step["pulse"] not in ("transmuter", "off"):
            return f"step {floor}: pulse must be transmuter or off"
        if "extra" in step:
            extra = step["extra"]
            if not isinstance(extra, dict) or set(extra) != {"clicks"}:
                return f"step {floor}: extra expects clicks"
            clicks = extra["clicks"]
            if isinstance(clicks, bool) or not isinstance(clicks, int) or not 0 <= clicks <= PREVIEW_COMBO_CLICKS_MAX:
                return f"step {floor}: clicks must be a whole number from 0 to {PREVIEW_COMBO_CLICKS_MAX}"
        if "drones" in step:
            error = _preview_combo_drones(step["drones"], f"step {floor} drones")
            if error:
                return error
    return None


def _preview_combo_drones(value, where):
    if value == "leave":
        return None
    if not isinstance(value, list) or not 1 <= len(value) <= PREVIEW_COMBO_MAX_SUITS:
        return f"{where}: choose 1 to {PREVIEW_COMBO_MAX_SUITS} drones or 'leave'"
    if len(set(value)) != len(value):
        return f"{where}: each drone can be chosen once"
    if any(not isinstance(name, str) or name not in PREVIEW_COMBO_SUIT_IDS for name in value):
        return f"{where}: unknown suit"
    return None


def install_preview_combos(webapp, strategy_store):
    """A stateful fake /api/combos so the Home card can be used in the preview."""
    from flask import jsonify, request
    star = _preview_combo_row(drones=("elixir", "bombbear", "starburst"))
    target_ore = _preview_combo_row(drones=("elixir", "bombbear", "void"))
    target_veins = _preview_combo_row(auto="veinmorph", drones=("veinseeker", "void", "elixir"))
    other_default = _preview_combo_row()
    other_value = _preview_combo_row(steps=[{"from": 43, "extra": {"clicks": 4}}])
    preset_values = {"star": star, "target_ore": target_ore,
                     "target_veins": target_veins, "other": other_default}
    rows = {"star": copy.deepcopy(star), "target_ore": copy.deepcopy(target_ore),
            "target_veins": copy.deepcopy(target_veins), "other": copy.deepcopy(other_value)}
    previous = {"other": copy.deepcopy(other_default)}
    saved = [{"name": "Star hold", "value": copy.deepcopy(star)},
             {"name": "Vein farm", "value": copy.deepcopy(target_veins)}]

    def active_preset():
        try:
            return strategy_store.payload().get("active", "deep")
        except Exception:
            return "deep"

    def drones_record():
        try:
            return strategy_store.current().drones
        except Exception:
            return None

    def payload():
        record = drones_record()
        switching = bool(record.switching) if record else True
        pause = max(0, int(record.pause_below_floor)) if record else 55
        rows_out = []
        for row_id, label in PREVIEW_COMBO_ROWS:
            value = copy.deepcopy(rows[row_id])
            preset_value = copy.deepcopy(preset_values[row_id])
            rows_out.append({
                "id": row_id, "label": label, "value": value, "preset_value": preset_value,
                "changed": value != preset_value,
                "previous": copy.deepcopy(previous[row_id]) if previous.get(row_id) is not None else None,
            })
        status = ("Elixir + Bomb Bear + Void (drone swapping on)" if switching
                  else "suits left as they are (drone swapping off)")
        return {
            "ok": True, "actuate": True, "preset": active_preset(),
            "bombs": copy.deepcopy(PREVIEW_COMBO_BOMBS), "suits": copy.deepcopy(PREVIEW_COMBO_SUITS),
            "pulses": ["transmuter", "off"], "clicks_max": PREVIEW_COMBO_CLICKS_MAX,
            "max_suits": PREVIEW_COMBO_MAX_SUITS, "max_steps": PREVIEW_COMBO_MAX_STEPS,
            "rows": rows_out, "saved": copy.deepcopy(saved),
            "now": {"row": "other", "floor": 71, "exact": True, "auto": "plenty",
                    "pulse": True, "clicks": 4, "backup": False,
                    "drones": ["elixir", "bombbear", "void"], "suit_status": status,
                    "why": "other row at floor 71: Plenty, Transmuter pulse, 4 clicks"},
            "vein_last_floor": 78, "drone_pause_below": pause, "switching": switching,
        }

    def body_or_error():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return None, (jsonify({"ok": False, "error": "expected a JSON object"}), 400)
        return body, None

    def stale_error(body, active):
        if body.get("preset") == active:
            return None
        return (jsonify({"ok": False, "stale": True,
                         "error": f"the active preset is '{active}', not "
                                  f"'{body.get('preset')}'; reload the card"}), 409)

    @webapp.app.route("/api/combos", methods=["GET", "DELETE"])
    def preview_combos():
        if request.method == "GET":
            return jsonify(payload())
        body, error = body_or_error()
        if error:
            return error
        active = active_preset()
        stale = stale_error(body, active)
        if stale:
            return stale
        for row_id in PREVIEW_COMBO_ROW_IDS:
            previous[row_id] = copy.deepcopy(rows[row_id])
            rows[row_id] = copy.deepcopy(preset_values[row_id])
        return jsonify(payload())

    @webapp.app.route("/api/combos/<row_id>", methods=["PUT", "DELETE"])
    def preview_combos_row(row_id):
        if row_id not in PREVIEW_COMBO_ROW_IDS:
            return jsonify({"ok": False, "error": f"unknown row '{row_id}'"}), 404
        body, error = body_or_error()
        if error:
            return error
        active = active_preset()
        stale = stale_error(body, active)
        if stale:
            return stale
        if request.method == "PUT":
            value = body.get("value")
            invalid = _preview_combo_error(value)
            if invalid:
                return jsonify({"ok": False, "error": invalid}), 400
            previous[row_id] = copy.deepcopy(rows[row_id])
            rows[row_id] = copy.deepcopy(value)
        else:
            previous[row_id] = copy.deepcopy(rows[row_id])
            rows[row_id] = copy.deepcopy(preset_values[row_id])
        return jsonify(payload())

    @webapp.app.route("/api/combos/saved/<path:name>", methods=["PUT", "DELETE"])
    def preview_combos_saved(name):
        existing = next((index for index, item in enumerate(saved) if item["name"] == name), None)
        if request.method == "PUT":
            body, error = body_or_error()
            if error:
                return error
            if not 1 <= len(name) <= 40:
                return jsonify({"ok": False, "error": "a combo name needs 1 to 40 characters"}), 400
            value = body.get("value")
            invalid = _preview_combo_error(value)
            if invalid:
                return jsonify({"ok": False, "error": invalid}), 400
            if existing is None:
                if len(saved) >= 20:
                    return jsonify({"ok": False, "error": "at most 20 saved combos"}), 400
                saved.append({"name": name, "value": copy.deepcopy(value)})
            else:
                saved[existing] = {"name": name, "value": copy.deepcopy(value)}
            return jsonify(payload())
        if existing is None:
            return jsonify({"ok": False, "error": f"no saved combo '{name}'"}), 404
        saved.pop(existing)
        return jsonify(payload())


MINIMAL = {
    "started": True, "game_running": True, "adb_connected": True, "adb_device": "preview",
    "automation_paused": False, "action_lock": {"locked": False}, "gems": {}, "cooldowns": {},
    "workflows_running": "craft_and_buy", "workflows_reload_status": "idle",
    "workflows_reload_error": "", "gem_statistics_enabled": False, "screenshot_visible": True,
    "gem_statistics": {}, "freebies": {**SCAN, "claimed": 1, "diamonds": 10},
    "detect_level": {"enabled": True, "armed": True, "digits_loaded": 10,
                       "current": 150, "last_ts": 0, "last_age": 5, "last_error": ""},
    "detect_floor": {**SCAN, "current": 42, "stale": False, "source": "preview", "profiles": 0, "checks": {}},
    "lootbug": {**SCAN, "clicked": 3}, "founders": {**SCAN, "clicked": 1},
    "frame_age_s": 0.4,
    "backend": {"capture_configured": "grpc", "capture_actual": "grpc",
                "input_configured": "grpc", "input_actual": "grpc",
                "degraded_s": None, "warn": False, "reason": ""},
    "star_catcher": {"enabled": True, "taps": 500, "skipped": 1,
                     "last_hit_ts": time.time() - 40, "hits_today": 212,
                     "status": "watching", "interval_s": 0.43,
                     "watchers": _preview_watchers(time.time())},
    "smart_craft": {**SCAN, "enabled": True, "crafted": 12, "bought": 3,
                    "status": "ok: crafted 3", "last_hit_ts": time.time() - 120,
                    "hits_today": 4, "interval_s": 600, "next_check_remaining": 480,
                    "trip": None},
    "items": {}, "emulator": {"enabled": False}, "notices": {**SCAN, "status": "Ready", "error": ""},
    "workflows": _preview_workflows(time.time()),
}
FEATURES = {"star_catcher_toggle": "star_catcher",
            "smart_craft_toggle": "smart_craft"}


def fetch_json(url):
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=6099)
    parser.add_argument("--from", dest="source", help="base URL of a running bot to copy the state from")
    parser.add_argument("--state", help="saved /api/state response")
    parser.add_argument("--logs", help="saved /api/logs response")
    args = parser.parse_args()

    state, logs = MINIMAL, []
    if args.source:
        state = fetch_json(args.source.rstrip("/") + "/api/state")
        logs = fetch_json(args.source.rstrip("/") + "/api/logs")
    if args.state:
        state = json.loads(Path(args.state).read_text(encoding="utf-8"))
    if args.logs:
        logs = json.loads(Path(args.logs).read_text(encoding="utf-8"))
    if not state.get("started"):
        sys.exit("the state snapshot is not from a started bot")

    import web.app as webapp            # creates the Flask app; starts nothing
    from web import config_api

    scratch = Path(tempfile.mkdtemp(prefix="dashboard-preview-"))
    (scratch / "config").mkdir()
    local = ROOT / "config" / "user_settings.json"
    if local.exists():
        shutil.copy(local, scratch / "config" / "user_settings.json")
    config_api.BASE_DIR = scratch       # settings saves go to the scratch copy
    # Phase 2: the strategy store reads and writes under the same scratch root,
    # and the policy-switch mirror (temp/workflow_auto.json) stays there too.
    from features.policy import strategy as strategy_store
    from config import settings as settings_module
    strategy_store.BASE_DIR = scratch
    settings_module.TEMP_DIR = scratch / "temp"
    (scratch / "temp").mkdir()
    # The Targets view edits a copy of the list and the progress too.
    from config import build_targets
    build_targets.PATH = scratch / "config" / "build_targets.json"
    for source, target in ((ROOT / "config" / "build_targets.json", build_targets.PATH),
                           (ROOT / "temp" / "targets.json", scratch / "temp" / "targets.json")):
        if source.exists():
            shutil.copy(source, target)
    _seed_resources(state, time.time())
    install_preview_combos(webapp, strategy_store)

    webapp.build_state_dict = lambda: json.loads(json.dumps(state))
    webapp.app.config["TEMPLATES_AUTO_RELOAD"] = True
    webapp.app.jinja_env.auto_reload = True
    webapp._log_buffer.extend(logs)
    run_tokens = {}

    def consume():
        """Mock of bot_app's command dispatch: edits the snapshot only."""
        while True:
            try:
                command, source = webapp.command_queue.get(timeout=0.5)
            except Empty:
                continue
            webapp.push_log(f"[CMD] {command} ({source}; preview: nothing sent to the game)")
            if command == "automation_pause":
                state["automation_paused"] = True
                state["action_lock"] = {"locked": True}        # "Pausing..." for a few seconds
                threading.Timer(4, lambda: state.update(action_lock={"locked": False})).start()
            elif command == "automation_resume":
                state["automation_paused"] = False
            elif command in FEATURES:
                feature = state.setdefault(FEATURES[command], {})
                feature["enabled"] = not feature.get("enabled")
            elif command.startswith("wf_auto:"):
                for workflow in state.get("workflows", []):
                    if workflow.get("slug") == command.split(":", 1)[1]:
                        workflow["enabled"] = not workflow.get("enabled")
            elif command.startswith("wf_run:"):
                slug = command.split(":", 1)[1]
                token = run_tokens[slug] = run_tokens.get(slug, 0) + 1
                for workflow in state.get("workflows", []):
                    workflow["running"] = workflow.get("slug") == slug
                state["workflows_running"] = slug

                def finish(target=slug, expected=token):
                    if run_tokens.get(target) != expected:
                        return
                    for workflow in state.get("workflows", []):
                        if workflow.get("slug") == target and workflow.get("running"):
                            workflow["running"] = False
                    if state.get("workflows_running") == target:
                        state["workflows_running"] = ""

                threading.Timer(3, finish).start()

    threading.Thread(target=consume, daemon=True, name="preview-commands").start()
    webapp.start_state_pusher()
    import logging
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    print(f"Dashboard preview: http://127.0.0.1:{args.port}  (settings saved under {scratch})")
    webapp.socketio.run(webapp.app, host="127.0.0.1", port=args.port, debug=False,
                        allow_unsafe_werkzeug=True, use_reloader=False)


if __name__ == "__main__":
    main()
