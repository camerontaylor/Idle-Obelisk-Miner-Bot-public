# features/emulator_restart.py - Periodic BlueStacks restart (memory leak)
"""
BlueStacks (HD-Player.exe) leaks memory over many hours until Windows runs low
on virtual memory and the Android VM shuts itself down. With
EMULATOR_RESTART_ENABLED (default off) this worker restarts the emulator the
bot is connected to and relaunches the game.

Every EMULATOR_RESTART_CHECK_S, without the action lock:
    - find the HD-Player process that listens on the bot's ADB port (several
      BlueStacks instances may run; only this one is touched),
    - read its uptime and private memory (ctypes, no extra packages).

A restart is due when the uptime exceeds EMULATOR_RESTART_INTERVAL_H or the
private memory exceeds EMULATOR_RESTART_MEMORY_GB. The worker then waits for
the action lock (listed in state.workflows_waiting, so a yielding feature pauses),
holds it for the whole restart and:
    1. adb disconnect, taskkill /PID <pid> /F, wait until the process is gone,
    2. start HD-Player.exe --instance <name> --cmd launchApp --package <pkg>,
    3. poll adb connect + sys.boot_completed up to EMULATOR_BOOT_TIMEOUT_S,
    4. start the game with monkey if it is not in front,
    5. wait for the game on a fresh screenshot (is_game_running(force=True)),
    6. save that frame to temp/emulator_restart/ (popups after relaunch are
       not handled yet).
Only a game seen on a fresh frame counts as success. A failed restart is
retried once; a second failure switches the feature off until the next bot
start. Pause after current postpones a restart.
"""
import ctypes
import re
import subprocess
import sys
import threading
import time
from ctypes import wintypes

import config.app_state as state
import config.settings as s
from core.file_logger import bot_log

_WAIT_KEY = "emulator_restart"
_GONE_TIMEOUT_S = 20.0
_RETRY_DELAY_S = 60.0
_LOCK_WAIT_MAX_S = 900.0
_POLL_S = 5.0
_IMAGE = "HD-Player.exe"

_thread = None
_stop_evt = threading.Event()

_CREATE_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_DETACHED = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP) if sys.platform == "win32" else 0


class RestartError(Exception):
    pass


def _log(msg, level="FULL"):
    bot_log(msg, level)


def _run(args, timeout=15):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          timeout=timeout, creationflags=_CREATE_FLAGS)


def _adb(*args, timeout=15):
    from core.adb_helper import _run_adb_raw
    return _run_adb_raw(*args, timeout=timeout)


# ---------- process lookup ----------

def adb_port(device: str):
    """ADB TCP port of a device serial: '127.0.0.1:5555' -> 5555,
    'emulator-5554' -> 5555. None when the serial has no local port."""
    m = re.fullmatch(r"(?:127\.0\.0\.1|localhost):(\d+)", device or "")
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"emulator-(\d+)", device or "")
    return int(m.group(1)) + 1 if m else None


def listening_pid(netstat_out: str, port: int):
    """PID listening on 127.0.0.1/0.0.0.0:<port> in `netstat -ano` output."""
    for line in netstat_out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0] == "TCP" and parts[3] == "LISTENING":
            if parts[1].rsplit(":", 1)[-1] == str(port):
                return int(parts[4])
    return None


def image_name(pid: int):
    out = _run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"]).stdout
    for line in out.splitlines():
        cells = [c.strip('"') for c in line.split('","')]
        if len(cells) >= 2 and cells[1] == str(pid):
            return cells[0]
    return None


def find_player(device: str):
    """PID of the HD-Player behind the bot's ADB port, or None."""
    port = adb_port(device)
    if port is None:
        return None
    pid = listening_pid(_run(["netstat", "-ano", "-p", "TCP"]).stdout, port)
    if pid is None or (image_name(pid) or "").lower() != _IMAGE.lower():
        return None
    return pid


class _PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t)]


def process_stats(pid: int):
    """(uptime_s, private_bytes) of a process, or None when it cannot be read."""
    if sys.platform != "win32":
        return None
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    handle = k32.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            return None
        created = (times[0].dwHighDateTime << 32 | times[0].dwLowDateTime) / 1e7 - 11644473600
        pmc = _PMC()
        pmc.cb = ctypes.sizeof(pmc)
        if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
            return None
        return max(0.0, time.time() - created), int(pmc.PrivateUsage)
    finally:
        k32.CloseHandle(handle)


