"""Offline HAR contract exercised against an actual released, signed B observation."""
import base64
import copy
import gzip
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from .har_read import verify_har


class TestPassiveHar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(__file__).parent / "badanie" / "B-wydanie"
        cls.key = bytes.fromhex(json.loads((folder/"run.json").read_text(encoding="utf-8"))["observer_public_key_hex"])
        with gzip.open(folder/"cases.jsonl.gz", "rt", encoding="utf-8") as inp:
            case = next(case for case in map(json.loads, inp) if case["profile"] == "other_account_same_name")
        call = next(c for c in reversed(case["calls"]) if c["path"].endswith("/evidence") and c["status"]==200)
        cls.case_id, cls.doc = case["id"], call["response"]
        cls.origin = "https://capture.invalid:8011"
        cls.url = cls.origin + call["path"] + "?private=TEST-PRIVATE-INPUT"

    def entry(self):
        return {"request":{"url":self.url, "method":"GET", "headers":[{"name":"Authorization","value":"TEST-PRIVATE-INPUT"}]},
                "response":{"status":200,"cookies":[{"name":"private","value":"TEST-PRIVATE-INPUT"}],
                            "content":{"text":json.dumps(self.doc),"mimeType":"application/json"}}}

    def check(self, entries, key=None):
        with patch("socket.socket", side_effect=AssertionError("offline reader opened a socket")):
            return verify_har({"log":{"version":"1.2","entries":entries}},self.origin,
                              self.key if key is None else key)

    def test_verified_signed_change_selective_export_and_duplicate_encoding(self):
        raw=self.entry()
        encoded=copy.deepcopy(raw)
        body=encoded["response"]["content"]
        body.update(encoding="base64",text=base64.b64encode(body["text"].encode()).decode())
        result=self.check([raw,encoded])
        self.assertFalse(result["live_freshness_verified"])
        self.assertEqual(result["verified_snapshots"],1)
        self.assertEqual(result["duplicates"],1)
        self.assertEqual(result["observations"],[{"case_id":self.case_id,"verdict":"BLOCKED","fields":["target"]}])
        self.assertNotIn("TEST-PRIVATE-INPUT",json.dumps(result))
        self.assertEqual(self.check([encoded])["verified_snapshots"],1)

    def test_wrong_case_wrong_key_or_altered_receipt(self):
        self.assertEqual(self.check([self.entry()], bytes(32))["rejected"],1)
        wrong_case=self.entry()
        wrong_case["request"]["url"]=self.url.replace(self.case_id,"0"*32)
        wrong_receipt=self.entry()
        doc=copy.deepcopy(self.doc)
        doc["receipt"]["state"]="PRESENT"
        wrong_receipt["response"]["content"]["text"]=json.dumps(doc)
        self.assertEqual(self.check([wrong_case,wrong_receipt])["rejected"],2)

    def test_unknown_targets_and_incomplete_redaction(self):
        foreign=self.entry()
        foreign["request"]["url"]=self.url.replace('capture.invalid','other.invalid')
        write=self.entry(); write["request"]["method"]="POST"
        empty=self.entry(); del empty["response"]["content"]["text"]
        broken=self.entry(); broken["response"]["content"]["text"]="{}"
        unwanted_path=self.entry()
        unwanted_path["request"]["url"]=self.origin+"/v1/health"
        bad_status=self.entry(); bad_status["response"]["status"]=403
        r=self.check([foreign,write,empty,broken,unwanted_path,bad_status])
        self.assertEqual((r["ignored"],r["missing_body"],r["rejected"],r["verified_snapshots"]),(4,1,1,0))
