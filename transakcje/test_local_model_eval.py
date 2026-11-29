"""The loopback stub exercises transport and scoring only. It is not a language model."""
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest

from . import local_model_eval as client

MODEL = "transport-stub:test"
PIN = "ab" * 32


@contextmanager
def stub_api(redirect=False):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, output):
            body = json.dumps(output).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            calls.append(self.path)
            if redirect:
                self.send_response(302)
                self.send_header("Location", "/should-never-be-followed")
                self.end_headers()
                return
            self.reply({"models": [{"name": MODEL, "digest": PIN, "size": 2_000_000,
                                    "details": {"format": "gguf"}}]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(body)
            generation = sum(isinstance(c, dict) for c in calls)
            answers = ['{"verdict":"UNKNOWN"}', 'not JSON', '{"verdict":"CONFIRMED"}', '{"verdict":"BLOCKED"}']
            self.reply({"model": MODEL, "done": True, "response": answers[(generation - 1) % len(answers)]})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", calls
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class TestLocalModel(unittest.TestCase):
    def test_enumerated_verdict_and_transport_restrictions(self):
        self.assertEqual(client.parse_verdict('{"verdict":"UNKNOWN"}'), "UNKNOWN")
        for raw in ('["UNKNOWN"]', '{"verdict":"UNKNOWN","command":"x"}', '{"verdict":"wrong"}',
                    '{"verdict":"UNKNOWN","verdict":"BLOCKED"}', 'text'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                client.parse_verdict(raw)
        for url in ("http://example.com", "http://10.0.0.1", "http://u@localhost",
                    "http://localhost/path", "https://127.0.0.1", "http://127.0.0.1/?x=1"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                client.local_address(url)
        self.assertEqual(client.local_address("http://[::1]:11434"), ("::1", 11434))
        with stub_api(redirect=True) as (address, calls):
            with self.assertRaisesRegex(ValueError, "302"):
                client.installed_digest(client.local_address(address), MODEL, 2)
            self.assertEqual(calls, ["/api/tags"])

    def test_full_transport_using_stub(self):
        with stub_api() as (address, calls), tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "stub-run"
            result = client.evaluate(MODEL, folder, address, 2, PIN, backend="test_stub")
            saved = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
            self.assertEqual(result, saved)
            self.assertEqual((result["backend"], result["identity_stable"]), ("test_stub", True))
            self.assertEqual((result["cases"], result["completed"], result["correct"],
                              result["incorrect"], result["no_valid_answer"]), (4, 4, 1, 2, 1))
            self.assertEqual(calls[0], "/api/tags")
            self.assertEqual(calls[-1], "/api/tags")
            for request in calls[1:-1]:
                self.assertEqual(request["format"], client.SCHEMA)
                self.assertFalse(request["stream"])
                observation = json.loads(request["prompt"].removeprefix(client.GUIDE))
                self.assertEqual(set(observation), {"case_id", "terms", "events", "receipt", "checkpoint"})
            with self.assertRaisesRegex(ValueError, "digest"):
                client.evaluate(MODEL, Path(temp) / "fail", address, 2, "12" * 32, backend="test_stub")
            self.assertFalse((Path(temp) / "fail").exists())

    def test_paired_fixture_selection(self):
        rows = client.selected_cases("paired")
        self.assertEqual(Counter(r["scenario"] for r in rows), dict.fromkeys(client.extended_calibration.SCENARIOS, 2))
        original_ids = {json.loads(line)["case_id"] for line in client.gzip.decompress(client.DATA.read_bytes()).splitlines()}
        self.assertFalse(original_ids.intersection(r["case_id"] for r in rows))
        self.assertEqual(len({r["case_id"] for r in rows}), 42)
        for case in rows:
            prompt = client.make_prompt(case)
            self.assertNotIn(case["scenario"], prompt[len(client.GUIDE):])
            for key in ("oracle_world", "oracle_observable", "methods", "policy", "stored_lines", "scenario"):
                self.assertNotIn('"' + key + '"', prompt)