def due_reason(uptime_s: float, private_bytes: int):
    """Why a restart is due ('' when not)."""
    hours = uptime_s / 3600.0
    gb = private_bytes / 1024 ** 3
    if gb >= float(s.EMULATOR_RESTART_MEMORY_GB):
        return f"private memory {gb:.1f} GB >= {float(s.EMULATOR_RESTART_MEMORY_GB):g} GB"
    if hours >= float(s.EMULATOR_RESTART_INTERVAL_H):
        return f"uptime {hours:.1f} h >= {float(s.EMULATOR_RESTART_INTERVAL_H):g} h"
    return ""


# ---------- restart ----------

def _process_gone(pid: int) -> bool:
    return image_name(pid) is None


def _boot_completed(device: str) -> bool:
    _adb("connect", device, timeout=10)
    p = _adb("-s", device, "shell", "getprop", "sys.boot_completed", timeout=10)
    return p.returncode == 0 and p.stdout.strip() == "1"


def _game_in_front(device: str, package: str) -> bool:
    p = _adb("-s", device, "shell", "dumpsys window | grep -m1 mCurrentFocus", timeout=15)
    return package in (p.stdout or "")


def _save_frame():
    """Keep the first frame after a relaunch (to build popup templates)."""
    try:
        import cv2
        from core.screen_cache import get_screen
        img, _, _ = get_screen("emulator_scr", max_age=0, force=True, color=True)
        if img is None:
            return ""
        folder = s.TEMP_DIR / "emulator_restart"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{time.strftime('%Y%m%d_%H%M%S')}_relaunch.png"
        cv2.imwrite(str(path), img)
        return str(path)
    except Exception as exc:
        _log(f"[EMULATOR] could not save the relaunch frame: {type(exc).__name__}: {exc}")
        return ""


