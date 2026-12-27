# web/app.py - Flask + SocketIO web server
"""
Web dashboard server for the Idle Obelisk Miner Bot.
Provides real-time status, controls, and log streaming.
"""
import os
import sys
import time
import socket
import threading
import subprocess
from io import BytesIO
from pathlib import Path
from datetime import datetime
from queue import Queue

from flask import Flask, make_response, render_template, request, jsonify, send_file
from flask_socketio import SocketIO

from web.security import peer_may_read_state, enforce_dashboard_access_policy, check_socketio_access, socketio_origin_allowed
from web.secret_key import load_or_create_secret_key
from web.state_builder import build_state_dict
from web.config_api import config_bp
from web.targets_api import targets_bp
from web.arch_api import arch_bp
from web.notices_api import notices_bp
from web.incidents_api import incidents_bp
from web.inspector_api import inspector_bp
from web.agent_jobs_api import agent_jobs_bp
from web.combos_api import combos_bp

BASE_DIR = Path(__file__).resolve().parent.parent

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "web" / "templates"),
    static_folder=str(BASE_DIR / "web" / "static"),
)
app.config["SECRET_KEY"] = load_or_create_secret_key(BASE_DIR / "config" / "web_secret.json")

socketio = SocketIO(app, async_mode="threading", cors_allowed_origins=socketio_origin_allowed)

app.register_blueprint(config_bp)
app.register_blueprint(targets_bp)
app.register_blueprint(arch_bp)
app.register_blueprint(notices_bp)
app.register_blueprint(incidents_bp)
app.register_blueprint(inspector_bp)
app.register_blueprint(agent_jobs_bp)
app.register_blueprint(combos_bp)

_bot_thread = None
_bot_started = False

command_queue = Queue()

_log_buffer = []
_log_buffer_lock = threading.Lock()
_LOG_BUFFER_MAX = 500


# ============ SECURITY HOOK ============

@app.before_request
def _before_request():
    return enforce_dashboard_access_policy()


# ============ LOGGING ============

def push_log(msg: str):
    ts = datetime.now().strftime("%H:%M:%S")
    entry = {"ts": ts, "msg": msg}
    with _log_buffer_lock:
        _log_buffer.append(entry)
        if len(_log_buffer) > _LOG_BUFFER_MAX:
            _log_buffer.pop(0)
    try:
        socketio.emit("log_entry", entry)
    except Exception:
        pass


def push_toast(msg: str, error: bool = False):
    """Push a toast notification to all connected dashboards."""
    try:
        socketio.emit("toast", {"msg": msg, "error": bool(error)})
    except Exception:
        pass


# ============ ROUTES ============

def _asset_version():
    """Newest modification time of the dashboard's scripts and stylesheet. It is appended
    to their URLs so a phone or home-screen app never pairs a new page with cached old
    scripts after an update."""
    static = BASE_DIR / "web" / "static"
    try:
        return int(max(p.stat().st_mtime for folder in ("js", "css") for p in (static / folder).glob("*")))
    except (OSError, ValueError):
        return 0


@app.route("/")
def index():
    initial_state = {"started": False}
    if peer_may_read_state():
        try:
            initial_state = build_state_dict()
        except Exception:
            initial_state = {"started": False}
    page = make_response(render_template("index.html", v=_asset_version(),
                                         initial_state=initial_state))
    # The page carries state, so it must never be served again from a cache.
    page.headers["Cache-Control"] = "no-store"
    return page


@app.route("/api/state")
def api_state():
    try:
        data = build_state_dict()
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/arbiter")
def api_arbiter():
    """Arbiter experiment (shadow mode): the latest decision, its reasons and
    the belief ages (features/arbiter.py). Read-only."""
    try:
        from features import arbiter
        return jsonify(arbiter.latest())
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/report")
def api_report():
    """Morning report (features/report.py): the last `hours` (default 12) from
    bot.log, temp/metrics.csv and the other files the bot already writes.
    Read-only; the same _before_request origin/LAN checks as every /api/ route."""
    try:
        from features import report
        hours = request.args.get("hours", default=report.DEFAULT_HOURS, type=float)
        return jsonify(report.cached_report(hours))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/resources")
