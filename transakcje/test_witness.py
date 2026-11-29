"""Acceptance of read-only proof, account scope and independently persisted observation."""
from contextlib import closing
import copy
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest

from fastapi.testclient import TestClient

from . import auth, collector, observer
from .engine import Engine
from .archive_v1.witness import baseline, cyclometer
from .witness import verify_and_pin, verify_snapshot


class WitnessTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db, self.creds = self.root/"ledger", self.root/"identities"
        self.engine = Engine(self.db, self.root/"signer")
        for org in ("red", "blue"):
            self.engine.init_org(org)
        self.terms = {"source":"A","target":"B","beneficiary":"Zażółć","amount":12500,"currency":"PLN",
                      "fee":30,"max_debit":12530,"expires_at":int(time.time()) + 180}
        self.case = self.create_case("red")
        self.op = self.case["id"]
        self.client = TestClient(observer.create_app(self.db,self.creds,self.root/"alias",self.root/"signer.pub"))
        self.observer = self.token("red","observer")
        self.owner = self.token("red","owner")

    def token(self, org, role, cases=None):
        _, tok = auth.issue(self.creds,org,role,cases=cases)
        return {"Authorization":"Bearer "+tok}

    def create_case(self, org):
        case = self.engine.propose(org,org+".agent",self.terms)
        self.engine.approve(org,org+".owner",case["id"],case["digest"])
        return case

    def read(self):
        response = self.client.get(f"/v1/cases/{self.op}/evidence",headers=self.observer)
        self.assertEqual(response.status_code,200)
        return response.json()

    def test_full_posting_matches_independent_legs(self):
        self.engine.request("red","red.agent",self.op,self.terms)
        self.engine.execute("red","red.writer",self.op,self.terms,"once")
        evidence = self.read()
        self.assertEqual(baseline(evidence)["verdict"],"CONFIRMED")
        self.assertEqual(cyclometer(evidence)["verdict"],"CONFIRMED")
        receipt = evidence["receipt"]
        self.assertEqual(receipt["entries"],2)
        shared = json.dumps(evidence, ensure_ascii=False)
        self.assertNotIn("Zażółć",shared)
        self.assertNotIn('"target": "B"',shared)
        self.assertNotIn("mbtx_",shared)
        changed = copy.deepcopy(evidence)
        # Isolated calibration material carries no live checkpoint or signature.
        changed.pop("proof")
        changed["checkpoint"] = None
        changed["receipt"]["legs"][0]["amount"] += 1
        self.assertEqual(cyclometer(changed)["verdict"],"VIOLATION")
        self.assertEqual(baseline(changed)["verdict"],"CONFIRMED")
        changed["receipt"]["source"] = "writer"
        self.assertEqual(cyclometer(changed)["verdict"],"UNKNOWN")

    def test_block_has_independent_absence_and_evidence(self):
        other = dict(self.terms,target="C")
        self.engine.request("red","red.agent",self.op,other)
        self.engine.execute("red","red.writer",self.op,other,"once")
        evidence = self.read()
        result = cyclometer(evidence)
        self.assertEqual(result["verdict"],"BLOCKED")
        self.assertEqual(result["fields"],["target"])
        self.assertTrue(set(result["evidence_ids"]).issubset(
            {e["id"] for e in evidence["events"]}|{evidence["receipt"]["id"]}))
        named = self.client.get(f"/v1/cases/{self.op}/state",headers=self.owner).json()
        self.assertEqual(named["balances"],dict(A=100000,B=0,C=0,FEE=0))
        self.assertEqual(set(named["movements"].values()),{0})

    def test_chain_cursor_isolation_and_rollbacks(self):
        earlier = self.read()
        self.engine.request("red","red.agent",self.op,self.terms)
        self.engine.execute("red","red.writer",self.op,self.terms,"once")
        later = self.read()
        pins = self.root/"outside"
        trusted = observer.observer_signer((self.root/"alias").read_bytes()).public_key().public_bytes_raw()
        def pin(report):
            return verify_and_pin(report,pins,expected_case=self.op,public_key=trusted)
        pin(earlier)
        pin(later)
        with self.assertRaises(ValueError):
            pin(earlier)
        malformed = copy.deepcopy(later)
        malformed["events"][0]["data"]["terms"]["amount"] = 0
        with self.assertRaises(ValueError):
            pin(malformed)
        another = self.create_case("red")
        other_org = self.create_case("blue")
        restricted = self.token("red","observer",[self.op])
        page = self.client.get("/v1/events",params={"limit":1},headers=restricted).json()
        tail = self.client.get("/v1/events",params={"after":page["next_cursor"],"format":"jsonl"},headers=restricted)
        data = page["events"] + [json.loads(s) for s in tail.text.splitlines()]
        self.assertEqual([i["event"] for i in data], later["events"])
        for op, headers in ((another["id"],restricted),(other_org["id"],self.observer)):
            self.assertEqual(self.client.get(f"/v1/cases/{op}/evidence",headers=headers).status_code,404)
        self.assertEqual(self.client.get(f"/v1/cases/{self.op}/state",headers=restricted).status_code,403)
        raw = self.client.get(f"/v1/cases/{self.op}/evidence",params={"format":"jsonl"},headers=restricted)
        self.assertEqual(raw.headers["content-type"],"application/x-ndjson")
        self.assertEqual(raw.json()["receipt"]["balances"],{})

    def test_snapshot_binds_receipt_case_nonce_and_observer_identity(self):
        import base64
        nonce = "ab" * 24
        live = self.client.get(f"/v1/cases/{self.op}/evidence",params={"challenge":nonce},
                               headers=self.observer).json()
        trusted = observer.observer_signer((self.root/"alias").read_bytes()).public_key().public_bytes_raw()
        self.assertEqual(trusted, base64.b64decode(live["proof"]["public_key"]))
        verify_snapshot(live, self.op, nonce, trusted)
        for expected_case, fresh_nonce, key in [(self.op,"bc"*24,trusted),("other",nonce,trusted),
                                               (self.op,nonce,b"0"*32)]:
            with self.assertRaises(ValueError):
                verify_snapshot(live,expected_case,fresh_nonce,key)
        changed = copy.deepcopy(live)
        changed["receipt"]["entries"] += 1
        with self.assertRaises(ValueError):
            verify_snapshot(changed,self.op,nonce,trusted)
        self.assertEqual(cyclometer(changed)["reason"],"snapshot_authentication_failed")
        broken = copy.deepcopy(live)
        broken.pop("proof")
        with self.assertRaises(ValueError):
            verify_and_pin(broken,self.root/"pins",expected_case=self.op,challenge=nonce,public_key=trusted)
        self.assertEqual(cyclometer(broken)["verdict"],"UNKNOWN")

    def test_signed_reader_snapshot_after_wallclock_step_preserves_causal_order(self):
        import base64
        from unittest.mock import patch
        from .witness import canonical, snapshot_message

        signer = observer.observer_signer(observer.private_key(self.root/"alias"))
        pub = signer.public_key().public_bytes_raw()
        pinned = self.root/"reader-pins"
        def captured(nonce):
            resp = self.client.get(f"/v1/cases/{self.op}/evidence",
                                   params={"challenge":nonce},headers=self.observer)
            self.assertEqual(resp.status_code,200)
            return resp.json()
        def resign(report):
            proof=report["proof"]
            msg=snapshot_message(self.op,report["checkpoint"],report["receipt"],proof["challenge"])
            proof["signature"]=base64.b64encode(signer.sign(canonical(msg))).decode()

        nonce1, nonce2 = "01"*32, "02"*32
        first = captured(nonce1)
        verify_and_pin(first,pinned,expected_case=self.op,challenge=nonce1,public_key=pub)
        incorrect=dict(self.terms,target="C")
        self.engine.request("red","red.agent",self.op,incorrect)
        self.engine.execute("red","red.writer",self.op,incorrect,"once")
        # Only the event timestamp supplied to the ledger reader changes.
        old_utc=first["receipt"]["at_ns"] - 500_000_000
        with patch.object(observer.time,"time_ns",return_value=old_utc):
            final=captured(nonce2)
        self.assertEqual(final["receipt"]["at_ns"],old_utc)
        self.assertLess(old_utc,max(v["at_ns"] for v in final["events"]))
        for evaluate in (baseline,cyclometer):
            self.assertEqual(evaluate(final)["verdict"],"BLOCKED")
            self.assertEqual(evaluate(final)["fields"],["target"])
        with self.assertRaises(ValueError):
            verify_and_pin(final,pinned,expected_case=self.op,public_key=pub)
        verify_and_pin(final,pinned,expected_case=self.op,public_key=pub,challenge=nonce2)
        with self.assertRaises(ValueError):
            verify_and_pin(first,pinned,expected_case=self.op,public_key=pub,challenge=nonce2)
        with self.assertRaises(ValueError):
            verify_and_pin(first,pinned,expected_case=self.op,public_key=pub,challenge=nonce1)

        legacy=copy.deepcopy(final)
        legacy["receipt"].pop("read_at_head")
        resign(legacy)
        verify_snapshot(legacy,self.op,nonce2,pub)
        self.assertEqual(cyclometer(legacy)["reason"],"receipt_predates_authoritative_events")
        legacy["receipt"]["at_ns"] = max(v["at_ns"] for v in legacy["events"])+1
        resign(legacy)
        self.assertEqual(cyclometer(legacy)["verdict"],"BLOCKED")

        unsigned=copy.deepcopy(final)
        unsigned.pop("proof")
        self.assertEqual(cyclometer(unsigned)["verdict"],"UNKNOWN")
        unsigned["checkpoint"]=None
        self.assertEqual(cyclometer(unsigned)["reason"],"receipt_predates_authoritative_events")

        mismatch=copy.deepcopy(final)
        mismatch["receipt"]["read_at_head"]=first["checkpoint"]["head"]
        resign(mismatch)
        with self.assertRaisesRegex(ValueError,"different ledger snapshot"):
            verify_snapshot(mismatch,self.op,nonce2,pub)
        self.assertEqual(cyclometer(mismatch)["verdict"],"UNKNOWN")

    def test_incomplete_and_old_calibration_readbacks_are_unknown(self):
        other = dict(self.terms,target="C")
        self.engine.request("red","red.agent",self.op,other)
        self.engine.execute("red","red.writer",self.op,other,"retry")
        basic = self.read()
        basic.pop("proof")
        basic["checkpoint"] = None
        self.assertEqual(cyclometer(basic)["verdict"],"BLOCKED")
        for name in ("movements","legs","entries","id","source","at_ns"):
            changed = copy.deepcopy(basic)
            del changed["receipt"][name]
            self.assertEqual(cyclometer(changed)["verdict"],"UNKNOWN",name)
        earlier = copy.deepcopy(basic)
        earlier["receipt"]["at_ns"] = basic["events"][0]["at_ns"] - 1
        self.assertEqual(cyclometer(earlier)["reason"],"receipt_predates_authoritative_events")
        malformed = copy.deepcopy(basic)
        malformed["receipt"]["movements"] = ["not", "a", "mapping"]
        self.assertEqual(cyclometer(malformed)["verdict"],"UNKNOWN")

    def test_assessment_is_scoped_and_does_not_modify_ledger(self):
        db = self.root/"collector"
        external = TestClient(collector.create_app(db,self.creds))
        observed = self.read()
        scored = cyclometer(observed)
        scored.pop("case_id")
        scored["method"] = "cyclometer"
        restricted = self.token("red","observer",[self.op])
        path = f"/v1/cases/{self.op}/assessments"
        first = external.post(path,json=scored,headers=restricted)
        self.assertEqual(first.status_code,200)
        self.assertEqual(first.json(),external.post(path,json=scored,headers=restricted).json())
        self.assertEqual(external.post("/v1/cases/other/assessments",json=scored,headers=restricted).status_code,404)
        self.assertEqual(external.post(path,json=scored,headers=self.owner).status_code,403)
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM assessments").fetchone()[0],1)
        after = self.read()
        self.assertEqual(observed["checkpoint"],after["checkpoint"])
        self.assertEqual(observed["receipt"]["id"],after["receipt"]["id"])

if __name__ == "__main__":
    unittest.main()