def _restart_once(device: str, pid):
    """Kill (when running) and start the emulator, relaunch the game.
    Raises RestartError unless the game is seen on a fresh frame."""
    from core.adb_helper import ensure_connected
    from core.game_state import is_game_running
    package = s.EMULATOR_GAME_PACKAGE
    state.emulator_restarting = True
    try:
        _adb("disconnect", device, timeout=10)
        if pid is not None:
            p = _run(["taskkill", "/PID", str(pid), "/F"], timeout=20)
            _log(f"[EMULATOR] taskkill PID {pid}: {(p.stdout or p.stderr).strip()}")
            deadline = time.time() + _GONE_TIMEOUT_S
            while not _process_gone(pid):
                if time.time() > deadline:
                    raise RestartError(f"HD-Player PID {pid} still running {_GONE_TIMEOUT_S:g}s after taskkill")
                time.sleep(1.0)
            time.sleep(3.0)                       # let BlueStacks release its files and ports
        args = [s.EMULATOR_HD_PLAYER_PATH, "--instance", s.EMULATOR_INSTANCE,
                "--cmd", "launchApp", "--package", package]
        try:
            subprocess.Popen(args, creationflags=_DETACHED, close_fds=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as exc:
            raise RestartError(f"could not start HD-Player: {exc}") from exc
        _log(f"[EMULATOR] started {' '.join(args)}")
        timeout = float(s.EMULATOR_BOOT_TIMEOUT_S)
        start = time.time()
        while not _boot_completed(device):
            if time.time() - start > timeout:
                raise RestartError(f"Android did not finish booting within {timeout:g}s")
            time.sleep(_POLL_S)
        _log(f"[EMULATOR] Android booted after {time.time() - start:.0f}s")
        ensure_connected(log_fn=lambda m: _log(m, "TXT"))
    finally:
        state.emulator_restarting = False
    launched = False
    while True:
        if _game_in_front(device, package) and is_game_running(force=True):
            break
        if not launched and not _game_in_front(device, package):
            _adb("-s", device, "shell", "monkey", "-p", package,
                 "-c", "android.intent.category.LAUNCHER", "1", timeout=20)
            _log(f"[EMULATOR] game not in front -> launched {package}")
            launched = True
        if time.time() - start > timeout:
            raise RestartError(f"game not running {timeout:g}s after the emulator start")
        time.sleep(_POLL_S)
    frame = _save_frame()
    return f"game running after {time.time() - start:.0f}s" + (f" (frame {frame})" if frame else "")


def restart(reason: str) -> bool:
    """Caller holds the action lock. One retry; a second failure disables the feature."""
    device = _device()
    for attempt in (1, 2):
        pid = find_player(device)
        _log(f"[EMULATOR] restart ({reason}), attempt {attempt}: device {device}, HD-Player PID {pid}")
        try:
            note = _restart_once(device, pid)
        except Exception as exc:
            msg = f"{type(exc).__name__}: {exc}" if not isinstance(exc, RestartError) else str(exc)
            _log(f"[EMULATOR] restart attempt {attempt} failed: {msg}")
            state.emulator_last_result = f"failed: {msg}"
            if attempt == 1:
                time.sleep(_RETRY_DELAY_S)
                continue
            state.emulator_restart_enabled = False
            state.emulator_last_result = f"failed twice, feature switched off: {msg}"
            _log("[EMULATOR] restart failed twice -> feature switched off until the next bot start")
            return False
        state.emulator_restarts = getattr(state, "emulator_restarts", 0) + 1
        state.emulator_last_restart_ts = time.time()
        state.emulator_last_result = f"ok ({reason}): {note}"
        _log(f"[EMULATOR] restart done: {note}")
        return True
    return False


def _device():
    from core.adb_helper import get_active_device
    return get_active_device()


# ---------- worker ----------

def _take_lock(lock) -> bool:
    """Wait for the action lock (listed as waiting so a yielding feature pauses).
    False when paused, stopped or still busy after _LOCK_WAIT_MAX_S."""
    waiting = getattr(state, "workflows_waiting", None)
    since = getattr(state, "workflows_waiting_since", None)
    if since is not None:
        since.setdefault(_WAIT_KEY, time.time())
    deadline = time.time() + _LOCK_WAIT_MAX_S
    try:
        while time.time() < deadline:
            if waiting is not None:
                waiting[_WAIT_KEY] = time.time()
            if getattr(state, "automation_paused", False) or _stop_evt.is_set():
                return False
            if lock.acquire(timeout=_POLL_S):
                return True
        return False
    finally:
        if waiting is not None:
            waiting.pop(_WAIT_KEY, None)
        if since is not None:
            since.pop(_WAIT_KEY, None)


def check_once() -> str:
    """One check. Returns idle | no_player | unreadable | ok | paused | busy | restarted | failed."""
    if not getattr(state, "emulator_restart_enabled", False):
        return "idle"
    device = _device()
    pid = find_player(device)
    if pid is None:
        state.emulator_status = f"no HD-Player listens on the ADB port of {device}"
        _log(f"[EMULATOR] {state.emulator_status} -> nothing to restart", "TXT")
        return "no_player"
    stats = process_stats(pid)
    if stats is None:
        state.emulator_status = f"cannot read HD-Player PID {pid}"
        _log(f"[EMULATOR] {state.emulator_status}")
        return "unreadable"
    uptime, private = stats
    state.emulator_uptime_s = uptime
    state.emulator_private_gb = private / 1024 ** 3
    state.emulator_status = f"PID {pid}: up {uptime / 3600:.1f} h, private {state.emulator_private_gb:.1f} GB"
    _log(f"[EMULATOR] {state.emulator_status}", "TXT")
    reason = due_reason(uptime, private)
    if not reason:
        return "ok"
    if getattr(state, "automation_paused", False):
        _log(f"[EMULATOR] restart due ({reason}) but automation is paused -> waiting")
        return "paused"
    lock = state.ingame_action_lock
    if lock.locked():
        _log(f"[EMULATOR] restart due ({reason}) -> waiting for the action lock")
    if not _take_lock(lock):
        _log("[EMULATOR] action lock not taken (paused, stopped or busy) -> next check")
        return "busy"
    try:
        if getattr(state, "automation_paused", False):
            return "paused"
        return "restarted" if restart(reason) else "failed"
    finally:
        lock.release()


def _worker():
    _log(f"[EMULATOR] worker started (enabled={state.emulator_restart_enabled}, "
         f"limits {float(s.EMULATOR_RESTART_INTERVAL_H):g} h / {float(s.EMULATOR_RESTART_MEMORY_GB):g} GB private)")
    while not _stop_evt.is_set():
        if not getattr(state, "emulator_restart_enabled", False):
            state.emulator_next_check_ts = 0.0
            if _stop_evt.wait(30.0):
                break
            continue
        try:
            check_once()
        except Exception as exc:
            _log(f"[EMULATOR] check error: {type(exc).__name__}: {exc}")
        interval = float(s.EMULATOR_RESTART_CHECK_S)
        state.emulator_next_check_ts = time.time() + interval
        _stop_evt.wait(interval)


def start():
    """Start the worker (idempotent). The feature is armed from EMULATOR_RESTART_ENABLED."""
    global _thread
    if _thread is not None:
        return
    state.emulator_restart_enabled = bool(getattr(s, "EMULATOR_RESTART_ENABLED", False))
    _stop_evt.clear()
    _thread = threading.Thread(target=_worker, daemon=True, name="emulator-restart-worker")
    _thread.start()
