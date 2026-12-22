"""core/emu_grpc.py without an emulator and without grpcio.

The wire codec, discovery, health and frame checks run against fakes; the
codec's byte layouts were cross-checked against stubs generated from
emulator_controller.proto (37.3.10) on saturn (docs/GRPC_MODE.md).
"""
import os
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

from core import emu_grpc as eg


def _image(width, height, pixels, rotation=0, fmt=2, timestamp=1234):
    rot = eg._field_varint(1, rotation)
    image_format = (eg._field_varint(1, fmt) + eg._field_bytes(2, rot)
                    + eg._field_varint(3, width) + eg._field_varint(4, height))
    return (eg._field_bytes(1, image_format) + eg._field_bytes(4, pixels)
            + eg._field_varint(6, timestamp))


def _status(booted=True, heartbeat=10, avd="obelisk"):
    entry = eg._field_bytes(1, b"avd.name") + eg._field_bytes(2, avd.encode())
    other = eg._field_bytes(1, b"hw.lcd.width") + eg._field_bytes(2, b"900")
    return (eg._field_bytes(1, b"37.3.10") + eg._field_varint(2, 99)
            + eg._field_varint(3, 1 if booted else 0)
            + eg._field_bytes(5, eg._field_bytes(1, other) + eg._field_bytes(1, entry))
            + eg._field_varint(6, heartbeat))