def api_resources():
    """Resources tab: the balances the bot last read (web/resources.py).
    Read-only; fetched only while the tab is open."""
    try:
        from web.resources import build_resources
        return jsonify(build_resources())
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/command", methods=["POST"])
def api_command():
    cmd = request.json.get("cmd", "")
    if cmd:
        # The dashboard's buttons never reach here: they emit over Socket.IO
        # (`on_command`). A POST is therefore a script, a tool or an agent, and
        # the pause log says so, so an unexplained pause can be attributed.
        command_queue.put((cmd, f"API request from {request.remote_addr}"))
        return jsonify({"ok": True, "cmd": cmd})
    return jsonify({"ok": False, "error": "no cmd"}), 400


@app.route("/api/logs")
def api_logs():
    with _log_buffer_lock:
        return jsonify(_log_buffer[-200:])


@app.route("/api/restart", methods=["POST"])
def api_restart():
    push_log("[WEB] Restart requested - relaunching process.")
    port = str(request.environ.get("SERVER_PORT", 6001))

    def _do_restart():
        time.sleep(0.5)
        _CREATE = 0
        if sys.platform == "win32":
            _CREATE = subprocess.CREATE_NO_WINDOW
        entry = os.path.join(str(BASE_DIR), "tray_runner.py")
        if not os.path.exists(entry):
            entry = os.path.join(str(BASE_DIR), "main.py")
        subprocess.Popen(
            [sys.executable, entry, port],
            cwd=str(BASE_DIR),
            creationflags=_CREATE,
        )
        os._exit(0)

    threading.Thread(target=_do_restart, daemon=True).start()
    return jsonify({"ok": True, "msg": "Restarting..."})


@app.route("/api/incident", methods=["POST"])
def api_incident():
    """Save an incident bundle (core/flight_recorder.py) to temp/incidents/.
    Body: {"reason": optional short text}. Origin/LAN checks run in
    _before_request like every /api/ route."""
    from core import flight_recorder
    body = request.get_json(silent=True) or {}
    reason = str(body.get("reason") or "manual")[:60] if isinstance(body, dict) else "manual"
    try:
        path = flight_recorder.dump_incident(reason, "dashboard Save incident")
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    push_log(f"[INCIDENT] saving {os.path.basename(path)} (recorder "
             f"{'on' if flight_recorder.enabled() else 'off: state and log only'})")
    try:
        shown = os.path.relpath(path, str(BASE_DIR))
    except ValueError:      # another drive on Windows
        shown = path
    return jsonify({"ok": True, "path": shown,
                    "recorder": flight_recorder.stats()})


@app.route("/api/screenshot")
def api_screenshot():
    """Serve the newest allowed screenshot from ./temp/."""
    from config import settings as s
    from core.screen_cache import latest_cached_png
    allowed = getattr(s, "SCREENSHOT_VIEWER_FILES", ["star_stream_scr.png", "wf_scr.png"])
    data, filename = latest_cached_png(allowed)
    if data is None:
        return jsonify({"error": "no screenshot"}), 404
    return send_file(BytesIO(data), mimetype="image/png", download_name=filename,
                     max_age=0)


# ============ LOG FILTER SYNC ============

_log_filters = []
_log_filters_lock = threading.Lock()

# ============ GEM STATS VISIBILITY SYNC ============

_gs_visibility = {"gem": True, "actions": True}
_gs_visibility_lock = threading.Lock()


# ============ SOCKETIO EVENTS ============

@socketio.on("connect")
def on_connect():
    if not check_socketio_access():
        return False
    try:
        data = build_state_dict()
        socketio.emit("bot_state", data, to=request.sid)
    except Exception:
        socketio.emit("bot_state", {"started": False}, to=request.sid)
    with _log_filters_lock:
        socketio.emit("log_filters_sync", _log_filters, to=request.sid)
    with _gs_visibility_lock:
        socketio.emit("gs_visibility_sync", _gs_visibility, to=request.sid)


