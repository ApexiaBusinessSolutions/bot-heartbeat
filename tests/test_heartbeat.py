"""Tests for heartbeat.py. Standard library only: python -m unittest discover tests

The important tests are the ones asserting send() cannot raise. Everything else
is a convenience; that one is the promise.
"""

import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import heartbeat as hbmod   # noqa: E402

FIXED = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


class _Handler(BaseHTTPRequestHandler):
    received = []
    status = 200

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        _Handler.received.append(json.loads(self.rfile.read(n)))
        self.send_response(_Handler.status)
        self.end_headers()

    def log_message(self, *a):
        pass


class ServerCase(unittest.TestCase):
    def setUp(self):
        _Handler.received = []
        _Handler.status = 200
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/ping" % self.srv.server_address[1]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()


class TestPayload(unittest.TestCase):
    def test_only_documented_keys_are_added(self):
        hb = hbmod.Heartbeat("b", "http://x", interval_sec=60,
                             now_fn=lambda: FIXED)
        self.assertEqual(sorted(hb.build()),
                         ["bot_id", "interval_sec", "seq", "ts", "uptime_sec"])

    def test_user_fields_pass_through_untouched(self):
        hb = hbmod.Heartbeat("b", "http://x", now_fn=lambda: FIXED)
        p = hb.build(can_trade=False, reason="risk check", n=3)
        self.assertEqual(p["can_trade"], False)
        self.assertEqual(p["reason"], "risk check")
        self.assertEqual(p["n"], 3)

    def test_seq_increments(self):
        hb = hbmod.Heartbeat("b", "http://x", now_fn=lambda: FIXED)
        self.assertEqual([hb.build()["seq"] for _ in range(3)], [1, 2, 3])

    def test_interval_omitted_when_unset(self):
        hb = hbmod.Heartbeat("b", "http://x", now_fn=lambda: FIXED)
        self.assertNotIn("interval_sec", hb.build())


class TestNeverRaises(unittest.TestCase):
    """The core promise. Each of these would crash the host bot if send() leaked."""

    def _assert_silent(self, hb, **fields):
        errs = []
        hb.on_error = errs.append
        try:
            result = hb.send(**fields)
        except BaseException as e:            # noqa: BLE001 - that's the point
            self.fail("send() raised %r" % e)
        self.assertFalse(result)
        return errs

    def test_connection_refused(self):
        # port 1 on localhost: nothing is listening
        self._assert_silent(hbmod.Heartbeat("b", "http://127.0.0.1:1/x",
                                            timeout=0.5))

    def test_unresolvable_host(self):
        self._assert_silent(hbmod.Heartbeat(
            "b", "http://no-such-host.invalid/x", timeout=0.5))

    def test_malformed_url(self):
        self._assert_silent(hbmod.Heartbeat("b", "not-a-url", timeout=0.5))

    def test_unserializable_field(self):
        self._assert_silent(hbmod.Heartbeat("b", "http://127.0.0.1:1/x",
                                            timeout=0.5), obj=object())

    def test_no_url_and_no_spool(self):
        self._assert_silent(hbmod.Heartbeat("b"))

    def test_unwritable_spool(self):
        self._assert_silent(hbmod.Heartbeat(
            "b", spool_path=os.path.join(tempfile.gettempdir(),
                                         "no_such_dir_xyz", "s.jsonl")))

    def test_on_error_that_raises_is_contained(self):
        hb = hbmod.Heartbeat("b", "http://127.0.0.1:1/x", timeout=0.5)
        hb.on_error = lambda _m: (_ for _ in ()).throw(RuntimeError("boom"))
        try:
            hb.send()
        except BaseException as e:
            self.fail("a raising on_error escaped: %r" % e)


class TestTransport(ServerCase):
    def test_delivers_and_reports_true(self):
        hb = hbmod.Heartbeat("b", self.url, interval_sec=60)
        self.assertTrue(hb.send(can_trade=True))
        self.assertEqual(_Handler.received[0]["bot_id"], "b")
        self.assertEqual(_Handler.received[0]["can_trade"], True)

    def test_any_2xx_counts_as_delivered(self):
        for code in (200, 201, 202, 204):
            _Handler.status = code
            self.assertTrue(hbmod.Heartbeat("b", self.url).send(),
                            "HTTP %d should count as delivered" % code)

    def test_response_body_is_never_parsed(self):
        # 200 with a body that is not JSON at all -- healthchecks.io returns
        # "OK". Anything that reads the body would break here.
        _Handler.status = 200
        self.assertTrue(hbmod.Heartbeat("b", self.url).send())

    def test_server_error_does_not_raise_and_spools(self):
        _Handler.status = 500
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.jsonl")
            hb = hbmod.Heartbeat("b", self.url, spool_path=p, timeout=1)
            self.assertFalse(hb.send())
            with open(p, encoding="utf-8") as f:
                self.assertEqual(json.loads(f.readline())["bot_id"], "b")

    def test_env_var_is_used_when_no_url_given(self):
        os.environ["HEARTBEAT_URL"] = self.url
        try:
            self.assertTrue(hbmod.Heartbeat("b").send())
        finally:
            del os.environ["HEARTBEAT_URL"]


class TestRedaction(unittest.TestCase):
    def test_credential_bearing_path_is_stripped(self):
        secret = "https://hc-ping.com/2b1c3d4e-dead-beef-cafe-000000000000"
        out = hbmod.redact(secret)
        self.assertNotIn("2b1c3d4e", out)
        self.assertEqual(out, "https://hc-ping.com/...")

    def test_error_message_does_not_leak_the_path(self):
        errs = []
        hb = hbmod.Heartbeat("b", "http://127.0.0.1:1/super-secret-token",
                             timeout=0.5, on_error=errs.append)
        hb.send()
        self.assertTrue(errs)
        self.assertNotIn("super-secret-token", " ".join(errs))


if __name__ == "__main__":
    unittest.main(verbosity=2)
