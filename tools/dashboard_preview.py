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

--from reads /api/state, /api/logs and /api/targets once from a running bot
(read-only GETs); the target list and its progress go into the temporary directory;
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
    from config.workflow_summaries import SUMMARIES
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
            "summary": SUMMARIES.get(slug, ""),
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


# ============ BOMBS & DRONES (preview) ============


def install_preview_combos(webapp, strategy_store):
    """Use the real /api/combos blueprint on the preview's temporary store,
    with a sample `now` answer so the card can be reviewed live (the preview
    never talks to the bot or a device)."""
    from web import combos_api

    def preview_now(record):
        switching = bool(record.drones.switching)
        if switching:
            status = "Elixir + Bomb Bear + Void (drone swapping on)"
        else:
            status = "drone swapping off: suits left as they are"
        return {"row": "other", "floor": 71, "exact": True,
                "auto": "plenty", "pulse": True, "clicks": 4, "backup": False,
                "drones": ["elixir", "bombbear", "void"],
                "suit_status": status,
                "why": "Everything else: Bomb of Plenty"}
    combos_api._now_payload = preview_now
    combos_api._queue_floor_manager = lambda: False
    # A fresh scratch store has no rows yet: put the demo rows in the scratch
    # copy only, so the card shows a changed row and two saved combos.
    try:
        if not strategy_store.store_available():
            # Rows and saved combos are refused without a saved section.
            strategy_store.set_active("leveling", confirm=True)
            strategy_store.set_active("deep", confirm=True)
        section = strategy_store._store_section()
        if not section.get("rows") and not section.get("saved_combos"):
            preset = section.get("active", "deep")
            demo = {
                "star": {"auto": "plenty", "pulse": "transmuter",
                         "extra": {"clicks": 0},
                         "drones": ["elixir", "bombbear", "starburst"], "steps": []},
                "target_ore": {"auto": "plenty", "pulse": "transmuter",
                               "extra": {"clicks": 0},
                               "drones": ["elixir", "bombbear", "void"], "steps": []},
                "target_veins": {"auto": "veinmorph", "pulse": "transmuter",
                                 "extra": {"clicks": 0},
                                 "drones": ["veinseeker", "void", "elixir"], "steps": []},
                "other": {"auto": "plenty", "pulse": "transmuter",
                          "extra": {"clicks": 0},
                          "drones": ["elixir", "bombbear", "void"],
                          "steps": [{"from": 43, "extra": {"clicks": 4}}]},
            }
            for row_id, value in demo.items():
                try:
                    strategy_store.set_row(row_id, value, preset=preset)
                except Exception:
                    pass
            for name in ("Star hold", "Vein farm"):
                try:
                    strategy_store.save_combo(name, demo["star"])
                except Exception:
                    pass
    except Exception:
        pass


def seed_targets(listed):
    """Use the `targets` of a running bot's /api/targets answer: the list and the
    progress go into the scratch files (so edits work), the cost amounts are
    shown as the bot gave them."""
    from config import build_targets
    from features import target_queue, targets
    rows = []
    for row in listed:
        fields = {key: row[key] for key in build_targets.FIELDS
                  if key in row and row[key] != row["defaults"].get(key)}
        rows.append({"upgrade": row["upgrade"], **({"ore": row["ore"]} if row.get("ore") else {}), **fields})
    build_targets.save(rows)
    costs = {}
    for row, live in zip(rows, listed):
        name = target_queue.target_name(row)
        if live["current_level"] is not None:
            targets.set_level(name, live["current_level"])
        if live["status"] == "active":
            targets._set_armed_saved(name)
        target_queue._last_result[name] = (live["status_text"], live["last_look"])
        # `last` and `age_s` are missing from a bot older than 2026-12-31.
        costs[name] = [{"last": None, "age_s": None, **cost} for cost in live["costs"]]
    computed = targets.cost_status
    targets.cost_status = lambda cfg: costs.get(cfg["name"]) or computed(cfg)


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
    "items": {}, "emulator": {"enabled": False}, "notices": {**SCAN, "status": "Ready", "error": ""},
    "workflows": _preview_workflows(time.time()),
}
FEATURES = {"star_catcher_toggle": "star_catcher"}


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

    state, logs, listed = MINIMAL, [], None
    if args.source:
        state = fetch_json(args.source.rstrip("/") + "/api/state")
        logs = fetch_json(args.source.rstrip("/") + "/api/logs")
        listed = fetch_json(args.source.rstrip("/") + "/api/targets").get("targets")
    if args.state:
        state = json.loads(Path(args.state).read_text(encoding="utf-8"))
    if args.logs:
        logs = json.loads(Path(args.logs).read_text(encoding="utf-8"))
    # Words this checkout has and an older bot does not.
    from config.config_workflows import _DEFAULT_WORKFLOWS
    from config.workflow_summaries import SUMMARIES
    from web import state_builder
    for row in state.get("workflows") or []:
        row["summary"] = SUMMARIES.get(row["slug"], "")
        if row["slug"] in _DEFAULT_WORKFLOWS:
            row["trigger_text"] = state_builder._trigger_text(row.get("triggers"), state_builder._watcher_says())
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
    if listed:
        seed_targets(listed)
    # The Archaeology view edits a copy of the plan and the builds; its search
    # writes into a scratch directory, so pressing Calculate in a preview can
    # never be mistaken by the live bot for a result.
    from config import arch_builds, arch_plan
    from features import arch_search
    arch_plan.PATH = scratch / "config" / "arch_plan.json"
    arch_builds.PATH = scratch / "config" / "arch_builds.json"
    arch_search.OUT_DIR = scratch / "temp" / "archaeology" / "search"
    for source, target in ((ROOT / "config" / "arch_plan.json", arch_plan.PATH),
                           (ROOT / "config" / "arch_builds.json", arch_builds.PATH)):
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
