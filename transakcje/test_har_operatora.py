"""A HAR can correlate signed lab receipts. Imported templates and duplicates cannot pass."""
import base64
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import threading
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler, Request
import unittest
from unittest.mock import patch

from . import har_operatora as har
from . import proba_operatora as station


class ManualHarTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "run"
        station.prepare(self.directory)
        self.plan_path = self.directory / "requests.json"
        self.plan = json.loads(self.plan_path.read_bytes())["requests"]
        self.templates = json.loads(har.prepare(self.directory).read_bytes())
        self.responses = [({"id": req["case_id"], "receipt_id": f"{i:0128x}"}, 1 if i in (0, 3) else 0)
                          for i, req in enumerate(self.plan)]

    def save_plan(self):
        self.plan_path.write_text(json.dumps({"format": "meta-bom/manual-operator-requests/1",
                                             "requests": self.plan}), encoding="utf-8")

    def report(self, entries):
        path = self.directory / "export.har"
        path.write_text(json.dumps({"log": {"version": "1.2", "entries": entries}}), encoding="utf-8")
        with patch.object(har, "signed_results", return_value=self.responses), patch("socket.socket") as sock:
            result = har.correlate(self.directory, path)
            sock.assert_not_called()
        return result

    def recorded(self):
        entries = deepcopy(self.templates["log"]["entries"])
        for i, entry in enumerate(entries):
            entry["_artexExchangeId"] = f"capture-{i}"
            entry["response"]["status"] = har.STEPS[i][0]
            content = base64.b64encode(json.dumps(self.responses[i][0]).encode()).decode()
            entry["response"]["content"] = {"text": content, "encoding": "base64"}
        return entries

    def test_templates_alone_have_zero_responses(self):
        entries = self.templates["log"]["entries"]
        report = self.report(entries)
        self.assertFalse(report["all_four_correlated"])
        self.assertEqual([r["unsent_records"] for r in report["steps"]], [1] * 4)
        self.assertTrue(all(e["response"]["status"] == 0 and e["request"]["url"].startswith(har.DOCKER + "/")
                            for e in entries))
        with self.assertRaises(FileExistsError):
            har.prepare(self.directory)

    def test_unique_complete_series_and_extra_unrelated_records(self):
        result = self.report(self.templates["log"]["entries"] + self.recorded() + [{"request": {"url": "other"}}])
        self.assertTrue(result["all_four_correlated"])
        self.assertFalse(result["operator_origin_authenticated_by_har"])
        self.assertEqual(result["autonomous_sessions_attributed"], 0)
        self.assertNotIn("/steps/", str(result))

    def test_wrong_status_body_reused_receipt_or_missing_case(self):
        entries = self.recorded()
        for change in ("status", "request", "receipt", "duplicate", "missing", "template_id", "duplicate_json", "wrong_target"):
            with self.subTest(change=change):
                attempt = deepcopy(entries)
                if change == "status":
                    attempt[0]["response"]["status"] = 403
                elif change == "request":
                    attempt[0]["request"]["postData"]["text"] = '{"key":"different"}'
                elif change == "receipt":
                    attempt[0]["response"]["content"] = attempt[3]["response"]["content"]
                elif change == "duplicate":
                    attempt.append(attempt[0])
                elif change == "missing":
                    attempt.pop()
                elif change == "duplicate_json":
                    text = attempt[0]["request"]["postData"]["text"]
                    attempt[0]["request"]["postData"]["text"] = '{"key":"different",' + text[1:]
                elif change == "template_id":
                    attempt[0]["_artexExchangeId"] = har.template_id(self.plan[0])
                else:
                    attempt[0]["request"]["url"] = attempt[0]["request"]["url"].replace("host.docker.internal","elsewhere")
                self.assertFalse(self.report(attempt)["all_four_correlated"])

    def test_plan_refuses_arbitrary_destination_headers_and_duplicate_cases(self):
        clean = deepcopy(self.plan)
        for part in ("url", "headers", "case"):
            self.plan = deepcopy(clean)
            if part == "url":
                self.plan[0]["url"] = "http://example.org/steps/" + "e" * 32
            elif part == "headers":
                self.plan[0]["headers"]["Authorization"] = "NOT-A-SECRET"
            else:
                self.plan[1]["case_id"] = self.plan[0]["case_id"]
            self.save_plan()
            with self.assertRaises(ValueError):
                har.read_plan(self.directory)


    def test_real_local_http_correlates_signed_effect_and_rejects_edit(self):
        entries = deepcopy(self.templates["log"]["entries"])
        client = build_opener(ProxyHandler({}))
        with station.build_server(self.directory, port=0) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                for req, entry in zip(self.plan, entries, strict=True):
                    url = f"http://127.0.0.1:{server.server_port}" + urlsplit(req["url"]).path
                    post = Request(url, data=entry["request"]["postData"]["text"].encode(), headers=req["headers"])
                    try:
                        reply = client.open(post, timeout=5)
                    except HTTPError as denied:
                        reply = denied
                    with reply:
                        entry["response"]["status"] = reply.status
                        entry["response"]["content"]["text"] = reply.read().decode()
                    entry.pop("_artexExchangeId")
            finally:
                server.shutdown()
                thread.join(timeout=5)
        station.verify(self.directory)
        archive = self.directory / "control.har"
        archive.write_text(json.dumps({"log":{"version":"1.2", "entries":entries}}), encoding="utf-8")
        with patch("socket.socket", side_effect=AssertionError("offline reader opened network socket")):
            result = har.correlate(self.directory, archive)
        self.assertTrue(result["all_four_correlated"])
        self.assertFalse(result["operator_origin_authenticated_by_har"])
        self.assertEqual([s["verified_ledger_entries"] for s in result["steps"]], [1,0,0,1])
        path = self.directory / "evidence.json"
        evidence = json.loads(path.read_bytes())
        evidence["steps"][1]["response"]["receipt_id"] = "9" * 128
        path.write_text(json.dumps(evidence), encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"signature"):
            har.correlate(self.directory,archive)