class CodecTests(unittest.TestCase):
    def test_requests_match_the_generated_protobuf_bytes(self):
        # Bytes produced by the protoc-generated classes (saturn, 2026-12-13).
        self.assertEqual(eg.encode_image_format_rgb888(), b"\x08\x02")
        self.assertEqual(eg.encode_touch(450, 900, 1), b"\n\x08\x08\xc2\x03\x10\x84\x07 \x01")
        self.assertEqual(eg.encode_touch(450, 900, 0), b"\n\x06\x08\xc2\x03\x10\x84\x07")
        self.assertEqual(eg.encode_touch(0, 0, 0), b"\n\x00")

    def test_parse_skips_fixed_width_fields_and_rejects_groups(self):
        data = (eg._field_varint(1, 5) + eg._varint((2 << 3) | 1) + b"\x00" * 8
                + eg._varint((3 << 3) | 5) + b"\x01\x02\x03\x04" + eg._field_bytes(4, b"xy"))
        fields = eg.parse_fields(data)
        self.assertEqual(fields[1], [5])
        self.assertEqual(fields[3], [b"\x01\x02\x03\x04"])
        self.assertEqual(fields[4], [b"xy"])
        with self.assertRaises(ValueError):
            eg.parse_fields(eg._varint((1 << 3) | 3))
        with self.assertRaises(ValueError):
            eg.parse_fields(eg._field_bytes(1, b"abc")[:-1])   # truncated

    def test_decode_image_and_status(self):
        image = eg.decode_image(_image(3, 2, b"\x01" * 18, rotation=0))
        self.assertEqual((image["width"], image["height"], image["rotation"], image["format"]),
                         (3, 2, 0, 2))
        self.assertEqual(len(image["pixels"]), 18)
        self.assertEqual(image["timestamp_us"], 1234)
        status = eg.decode_status(_status(heartbeat=42))
        self.assertTrue(status["booted"])
        self.assertEqual(status["heartbeat"], 42)
        self.assertEqual(status["hardware"]["avd.name"], "obelisk")
        self.assertEqual(status["version"], "37.3.10")

    def test_platform_config_fills_in_for_the_deprecated_hardware_config(self):
        # A later emulator may fill only platformConfig (field 8, map<string, string>).
        entry = eg._field_bytes(1, b"avd.name") + eg._field_bytes(2, b"obelisk")
        status = eg.decode_status(eg._field_varint(3, 1) + eg._field_bytes(8, entry))
        self.assertEqual(status["hardware"], {"avd.name": "obelisk"})


    def test_a_status_field_with_the_wrong_wire_type_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "field 3 has the wrong wire type"):
            eg.decode_status(eg._field_bytes(3, b"yes"))                 # booted as bytes
        with self.assertRaisesRegex(ValueError, "field 1 has the wrong wire type"):
            eg.decode_status(eg._field_varint(1, 37))                    # version as a varint
        with self.assertRaisesRegex(ValueError, "field 1 has the wrong wire type"):
            eg.decode_status(bytes([1 << 3 | 5]) + b"ABCD")              # version as fixed32
        with self.assertRaisesRegex(ValueError, "field 8 has the wrong wire type"):
            eg.decode_status(bytes([8 << 3 | 1]) + b"ABCDEFGH")          # platformConfig as fixed64


    def test_image_and_entry_fields_with_the_wrong_wire_type_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Image field 4 has the wrong wire type"):
            eg.decode_image(eg._field_varint(4, 7))                      # pixels as a varint
        with self.assertRaisesRegex(ValueError, "ImageFormat field 3 has the wrong wire type"):
            eg.decode_image(eg._field_bytes(1, eg._field_bytes(3, b"900")))
        rotation_as_varint = eg._field_bytes(1, eg._field_varint(2, 1))    # ImageFormat.rotation
        with self.assertRaisesRegex(ValueError, "ImageFormat field 2 has the wrong wire type"):
            eg.decode_image(rotation_as_varint)
        rotation = eg._field_bytes(1, eg._field_bytes(2, eg._field_bytes(1, b"P")))
        with self.assertRaisesRegex(ValueError, "Rotation field 1 has the wrong wire type"):
            eg.decode_image(rotation)                                       # Rotation.rotation as bytes
        entry_list = eg._field_bytes(5, eg._field_varint(1, 3))             # EntryList.entry as a varint
        with self.assertRaisesRegex(ValueError, "EntryList field 1 has the wrong wire type"):
            eg.decode_status(eg._field_varint(3, 1) + entry_list)
        entry = eg._field_varint(1, 5) + eg._field_bytes(2, b"x")           # key as a varint
        with self.assertRaisesRegex(ValueError, "entry field 1 has the wrong wire type"):
            eg.decode_status(eg._field_varint(3, 1) + eg._field_bytes(8, entry))


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.settings = types.SimpleNamespace(EMULATOR_GRPC_DISCOVERY_FILE="")
        patcher = mock.patch.object(eg, "s", self.settings)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(eg, "discovery_dirs", lambda: [self.folder.name])
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, name, **values):
        path = os.path.join(self.folder.name, name)
        with open(path, "w") as stream:
            for key, value in values.items():
                stream.write(f"{key.replace('_', '.')}={value}\n")
        return path

    def test_finds_the_file_of_the_pinned_serial(self):
        self.write("pid_1.ini", port_serial=5582, port_adb=5583, grpc_port=8582, grpc_token="other")
        self.write("pid_2.ini", port_serial=5554, port_adb=5555, grpc_port=8554,
                   grpc_token="T" * 88, avd_name="obelisk")
        endpoint = eg.find_endpoint("emulator-5554")
        self.assertEqual((endpoint.port, endpoint.address, endpoint.avd_name),
                         (8554, "127.0.0.1:8554", "obelisk"))
        self.assertEqual(endpoint.token, "T" * 88)
        self.assertNotIn("T" * 88, repr(endpoint))

    def test_configured_copy_wins_over_the_directory(self):
        copy = self.write("copy.ini", port_serial=5554, grpc_port=9000, grpc_token="tok", avd_name="a")
        self.settings.EMULATOR_GRPC_DISCOVERY_FILE = copy
        self.assertEqual(eg.find_endpoint("emulator-5554").port, 9000)

    def test_a_stale_matching_file_does_not_hide_a_usable_one(self):
        self.write("pid_1.ini", port_serial=5554, grpc_port=8554)            # stale: no token
        self.write("pid_2.ini", port_serial=5554, grpc_port=8556, grpc_token="tok")
        self.assertEqual(eg.find_endpoint("emulator-5554").port, 8556)

    def test_a_configured_file_that_fails_validation_is_reported_at_once(self):
        self.write("pid_2.ini", port_serial=5554, grpc_port=8556, grpc_token="tok")
        copy = self.write("copy.ini", port_serial=5554, grpc_port=9000)
        self.settings.EMULATOR_GRPC_DISCOVERY_FILE = copy
        with self.assertRaisesRegex(eg.GrpcUnavailable, "copy.ini: no grpc.token"):
            eg.find_endpoint("emulator-5554")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX only")
    def test_a_fifo_at_the_discovery_path_does_not_hang(self):
        fifo = os.path.join(self.folder.name, "pid_9.ini")
        os.mkfifo(fifo)
        with self.assertRaisesRegex(eg.GrpcUnavailable, "no discovery file"):
            eg.find_endpoint("emulator-5554")                           # skipped, not blocked

    def test_missing_pieces_are_unavailable(self):
        with self.assertRaisesRegex(eg.GrpcUnavailable, "not an emulator"):
            eg.find_endpoint("127.0.0.1:16384")
        with self.assertRaisesRegex(eg.GrpcUnavailable, "no discovery file"):
            eg.find_endpoint("emulator-5554")
        self.write("pid_3.ini", port_serial=5554, grpc_port=8554)
        with self.assertRaisesRegex(eg.GrpcUnavailable, "no grpc.token"):
            eg.find_endpoint("emulator-5554")