@socketio.on("command")
def on_command(data):
    if not check_socketio_access():
        return
    cmd = data.get("cmd", "") if isinstance(data, dict) else str(data)
    if cmd:
        # Every dashboard button comes through here (`dashboard-core.js` emits
        # `command`), so this is a person clicking, not a script.
        command_queue.put((cmd, f"dashboard button at {request.remote_addr}"))


@socketio.on("log_filters_update")
def on_log_filters_update(data):
    global _log_filters
    if not check_socketio_access():
        return
    if not isinstance(data, list):
        return
    with _log_filters_lock:
        _log_filters = data
    socketio.emit("log_filters_sync", data)


@socketio.on("gs_visibility_update")
def on_gs_visibility_update(data):
    global _gs_visibility
    if not check_socketio_access():
        return
    if not isinstance(data, dict):
        return
    with _gs_visibility_lock:
        _gs_visibility = data
    socketio.emit("gs_visibility_sync", data)


# ============ PERIODIC STATE PUSH ============

def _state_push_loop():
    while True:
        try:
            # Drain any buffered startup logs from file_logger
            try:
                from core.file_logger import flush_pending
                flush_pending()
            except Exception:
                pass
            data = build_state_dict()
            socketio.emit("bot_state", data)
        except Exception:
            pass
        time.sleep(1.0)


def start_state_pusher():
    t = threading.Thread(target=_state_push_loop, daemon=True, name="state-pusher")
    t.start()


# ============ BOT THREAD ============

def start_bot_thread():
    global _bot_thread, _bot_started

    if _bot_started:
        return

    def _run_bot():
        global _bot_started
        _bot_started = True
        try:
            from bot_app import run
            run()
        except Exception as e:
            push_log(f"[BOT] FATAL: {e}")
            _bot_started = False

    _bot_thread = threading.Thread(target=_run_bot, daemon=True, name="bot-main")
    _bot_thread.start()


def _local_ipv4_addrs():
    addrs = set()
    try:
        hostname = socket.gethostname()
        for res in socket.getaddrinfo(hostname, None, family=socket.AF_INET):
            ip = res[4][0]
            if ip and not ip.startswith("127."):
                addrs.add(ip)
    except Exception:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            addrs.add(ip)
    except Exception:
        pass
    return sorted(addrs)


def port_in_use(host, port) -> bool:
    """True when another process already listens on (host, port)."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if sys.platform != "win32":
            # Without it, TIME_WAIT connections of the previous server block
            # the test bind on macOS/Linux for up to a minute after a restart
            # (the server itself sets it too). A live listener still fails.
            # Not on Windows, where SO_REUSEADDR would allow binding over it.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return True
    return False


def run_server(host="0.0.0.0", port=6001, debug=False):
    """Start the web server and bot."""
    # A second launch (e.g. tray and main.py) used to start a full second bot
    # whose WebUI failed to bind; both then drove the same device with
    # separate action locks. Refuse before any bot thread starts.
    # Restarts launch the new process before the old one exits: wait briefly.
    for _attempt in range(10):
        if not port_in_use(host, port):
            break
        time.sleep(0.5)
    else:
        raise RuntimeError(f"port {port} is already in use - another bot instance is probably "
                           f"running; not starting a second bot")
    # Phase 2: the strategy store must exist before anything reads the mode;
    # ensure_store migrates a phase 1 configuration once (old keys kept) and
    # mirrors the policy switches into temp/workflow_auto.json.
    from features.policy import strategy as _strategy
    _strategy.ensure_store()
    start_state_pusher()
    start_bot_thread()

    local_ips = _local_ipv4_addrs()

    print(f"\n{'='*60}")
    print("  IDLE OBELISK MINER BOT - Web Dashboard")
    for ip in ["localhost"] + local_ips:
        print(f"  Open in browser: http://{ip}:{port}")
    print("  Press CTRL+C to stop")
    print(f"{'='*60}\n")

    import logging as _logging
    _logging.getLogger("werkzeug").setLevel(_logging.ERROR)
    _logging.getLogger("engineio.server").setLevel(_logging.ERROR)
    _logging.getLogger("socketio.server").setLevel(_logging.ERROR)

    socketio.run(app, host=host, port=port, debug=debug, allow_unsafe_werkzeug=True, use_reloader=False)
