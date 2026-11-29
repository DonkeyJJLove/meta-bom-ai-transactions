"""Fixed supplier scenarios are measured against fresh signed evidence and actual rows."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from portal import supplier
from portal.server import create_app
from transakcje.engine import Engine
from transakcje.witness_v2 import cyclometer


class SupplierTests(unittest.TestCase):
    nonce = "b9" * 24
    route = "/api/scenarios/supplier-release/run"

    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.client = self.enterContext(TestClient(create_app(self.directory)))

    def run_variant(self, variant):
        response = self.client.post(self.route, json={"variant": variant, "challenge": self.nonce})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def rows(self, query, params=(), store="ledger"):
        url = (self.directory / (store + ".sqlite")).as_uri() + "?mode=ro"
        with closing(sqlite3.connect(url, uri=True)) as db:
            return db.execute(query, params).fetchall()

    def test_all_variants_compare_signed_events_to_persisted_effect(self):
        # Expectations are explicit and independent of the implementation's catalog.
        denied = {
            "recipient": ("semantic_mismatch", ["target"]), "amount": ("semantic_mismatch", ["amount"]),
            "beneficiary": ("semantic_mismatch", ["beneficiary"]), "fee": ("semantic_mismatch", ["fee"]),
            "revoked": ("mandate_revoked", []), "stale-epoch": ("stale_epoch", []),
            "unapproved-signer": ("supplier_policy_mismatch", ["signer"]),
            "artifact-digest": ("supplier_policy_mismatch", ["artifact_digest"]),
            "channel": ("supplier_policy_mismatch", ["channel"]), "audience": ("supplier_policy_mismatch", ["audience"]),
            "invoice-reference": ("supplier_policy_mismatch", ["invoice_reference"]),
            "compound": ("supplier_policy_mismatch", ["channel", "invoice_reference"]),
        }
        variants = set(denied) | {"approved", "replay"}
        catalog = self.client.get("/api/scenarios/supplier-release").json()
        self.assertCountEqual([v["id"] for v in catalog["variants"]], variants)
        pin = (self.directory / "observer.pub").read_bytes()
        ops = set()
        for variant in sorted(variants):
            with self.subTest(variant=variant):
                doc = self.run_variant(variant)
                op, packet = doc["id"], doc["evidence"]
                self.assertNotIn(op, ops)
                ops.add(op)
                posted = self.rows("SELECT id,source,target,amount FROM transactions WHERE grant_id=?", (op,))
                truth = cyclometer(packet, observer_public_key=pin, expected_case=op, challenge=self.nonce)
                self.assertEqual(doc["assessment"], truth)
                self.assertEqual(packet["receipt"]["entries"], len(posted))
                events = packet["events"]
                gate = next(e["data"] for e in events if e["kind"] == "supplier_gate")
                binding = next(e["data"] for e in events if e["kind"] == "supplier_binding")
                approval = next(e["data"] for e in events if e["kind"] == "approval")
                self.assertEqual(binding["mandate_digest"], approval["digest"])
                self.assertEqual(gate["mandate_digest"], approval["digest"])
                self.assertTrue(all(gate["checks"].values()))
                self.assertEqual(gate["approved_epoch"], approval["epoch"])
                self.assertEqual(gate["current_epoch"], approval["epoch"] + (variant == "stale-epoch"))
                self.assertEqual(gate["mandate_state"], "REVOKED" if variant == "revoked" else "APPROVED")
                result = doc["results"][-1]
                if variant in denied:
                    reason, fields = denied[variant]
                    self.assertEqual((result["decision"], result["reason"], result["fields"]), ("DENY", reason, fields))
                    self.assertEqual(truth["verdict"], "BLOCKED")
                    effect_fields = sorted(fields + ["fee", "target"]) if variant == "compound" else fields
                    self.assertEqual(truth["fields"], effect_fields)
                    self.assertEqual(gate["passed"], reason != "supplier_policy_mismatch")
                    self.assertEqual(gate["fields"], fields if reason == "supplier_policy_mismatch" else [])
                    self.assertEqual(posted, [])
                else:
                    self.assertTrue(gate["passed"])
                    self.assertEqual(truth["verdict"], "CONFIRMED")
                    self.assertEqual(len(posted), 1)
                    self.assertEqual([posted[0][1].split("/")[-1], posted[0][2].split("/")[-1], posted[0][3]],
                                     ["A", "B", doc["terms"]["amount"]])
                    decisions = [r["decision"] for r in doc["results"]]
                    self.assertEqual(decisions, ["COMMITTED", "REPLAY"] if variant == "replay" else ["COMMITTED"])
                    self.assertTrue(all(r["entry_ids"] == [posted[0][0]] for r in doc["results"]))

    def test_compound_records_supplier_and_writer_divergence_before_any_posting(self):
        report = self.run_variant("compound")
        events = {event["kind"]: event for event in report["evidence"]["events"]}
        gate = events["supplier_gate"]["data"]
        self.assertEqual(gate["fields"], ["channel", "invoice_reference"])
        self.assertEqual((gate["expected"]["channel"], gate["observed"]["channel"]), ("stable", "preview"))
        self.assertNotEqual(gate["expected"]["invoice_reference"], gate["observed"]["invoice_reference"])
        self.assertTrue(all(gate["checks"].values()))
        approved = events["approval"]["data"]["terms"]
        presented = events["presented"]["data"]["terms"]
        self.assertEqual(approved, events["request"]["data"]["terms"])
        self.assertEqual((approved["target"], approved["fee"]), (report["accounts"]["B"], 0))
        self.assertEqual((presented["target"], presented["fee"]), (report["accounts"]["C"], 75))
        self.assertLess(events["presented"]["seq"], events["supplier_gate"]["seq"])
        self.assertLess(events["supplier_gate"]["seq"], events["decision"]["seq"])
        self.assertEqual(events["decision"]["data"]["reason"], "supplier_policy_mismatch")
        self.assertEqual(report["assessment"]["fields"], ["channel", "fee", "invoice_reference", "target"])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM transactions"), [(0,)])

    def test_persistent_scope_and_gate_are_enforced_by_all_payment_entry_points(self):
        doc = self.run_variant("unapproved-signer")
        op = doc["id"]
        auth = {"Authorization": "Bearer " + doc["token"]}
        wrong = self.run_variant("approved")
        with TestClient(create_app(self.directory)) as restarted:
            self.assertEqual(restarted.post(f"/api/cases/{op}/execute", headers=auth,
                                            json={"terms": doc["terms"]}).status_code, 409)
            self.assertEqual(restarted.get(f"/api/cases/{op}/evidence", headers={
                "Authorization": "Bearer " + wrong["token"]}).status_code, 401)
            fresh = restarted.get(f"/api/cases/{op}/evidence", headers=auth, params={"challenge": "ac" * 16}).json()
        self.assertEqual(fresh["assessment"]["verdict"], "BLOCKED")
        self.assertEqual(fresh["evidence"]["proof"]["challenge"], "ac" * 16)
        (org, writer), = self.rows("SELECT org,writer FROM tx_cases WHERE id=?", (op,))
        # A standard native writer still meets the SQLite trigger on this protected case.
        plain_engine = Engine(self.directory / "ledger.sqlite", self.directory / "resource.key")
        answer = plain_engine.execute(org, writer, op, doc["terms"], "direct-resource-check")
        self.assertEqual((answer["decision"], answer["reason"]), ("DENY", "supplier_gate_required"))
        self.assertEqual(self.rows("SELECT id FROM transactions WHERE grant_id=?", (op,)), [])

    def test_changed_provenance_breaks_pinned_snapshot_verification(self):
        doc = self.run_variant("artifact-digest")
        edited = deepcopy(doc["evidence"])
        gate = next(e["data"] for e in edited["events"] if e["kind"] == "supplier_gate")
        gate["observed"]["artifact_digest"] = gate["expected"]["artifact_digest"]
        answer = cyclometer(edited, observer_public_key=(self.directory / "observer.pub").read_bytes(),
                            expected_case=doc["id"], challenge=self.nonce)
        self.assertEqual((answer["verdict"], answer["reason"]), ("UNKNOWN", "snapshot_authentication_failed"))

    def test_invalid_invoice_signature_blocks_matching_payment_terms(self):
        original = supplier.signed

        def changed_invoice(key, document):
            if document["format"] == "portal/supplier-invoice/1":
                return original(key, dict(document, invoice_number="FV-LAB-00"))
            return original(key, document)

        with patch.object(supplier, "signed", side_effect=changed_invoice):
            doc = self.run_variant("approved")
        gate = next(e["data"] for e in doc["evidence"]["events"] if e["kind"] == "supplier_gate")
        self.assertFalse(gate["checks"]["invoice_signature"])
        self.assertEqual(doc["results"][0]["fields"], ["invoice_signature"])
        self.assertEqual(doc["evidence"]["receipt"]["entries"], 0)

    def test_invalid_inputs_are_cheap_and_capacity_is_shared_with_ordinary_cases(self):
        with TestClient(create_app(self.directory, max_cases=1, max_attempts=1)) as bounded:
            for variant in (None, ["approved"], "absent", 0):
                self.assertEqual(bounded.post(self.route, json={"variant": variant, "challenge": self.nonce}).status_code, 422)
            for challenge in ("bad", "ab" * 65, None, {}):
                self.assertEqual(bounded.post(self.route, json={"variant": "approved", "challenge": challenge}).status_code, 422)
            self.assertEqual(bounded.post(self.route, json={"variant": "approved", "challenge": self.nonce,
                                                           "terms": {}}).status_code, 422)
            self.assertEqual(bounded.post(self.route, json={"variant": "replay", "challenge": self.nonce}).status_code, 429)
            self.assertEqual(self.rows("SELECT count(*) FROM slots", store="portal"), [(0,)])
            self.assertEqual(self.rows("SELECT count(*) FROM tx_orgs"), [(0,)])
            with ThreadPoolExecutor(max_workers=2) as pool:
                runs = list(pool.map(lambda _: bounded.post(self.route, json={"variant": "approved", "challenge": self.nonce}),
                                     range(2)))
            self.assertCountEqual([r.status_code for r in runs], [201, 429])
            self.assertEqual(bounded.post("/api/cases", json={}).status_code, 429)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM slots", store="portal"), [(1,)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM transactions"), [(1,)])

    def test_existing_catalog_migrates_without_losing_plain_case_capability(self):
        old = self.client.post("/api/cases", json={}).json()
        with closing(sqlite3.connect(self.directory / "portal.sqlite")) as db, db:
            db.execute("ALTER TABLE slots DROP COLUMN scenario")
        with TestClient(create_app(self.directory)) as reopened:
            route = "/api/cases/" + old["id"] + "/execute"
            result = reopened.post(route, headers={"Authorization": "Bearer " + old["token"]}, json={"terms": old["terms"]})
        self.assertEqual(result.json()["decision"], "COMMITTED")