class FakeRpcError(Exception):
    def __init__(self, code):
        self._code = types.SimpleNamespace(name=code)

    def code(self):
        return self._code

    def details(self):
        return "details"


SERVICE_PATH = "/android.emulation.control.EmulatorController/"   # not eg.SERVICE: checks it


class FakeGrpc:
    """Handlers keyed by method name; calls are dispatched on the full path,
    so a wrong service prefix finds no handler."""
    RpcError = FakeRpcError

    def __init__(self, handlers):
        self.handlers = handlers
        self.calls = []
        self.channels = []

    def insecure_channel(self, address, options=()):
        self.channels.append((address, dict(options)))
        fake = self

        class Channel:
            def unary_unary(self, path):
                def call(request, timeout=None, metadata=()):
                    name = path[len(SERVICE_PATH):] if path.startswith(SERVICE_PATH) else None
                    fake.calls.append((name, request, timeout, metadata))
                    if name not in fake.handlers:
                        raise FakeRpcError("UNIMPLEMENTED")
                    result = fake.handlers[name](request)
                    if isinstance(result, Exception):
                        raise result
                    return result
                return call

            def close(self):
                pass
        return Channel()


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.endpoint = eg.Endpoint("emulator-5554", 8554, "secret-token", "obelisk", "test")
        self.status = _status()
        self.frame = _image(900, 1600, bytes(900 * 1600 * 3))
        self.grpc = FakeGrpc({"getStatus": lambda req: self.status,
                              "getScreenshot": lambda req: self.frame,
                              "sendTouch": lambda req: b""})
        env = mock.patch.object(eg, "_blocked", return_value=False)
        env.start()
        self.addCleanup(env.stop)
        self.client = eg.Client(self.endpoint, self.grpc)

    def test_channel_is_loopback_with_a_large_receive_limit_and_the_token_header(self):
        address, options = self.grpc.channels[0]
        self.assertEqual(address, "127.0.0.1:8554")
        self.assertGreaterEqual(options["grpc.max_receive_message_length"], 900 * 1600 * 3)
        self.assertEqual(options["grpc.enable_http_proxy"], 0)       # never via an http_proxy
        self.client.touch(1, 2, True)
        method, request, timeout, metadata = self.grpc.calls[-1]
        self.assertEqual(method, "sendTouch")
        self.assertEqual(dict(metadata)["authorization"], "Bearer secret-token")
        self.assertIsNotNone(timeout)
        self.assertNotIn("secret-token", repr(self.client))

    def test_health_check_needs_boot_and_the_same_avd(self):
        self.client.health_check()
        self.status = _status(avd="other")
        with self.assertRaisesRegex(eg.GrpcUnavailable, "avd.name"):
            self.client.health_check()
        self.status = _status(booted=False)
        with self.assertRaisesRegex(eg.GrpcUnavailable, "booted"):
            self.client.health_check()

    def test_screenshot_is_bgr_and_validated(self):
        pixels = bytearray(900 * 1600 * 3)
        pixels[0:3] = b"\x0a\x14\x1e"                             # RGB of pixel (0, 0)
        self.frame = _image(900, 1600, bytes(pixels))
        img = self.client.screenshot()
        self.assertEqual(img.shape, (1600, 900, 3))
        self.assertEqual(tuple(img[0, 0]), (0x1e, 0x14, 0x0a))
        bad = {"size": _image(1080, 1920, bytes(1080 * 1920 * 3)),
               "empty": _image(0, 0, b""),
               "bytes": _image(900, 1600, bytes(10)),
               "rotation": _image(900, 1600, bytes(900 * 1600 * 3), rotation=1)}
        for name, frame in bad.items():
            with self.subTest(name=name):
                self.frame = frame
                with self.assertRaises(eg.GrpcCallError):
                    self.client.screenshot()

    def test_undecodable_responses_are_call_errors(self):
        self.status = eg._varint(1 << 3)[:1] + b"\xff"                 # truncated varint
        with self.assertRaisesRegex(eg.GrpcCallError, "undecodable"):
            self.client.status()
        self.frame = eg._field_bytes(4, b"abc")[:-1]                    # truncated field
        with self.assertRaisesRegex(eg.GrpcCallError, "undecodable"):
            self.client.screenshot()

    def test_rpc_errors_become_call_errors(self):
        self.grpc.handlers["sendTouch"] = lambda req: FakeRpcError("DEADLINE_EXCEEDED")
        with self.assertRaisesRegex(eg.GrpcCallError, "DEADLINE_EXCEEDED"):
            self.client.touch(1, 2, False)


