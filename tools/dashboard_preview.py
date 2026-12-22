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
import json
import shutil
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path
from queue import Empty

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SCAN = {"enabled": True, "next_check_ts": 0, "next_check_remaining": 45}
MINIMAL = {
    "started": True, "game_running": True, "adb_connected": True, "adb_device": "preview",
    "automation_paused": False, "action_lock": {"locked": False}, "gems": {}, "cooldowns": {},
    "workflows_running": "", "workflows_reload_status": "idle",
    "workflows_reload_error": "", "gem_statistics_enabled": False, "screenshot_visible": True,
    "gem_statistics": {}, "freebies": {**SCAN, "claimed": 1, "diamonds": 10},
    "detect_level": {"enabled": True, "armed": True, "digits_loaded": 10,
                       "current": 150, "last_ts": 0, "last_age": 5, "last_error": ""},
    "detect_floor": {**SCAN, "current": 42, "stale": False, "source": "preview", "profiles": 0, "checks": {}},
    "lootbug": {**SCAN, "clicked": 3}, "founders": {**SCAN, "clicked": 1},
    "star_catcher": {"enabled": True, "taps": 12, "skipped": 0, "last_tap_ts": 0, "status": "watching",
                     "interval_s": 2, "watchers": []},
    "smart_craft": {**SCAN, "enabled": False, "crafted": 0, "bought": 0, "status": "", "trip": None},
    "items": {}, "emulator": {"enabled": False}, "notices": {**SCAN, "status": "Ready", "error": ""},
    "workflows": [
        {"slug": "floor_manager", "name": "Floors", "description": "Example watcher",
         "triggers": [{"every_s": 30, "variance_pct": 0}, {"watcher": "exp_buff"}],
         "enabled": True, "interval_s": 30, "next_remaining": 12, "step_count": 2, "running": False,
         "last_hit_ts": 0, "hits_today": 4, "run_count": 40, "last_status": "ok"},
        {"slug": "craft_and_buy", "name": "Craft All + Buy All", "description": "Example workflow",
         "triggers": [{"every_s": 300}],
         "enabled": True, "interval_s": 300, "next_remaining": 120, "step_count": 6, "running": True},
    ],
}
FEATURES = {"freebies_toggle": "freebies", "lootbug_toggle": "lootbug", "founders_toggle": "founders",
            "notices_toggle": "notices", "star_catcher_toggle": "star_catcher",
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

    webapp.build_state_dict = lambda: json.loads(json.dumps(state))
    webapp.app.config["TEMPLATES_AUTO_RELOAD"] = True
    webapp.app.jinja_env.auto_reload = True
    webapp._log_buffer.extend(logs)

    def consume():
        """Mock of bot_app's command dispatch: edits the snapshot only."""
        while True:
            try:
                command = webapp.command_queue.get(timeout=0.5)
            except Empty:
                continue
            webapp.push_log(f"[CMD] {command} (preview: nothing sent to the game)")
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

    threading.Thread(target=consume, daemon=True, name="preview-commands").start()
    webapp.start_state_pusher()
    import logging
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    print(f"Dashboard preview: http://127.0.0.1:{args.port}  (settings saved under {scratch})")
    webapp.socketio.run(webapp.app, host="127.0.0.1", port=args.port, debug=False,
                        allow_unsafe_werkzeug=True, use_reloader=False)


if __name__ == "__main__":
    main()
