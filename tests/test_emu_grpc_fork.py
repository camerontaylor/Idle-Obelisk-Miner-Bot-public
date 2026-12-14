"""gRPC and fork(): a live channel must not break forked children or stall
calls (live incident 2026-12-15, core/emu_grpc.FORK_SUPPORT_ENV).

Each case runs in a fresh interpreter: the switch only counts when it is set
before grpc is first imported. Needs grpcio and fork() (skipped on Windows
and where grpcio is not installed, as on CI).

Without the switch (grpcio 1.86, saturn, 2026-12-15) the same script gave
592 of 600 broken children ("FD from fork parent still in poll list") and 0
completed calls in 68 s; with it, 0 of 600 and normal calls in 1.7 s.
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRUE = shutil.which("true")

SCRIPT = r"""
import json, os, subprocess, sys, threading, time
sys.path.insert(0, sys.argv[1])
from concurrent import futures
from core import emu_grpc
grpc = emu_grpc._import_grpc()            # the bot's import: sets the switch first
srv = grpc.server(futures.ThreadPoolExecutor(4))
srv.add_generic_rpc_handlers((grpc.method_handlers_generic_handler(
    "t.S", {"E": grpc.unary_unary_rpc_method_handler(lambda req, ctx: req)}),))
port = srv.add_insecure_port("127.0.0.1:0")
srv.start()
call = grpc.insecure_channel(f"127.0.0.1:{port}").unary_unary("/t.S/E")
calls, stop = [0], []

def pump():                               # a call now and then, like taps and captures
    while not stop:
        call(b"x", timeout=1.0)
        calls[0] += 1
        time.sleep(0.02)

for _ in range(2):
    threading.Thread(target=pump, daemon=True).start()
bad, forks, t0 = 0, 0, time.monotonic()
# Keep forking for at least 1 s so the calls below are counted over a real window.
while forks < int(sys.argv[3]) or time.monotonic() - t0 < 1.0:
    forks += 1
    r = subprocess.run([sys.argv[2]], capture_output=True, text=True, timeout=10)
    if r.returncode != 0 or "fork parent" in r.stderr or "Check failed" in r.stderr:
        bad += 1
call(b"y", timeout=2.0)                   # the parent's channel still answers
stop.append(1)
print(json.dumps({"bad": bad, "forks": forks, "calls": calls[0], "secs": time.monotonic() - t0,
                  "env": os.environ.get(emu_grpc.FORK_SUPPORT_ENV)}), flush=True)
os._exit(0)
"""


def _grpc_installed():
    return importlib.util.find_spec("grpc") is not None


@unittest.skipUnless(hasattr(os, "fork") and TRUE and _grpc_installed(),
                     "needs fork(), a `true` binary and grpcio")
class ForkUnderLiveChannel(unittest.TestCase):
    def run_script(self, forks, env_extra=None):
        env = {k: v for k, v in os.environ.items() if k != "GRPC_ENABLE_FORK_SUPPORT"}
        env.update(env_extra or {})
        out = subprocess.run([sys.executable, "-I", "-c", SCRIPT, ROOT, TRUE, str(forks)],
                             capture_output=True, text=True, timeout=120, env=env, cwd=ROOT)
        lines = [l for l in out.stdout.splitlines() if l.startswith("{")]
        self.assertTrue(lines, out.stdout[-500:] + out.stderr[-1500:])
        return json.loads(lines[-1])

    def test_forks_under_a_live_channel_stay_clean(self):
        res = self.run_script(150)
        self.assertEqual(res["env"], "false")               # set by _import_grpc
        self.assertEqual(res["bad"], 0, res)                 # every child exec'd cleanly
        self.assertGreater(res["calls"], 10, res)           # calls kept completing meanwhile
        self.assertLess(res["secs"], 30, res)

    def test_an_explicit_setting_is_kept(self):
        res = self.run_script(1, {"GRPC_ENABLE_FORK_SUPPORT": "0"})
        self.assertEqual(res["env"], "0")


if __name__ == "__main__":
    unittest.main()