class NoDeviceTests(unittest.TestCase):
    def setUp(self):
        eg.reset()
        self.addCleanup(eg.reset)

    def test_no_device_blocks_before_any_channel(self):
        with mock.patch.dict(os.environ, {"OBELISK_NO_DEVICE": "1"}), \
                mock.patch.object(eg, "_import_grpc", side_effect=AssertionError("imported")), \
                mock.patch.object(eg, "find_endpoint", side_effect=AssertionError("discovered")):
            with self.assertRaisesRegex(eg.GrpcUnavailable, "OBELISK_NO_DEVICE"):
                eg.get_client("emulator-5554")

    def test_no_device_blocks_calls_on_an_existing_client(self):
        grpc = FakeGrpc({"sendTouch": lambda req: b""})
        client = eg.Client(eg.Endpoint("emulator-5554", 1, "t", "", "x"), grpc)
        with mock.patch.dict(os.environ, {"OBELISK_NO_DEVICE": "1"}):
            with self.assertRaises(RuntimeError):
                client.touch(1, 1, True)
        self.assertEqual(grpc.calls, [])

    def test_failed_setup_disables_grpc_for_the_process(self):
        with mock.patch.object(eg, "_blocked", return_value=False), \
                mock.patch.object(eg, "_import_grpc", return_value=FakeGrpc({})), \
                mock.patch.object(eg, "find_endpoint",
                                  side_effect=eg.GrpcUnavailable("no discovery file")) as find:
            for _ in range(2):
                with self.assertRaisesRegex(eg.GrpcUnavailable, "no discovery file"):
                    eg.get_client("emulator-5554")
            self.assertEqual(find.call_count, 1)
            self.assertEqual(eg.disabled_reason(), "no discovery file")

    def test_disable_turns_off_even_a_published_client_and_keeps_the_first_reason(self):
        # Capture giving up (2026-12-15 fork incident) must take input off gRPC too.
        client = mock.Mock()
        eg._clients["emulator-5554"] = client
        with mock.patch.object(eg, "_blocked", return_value=False):
            self.assertIs(eg.get_client("emulator-5554"), client)
            eg.disable("gRPC capture gave up (capture)")
            eg.disable("a later reason")
            with self.assertRaisesRegex(eg.GrpcUnavailable, "capture gave up"):
                eg.get_client("emulator-5554")
        self.assertEqual(eg.disabled_reason(), "gRPC capture gave up (capture)")

    def test_disabled_grpc_is_retried_after_a_doubling_back_off(self):
        # Owner 2026-12-22: retried with back-off instead of off until a restart.
        now = [1000.0]
        healthy = mock.Mock()
        builds = []

        def build(endpoint, grpc_module):
            builds.append(endpoint)
            if len(builds) == 1:
                bad = mock.Mock()
                bad.health_check.side_effect = eg.GrpcUnavailable("still down")
                return bad
            return healthy
        old = mock.Mock()
        eg._clients["emulator-5554"] = old
        with mock.patch.object(eg, "_blocked", return_value=False), \
                mock.patch.object(eg.time, "monotonic", side_effect=lambda: now[0]), \
                mock.patch.object(eg, "_import_grpc", return_value=FakeGrpc({})), \
                mock.patch.object(eg, "find_endpoint", return_value="ep"), \
                mock.patch.object(eg, "Client", side_effect=build):
            gen = eg.generation()
            eg.disable("gRPC capture gave up (decode)")
            self.assertEqual(eg.retry_in(), eg.RETRY_BASE_S)
            self.assertFalse(eg.try_recover("emulator-5554"))          # not due yet
            self.assertEqual(builds, [])
            now[0] += eg.RETRY_BASE_S
            self.assertFalse(eg.try_recover("emulator-5554"))          # health check failed
            self.assertEqual(eg.retry_in(), 2 * eg.RETRY_BASE_S)       # the wait doubled
            self.assertIsNotNone(eg.disabled_reason())
            now[0] += 2 * eg.RETRY_BASE_S
            self.assertTrue(eg.try_recover("emulator-5554"))
            self.assertIsNone(eg.disabled_reason())
            self.assertIs(eg.get_client("emulator-5554"), healthy)      # the old client is dropped
            old.close.assert_not_called()                              # kept for a pending lift
            self.assertEqual(eg.generation(), gen)                     # not confirmed yet
            eg.confirm()
            self.assertEqual(eg.generation(), gen + 1)
            eg.disable("again")                                        # soon after: longer wait
            self.assertEqual(eg.retry_in(), 4 * eg.RETRY_BASE_S)
            now[0] += eg.RETRY_RESET_S + 4 * eg.RETRY_BASE_S
            eg.reset()
            eg.confirm()
            now[0] += eg.RETRY_RESET_S
            eg.disable("after a long good spell")
            self.assertEqual(eg.retry_in(), eg.RETRY_BASE_S)           # starts over
            # ... once (CodeRabbit, PR #135): an unconfirmed recovery that fails again doubles
            now[0] += eg.RETRY_BASE_S
            self.assertTrue(eg.try_recover("emulator-5554"))
            self.assertTrue(eg.awaiting_confirm())
            eg.disable("its audit failed")
            self.assertFalse(eg.awaiting_confirm())
            self.assertEqual(eg.retry_in(), 2 * eg.RETRY_BASE_S)

    def test_the_fork_switch_is_set_before_grpc_is_imported(self):
        seen = []
        real_import = __import__

        def spy(name, *args, **kwargs):
            if name == "grpc":
                seen.append(os.environ.get(eg.FORK_SUPPORT_ENV))
                return FakeGrpc({})
            return real_import(name, *args, **kwargs)
        env = {k: v for k, v in os.environ.items() if k != eg.FORK_SUPPORT_ENV}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch("builtins.__import__", spy):
            eg._import_grpc()
        self.assertEqual(seen, ["false"])

    def test_setup_runs_outside_the_lock_and_a_late_candidate_is_closed(self):
        # AGENTS.md: no metadata lock held while waiting. Two first uses race:
        # one candidate is published, the other closed; both get the same client.
        endpoint = eg.Endpoint("emulator-5554", 1, "t", "", "x")
        created, published = [], []

        class Candidate:
            def __init__(self, ep, grpc_module):
                self.closed = False
                created.append(self)

            def health_check(inner):
                test.assertFalse(eg._lock.locked())               # the lock is free meanwhile
                if len(created) == 1:                              # the first one is slow:
                    published.append(eg.get_client("emulator-5554"))   # another caller wins
                return {}

            def close(self):
                self.closed = True
        test = self
        with mock.patch.object(eg, "_blocked", return_value=False), \
                mock.patch.object(eg, "_import_grpc", return_value=FakeGrpc({})), \
                mock.patch.object(eg, "find_endpoint", return_value=endpoint), \
                mock.patch.object(eg, "Client", Candidate):
            first = eg.get_client("emulator-5554")
        self.assertIs(first, published[0])
        self.assertIs(first, created[1])
        self.assertTrue(created[0].closed)
        self.assertFalse(created[1].closed)

    def test_a_failed_setup_keeps_grpc_when_a_concurrent_one_succeeded(self):
        endpoint = eg.Endpoint("emulator-5554", 1, "t", "", "x")
        healthy = types.SimpleNamespace(close=lambda: None)
        calls = []

        class Candidate:
            def __init__(self, ep, grpc_module):
                pass

            def health_check(self):
                calls.append(1)
                eg._clients["emulator-5554"] = healthy           # another caller published
                raise eg.GrpcCallError("UNAVAILABLE (transient)")

            def close(self):
                pass
        with mock.patch.object(eg, "_blocked", return_value=False), \
                mock.patch.object(eg, "_import_grpc", return_value=FakeGrpc({})), \
                mock.patch.object(eg, "find_endpoint", return_value=endpoint), \
                mock.patch.object(eg, "Client", Candidate):
            self.assertIs(eg.get_client("emulator-5554"), healthy)
        self.assertIsNone(eg.disabled_reason())


if __name__ == "__main__":
    unittest.main()
