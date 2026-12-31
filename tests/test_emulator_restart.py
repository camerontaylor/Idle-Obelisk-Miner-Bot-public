"""Emulator restart: process lookup, trigger limits, lock and pause handling,
the restart sequence with mocked subprocess/ADB, timeouts and the failure path."""
import importlib.util
from pathlib import Path
import sys
import threading
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
GB = 1024 ** 3

NETSTAT = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1200
  TCP    127.0.0.1:5555         0.0.0.0:0              LISTENING       74988
  TCP    127.0.0.1:5555         127.0.0.1:65008        ESTABLISHED     74988
  TCP    127.0.0.1:65008        127.0.0.1:5555         ESTABLISHED     41728
  TCP    127.0.0.1:5565         0.0.0.0:0              LISTENING       80000
"""


class Clock:
    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def strftime(self, *_):
        return "t"


class Base(unittest.TestCase):
    def setUp(self):
        self.settings = types.SimpleNamespace(
            EMULATOR_RESTART_ENABLED=True, EMULATOR_RESTART_INTERVAL_H=6.0, EMULATOR_RESTART_MEMORY_GB=40.0,
            EMULATOR_RESTART_CHECK_S=300.0, EMULATOR_HD_PLAYER_PATH=r"C:\BS\HD-Player.exe",
            EMULATOR_INSTANCE="Pie64", EMULATOR_GAME_PACKAGE="com.checkbox.minershminer",
            EMULATOR_BOOT_TIMEOUT_S=180.0, TEMP_DIR=Path("unused"))
        self.state = types.SimpleNamespace(
            ingame_action_lock=threading.Lock(), automation_paused=False, workflows_waiting={},
            workflows_waiting_since={}, emulator_restart_enabled=True, emulator_restarting=False,
            emulator_restarts=0, emulator_last_result="", emulator_status="")
        self.logs = []
        config_pkg = types.ModuleType("config")
        config_pkg.app_state, config_pkg.settings = self.state, self.settings
        stubs = {"config": config_pkg, "config.app_state": self.state, "config.settings": self.settings,
                 "core.file_logger": types.SimpleNamespace(bot_log=lambda m, l="FULL": self.logs.append(m))}
        spec = importlib.util.spec_from_file_location("emulator_restart_under_test",
                                                      ROOT / "features/emulator_restart.py")
        self.m = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, stubs):
            spec.loader.exec_module(self.m)
        self.clock = Clock()
        self.m.time = self.clock
        self.m._device = lambda: "127.0.0.1:5555"


class LookupTests(Base):
    def test_port_of_device_serials(self):
        self.assertEqual(self.m.adb_port("127.0.0.1:5555"), 5555)
        self.assertEqual(self.m.adb_port("emulator-5554"), 5555)
        self.assertIsNone(self.m.adb_port("R58M123ABC"))

    def test_listening_pid_ignores_connections_and_other_ports(self):
        self.assertEqual(self.m.listening_pid(NETSTAT, 5555), 74988)
        self.assertEqual(self.m.listening_pid(NETSTAT, 5565), 80000)
        self.assertIsNone(self.m.listening_pid(NETSTAT, 5585))

    def fake_run(self, image):
        def run(args, timeout=15):
            if args[0] == "netstat":
                return types.SimpleNamespace(stdout=NETSTAT, stderr="", returncode=0)
            if args[0] == "tasklist":
                return types.SimpleNamespace(stdout=f'"{image}","74988","Console","1","2,562,200 K"\n',
                                             stderr="", returncode=0)
            raise AssertionError(args)
        return run

    def test_only_hd_player_on_the_bot_port_is_accepted(self):
        self.m._run = self.fake_run("HD-Player.exe")
        self.assertEqual(self.m.find_player("127.0.0.1:5555"), 74988)
        self.m._run = self.fake_run("svchost.exe")
        self.assertIsNone(self.m.find_player("127.0.0.1:5555"))
        self.assertIsNone(self.m.find_player("R58M123ABC"))

    def test_limits(self):
        self.assertEqual(self.m.due_reason(5.9 * 3600, 39 * GB), "")
        self.assertIn("private memory 40.0 GB", self.m.due_reason(3600, 40 * GB))
        self.assertIn("uptime 6.0 h", self.m.due_reason(6 * 3600, 10 * GB))


class CheckTests(Base):
    def setUp(self):
        super().setUp()
        self.m.find_player = Mock(return_value=74988)
        self.stats = (3600.0, 10 * GB)
        self.m.process_stats = lambda pid: self.stats
        self.held = []
        self.m.restart = Mock(side_effect=lambda reason: self.held.append(self.state.ingame_action_lock.locked()) or True)

    def test_below_limits_does_nothing(self):
        self.assertEqual(self.m.check_once(), "ok")
        self.m.restart.assert_not_called()
        self.assertIn("private 10.0 GB", self.state.emulator_status)

    def test_disabled_reads_nothing(self):
        self.state.emulator_restart_enabled = False
        self.assertEqual(self.m.check_once(), "idle")
        self.m.find_player.assert_not_called()

    def test_missing_or_unreadable_player_is_never_restarted(self):
        self.m.find_player.return_value = None
        self.assertEqual(self.m.check_once(), "no_player")
        self.m.find_player.return_value = 74988
        self.m.process_stats = lambda pid: None
        self.assertEqual(self.m.check_once(), "unreadable")
        self.m.restart.assert_not_called()

    def test_due_restart_runs_with_the_lock_held_and_releases_it(self):
        self.stats = (7 * 3600.0, 10 * GB)
        self.assertEqual(self.m.check_once(), "restarted")
        self.assertEqual(self.held, [True])
        self.assertFalse(self.state.ingame_action_lock.locked())
        self.assertEqual(self.state.workflows_waiting, {})

    def test_pause_postpones_without_the_lock(self):
        self.stats = (3600.0, 50 * GB)
        self.state.automation_paused = True
        self.assertEqual(self.m.check_once(), "paused")
        self.m.restart.assert_not_called()

    def test_pause_requested_while_waiting_for_the_lock(self):
        self.stats = (3600.0, 50 * GB)
        lock = Mock()
        lock.locked.return_value = True
        seen = []

        def acquire(timeout):
            seen.append(dict(self.state.workflows_waiting))
            self.state.automation_paused = True
            return False
        lock.acquire.side_effect = acquire
        self.state.ingame_action_lock = lock
        self.assertEqual(self.m.check_once(), "busy")
        self.assertIn("emulator_restart", seen[0])              # long lock holders see it waiting
        self.assertEqual(self.state.workflows_waiting, {})
        self.m.restart.assert_not_called()
        lock.release.assert_not_called()

    def test_pause_set_just_before_the_lock_is_taken(self):
        self.stats = (3600.0, 50 * GB)
        lock = Mock()
        lock.locked.return_value = False

        def acquire(timeout):
            self.state.automation_paused = True
            return True
        lock.acquire.side_effect = acquire
        self.state.ingame_action_lock = lock
        self.assertEqual(self.m.check_once(), "paused")
        self.m.restart.assert_not_called()
        lock.release.assert_called_once()


class RestartTests(Base):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.alive = {74988}
        self.boot_after = 30.0        # seconds after the start until boot_completed is 1
        self.front_after = None       # seconds after boot until the game is in front without monkey
        self.monkeyed = False
        self.started_at = None
        self.kill_works = True

        def run(args, timeout=15):
            self.calls.append(("run", args[0]))
            if args[0] == "taskkill":
                if self.kill_works:
                    self.alive.discard(int(args[2]))
                return types.SimpleNamespace(stdout="SUCCESS", stderr="", returncode=0)
            raise AssertionError(args)
        self.m._run = run
        self.m.image_name = lambda pid: "HD-Player.exe" if pid in self.alive else None

        def adb(*args, timeout=15):
            self.calls.append(("adb",) + args)
            out = ""
            if "getprop" in args:
                ok = self.started_at is not None and self.clock.now - self.started_at >= self.boot_after
                out = "1\n" if ok else ""
            elif any("mCurrentFocus" in a for a in args):
                front = self.monkeyed or (self.front_after is not None and self.started_at is not None
                                          and self.clock.now - self.started_at >= self.front_after)
                out = "mCurrentFocus=Window{u0 com.checkbox.minershminer/.RunnerActivity}" if front else "Launcher"
            elif "monkey" in args:
                self.monkeyed = True
            return types.SimpleNamespace(stdout=out, stderr="", returncode=0)
        self.m._adb = adb

        def popen(args, **kw):
            self.calls.append(("popen", tuple(args)))
            self.started_at = self.clock.now
            return Mock()
        self.popen = popen
        self.game = Mock(side_effect=lambda force=False: self.monkeyed or self.front_after is not None)
        self.m._save_frame = lambda: "frame.png"
        self.mods = patch.dict(sys.modules, {
            "core.adb_helper": types.SimpleNamespace(ensure_connected=Mock(return_value=True)),
            "core.game_state": types.SimpleNamespace(is_game_running=self.game)})
        self.mods.start()
        self.addCleanup(self.mods.stop)
        self.m.find_player = lambda device: next(iter(self.alive), None)

    def run_restart(self):
        with patch.object(self.m.subprocess, "Popen", side_effect=self.popen):
            return self.m.restart("uptime 7.0 h >= 6 h")

    def test_kill_start_boot_and_launch_the_game(self):
        flags = []
        self.game.side_effect = lambda force=False: flags.append(self.state.emulator_restarting) or self.monkeyed
        self.assertTrue(self.run_restart())
        kinds = [c[0] if c[0] != "adb" else "adb " + c[1] for c in self.calls]
        self.assertEqual(kinds[:3], ["adb disconnect", "run", "popen"])
        self.assertEqual(self.calls[1], ("run", "taskkill"))
        popen = next(c for c in self.calls if c[0] == "popen")[1]
        self.assertEqual(popen, (r"C:\BS\HD-Player.exe", "--instance", "Pie64", "--cmd", "launchApp",
                                 "--package", "com.checkbox.minershminer"))
        self.assertEqual(sum(1 for c in self.calls if "monkey" in c), 1)
        self.assertEqual((self.state.emulator_restarts, self.state.emulator_restarting), (1, False))
        self.assertTrue(self.state.emulator_last_result.startswith("ok"))
        self.assertTrue(flags and not any(flags))                # game check runs after the flag is cleared
        self.assertTrue(self.state.emulator_restart_enabled)

    def test_game_already_in_front_is_not_launched_again(self):
        self.front_after = 25.0        # in front by the time Android reports booted
        self.assertTrue(self.run_restart())
        self.assertFalse(any("monkey" in c for c in self.calls))

    def test_no_player_running_only_starts_it(self):
        self.alive = set()
        self.assertTrue(self.run_restart())
        self.assertFalse(any(c == ("run", "taskkill") for c in self.calls))

    def test_boot_timeout_retries_once_then_switches_off(self):
        self.boot_after = 10 ** 6
        self.assertFalse(self.run_restart())
        self.assertEqual(sum(1 for c in self.calls if c[0] == "popen"), 2)
        self.assertFalse(self.state.emulator_restart_enabled)
        self.assertEqual(self.state.emulator_restarts, 0)
        self.assertIn("did not finish booting", self.state.emulator_last_result)
        self.assertFalse(self.state.emulator_restarting)

    def test_game_never_seen_is_a_failure(self):
        self.game.side_effect = lambda force=False: False
        self.assertFalse(self.run_restart())
        self.assertIn("game not running", self.state.emulator_last_result)
        self.assertFalse(self.state.emulator_restart_enabled)

    def test_failed_kill_never_starts_a_second_player(self):
        self.kill_works = False
        self.assertFalse(self.run_restart())
        self.assertFalse(any(c[0] == "popen" for c in self.calls))
        self.assertIn("still running", self.state.emulator_last_result)

    def test_first_failure_then_success(self):
        attempts = []
        real = self.m._restart_once

        def once(device, pid):
            attempts.append(pid)
            if len(attempts) == 1:
                raise self.m.RestartError("boom")
            return real(device, pid)
        self.m._restart_once = once
        self.assertTrue(self.run_restart())
        self.assertEqual(len(attempts), 2)
        self.assertTrue(self.state.emulator_restart_enabled)
        self.assertEqual(self.state.emulator_restarts, 1)


class GameCheckGuardTests(unittest.TestCase):
    def test_is_game_running_skips_captures_while_restarting(self):
        import config.app_state as state
        from core import game_state
        with patch.object(state, "emulator_restarting", True, create=True), \
                patch.object(game_state, "_check_game_running", side_effect=AssertionError("captured")):
            self.assertFalse(game_state.is_game_running(force=True))
            self.assertFalse(state.game_running)


class SettingsTests(unittest.TestCase):
    def test_emulator_settings_are_validated(self):
        from config.validation import validate_settings
        good = {"EMULATOR_RESTART_ENABLED": False, "EMULATOR_RESTART_INTERVAL_H": 6,
                "EMULATOR_RESTART_MEMORY_GB": 40, "EMULATOR_RESTART_CHECK_S": 300,
                "EMULATOR_HD_PLAYER_PATH": r"C:\Program Files\BlueStacks_nxt\HD-Player.exe",
                "EMULATOR_INSTANCE": "Pie64", "EMULATOR_GAME_PACKAGE": "com.checkbox.minershminer",
                "EMULATOR_BOOT_TIMEOUT_S": 180}
        validate_settings({"emulator": good})
        for bad in ({"EMULATOR_RESTART_ENABLED": "yes"}, {"EMULATOR_RESTART_INTERVAL_H": 0},
                    {"EMULATOR_HD_PLAYER_PATH": "HD-Player.exe"},
                    {"EMULATOR_INSTANCE": "Pie64; calc"},
                    {"EMULATOR_GAME_PACKAGE": "com.x; reboot"}):
            with self.assertRaises(ValueError):
                validate_settings({"emulator": bad})

    def test_saved_settings_reach_the_settings_module(self):
        from config.user_overrides import apply_overrides_to_settings
        target = {}
        apply_overrides_to_settings(target, {"emulator": {"EMULATOR_RESTART_ENABLED": True,
                                                          "EMULATOR_RESTART_MEMORY_GB": 30}})
        self.assertEqual((target["EMULATOR_RESTART_ENABLED"], target["EMULATOR_RESTART_MEMORY_GB"]), (True, 30))


if __name__ == "__main__":
    unittest.main()
