"""Fixed supplier scenarios are measured against fresh signed evidence and actual rows."""
from concurrent.futures import ThreadPoolExecutor
import base64
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier
import time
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
            "second-approval": ("supplier_policy_mismatch", ["finance_signature"]),
            "duplicate-invoice": ("invoice_already_paid", ["invoice_number"]),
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
                self.assertEqual([k for k,v in gate["checks"].items() if not v],
                                 ["finance_signature"] if variant == "second-approval" else [])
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
                    supplier_denial = reason in {"supplier_policy_mismatch", "invoice_already_paid"}
                    self.assertEqual(gate["passed"], not supplier_denial)
                    self.assertEqual(gate["fields"], fields if supplier_denial else [])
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
            self.assertEqual(bounded.post(self.route, json={"variant": "duplicate-invoice", "challenge": self.nonce}).status_code, 429)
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
            db.execute("ALTER TABLE slots RENAME TO new_slots")
            db.execute("""CREATE TABLE slots(org TEXT PRIMARY KEY, op TEXT UNIQUE, token_hash BLOB NOT NULL,
                          attempts INTEGER NOT NULL DEFAULT 0)""")
            db.execute("INSERT INTO slots SELECT org,op,token_hash,attempts FROM new_slots")
            db.execute("DROP TABLE new_slots")
        with TestClient(create_app(self.directory)) as reopened:
            route = "/api/cases/" + old["id"] + "/execute"
            result = reopened.post(route, headers={"Authorization": "Bearer " + old["token"]}, json={"terms": old["terms"]})
        self.assertEqual(result.json()["decision"], "COMMITTED")

    def test_duplicate_invoice_has_two_scoped_fresh_receipts_and_one_real_debit(self):
        report = self.run_variant("duplicate-invoice")
        prior = report["prior"]
        self.assertNotEqual(prior["id"], report["id"])
        self.assertNotEqual(prior["token"], report["token"])
        self.assertEqual([(r["id"], r["decision"]) for r in report["results"]],
                         [(prior["id"], "COMMITTED"), (report["id"], "DENY")])
        orgs = self.rows("SELECT DISTINCT org FROM tx_cases WHERE id IN (?,?)", (prior["id"], report["id"]))
        self.assertEqual(len(orgs), 1)
        self.assertEqual(self.rows("SELECT grant_id FROM transactions"), [(prior["id"],)])
        self.assertEqual(self.rows("SELECT amount FROM accounts WHERE name=?", (orgs[0][0] + "/A",)), [(81500,)])
        gates = []
        for index, (case, other) in enumerate(((prior, report), (report, prior))):
            route = f"/api/cases/{case['id']}/evidence"
            self.assertEqual(self.client.get(route, headers={"Authorization":"Bearer " + other["token"]}).status_code, 401)
            nonce = ("ac" if index else "bd") * 24
            resp = self.client.get(route, params={"challenge":nonce}, headers={"Authorization":"Bearer " + case["token"]})
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            evidence = data["evidence"]
            observed = cyclometer(evidence, expected_case=case["id"], challenge=nonce,
                                  observer_public_key=(self.directory / "observer.pub").read_bytes())
            self.assertEqual(observed, data["assessment"])
            self.assertEqual(observed["verdict"], "BLOCKED" if index else "CONFIRMED")
            self.assertNotIn("token", resp.text)
            receipt, accounts = evidence["receipt"], data["accounts"]
            self.assertEqual(receipt["organization_entries"], 1)
            self.assertEqual(receipt["entries"], 0 if index else 1)
            self.assertEqual([receipt["balances"][accounts[k]] for k in ("A", "B", "C", "FEE")], [81500,18500,0,0])
            self.assertEqual([receipt["movements"][accounts[k]] for k in ("A", "B", "C", "FEE")],
                             [0,0,0,0] if index else [-18500,18500,0,0])
            gates.append(next(e["data"] for e in evidence["events"] if e["kind"] == "supplier_gate"))
        self.assertEqual(gates[0]["invoice_identity"], gates[1]["invoice_identity"])
        self.assertNotEqual(gates[0]["idempotency_key"], gates[1]["idempotency_key"])
        self.assertEqual([g["paid_case_id"] for g in gates], [None, prior["id"]])

    def engine(self):
        return supplier.SupplierEngine(self.directory / "ledger.sqlite", self.directory / "resource.key")

    def prepare(self, engine, org, *, invoice=supplier.INVOICE, variant="approved", bind=True):
        engine.init_supplier_org(org)
        terms = supplier.supplier_terms(int(time.time()) + 900)
        case = engine.propose(org, org + ".agent", terms)
        case = engine.approve(org, org + ".owner", case["id"], case["digest"])
        if bind:
            terms = engine.bind_supply(case, variant, invoice_number=invoice)
        engine.request(org, org + ".agent", case["id"], terms)
        return case

    @staticmethod
    def post(engine, case):
        return engine.execute(case["org"], case["writer"], case["id"], case["terms"], "key-" + case["id"])

    def test_simultaneous_distinct_cases_pay_invoice_once_and_other_invoices_remain_payable(self):
        engines = [self.engine(), self.engine()]
        cases = [self.prepare(e, "buyer") for e in engines]
        barrier = Barrier(2)
        def race(index):
            barrier.wait(timeout=5)
            return self.post(engines[index], cases[index])
        with ThreadPoolExecutor(max_workers=2) as pool:
            decisions = list(pool.map(race, range(2)))
        self.assertCountEqual([d["reason"] for d in decisions], ["posted", "invoice_already_paid"])
        self.assertEqual(self.rows("SELECT count(*) FROM transactions"), [(1,)])
        for org, number in (("buyer","FV-LAB-43"), ("another",supplier.INVOICE)):
            case = self.prepare(engines[0], org, invoice=number)
            self.assertEqual(self.post(engines[1], case)["decision"], "COMMITTED")
        self.assertEqual(self.rows("SELECT count(*) FROM transactions"), [(3,)])

    def test_finance_signature_is_independently_verifiable_and_bound_to_scope(self):
        report = self.run_variant("approved")
        events = {e["kind"]: e["data"] for e in report["evidence"]["events"]}
        financial = events["supplier_gate"]["finance"]
        pin = (self.directory / "finance-approver.key.pub").read_bytes()
        for other in ("resource.key.pub", "supplier.key.pub", "observer.pub"):
            self.assertNotEqual(pin, (self.directory / other).read_bytes())
        self.assertEqual(base64.b64decode(financial["public_key"], validate=True), pin)
        self.assertEqual(financial["authority_sha256"], supplier.fingerprint(pin))
        mandate = financial["mandate"]
        supplier.Ed25519PublicKey.from_public_bytes(pin).verify(
            base64.b64decode(financial["signature"], validate=True), supplier.canonical(mandate))
        self.assertEqual(mandate["case_id"], report["id"])
        self.assertEqual(mandate["terms_sha256"], supplier.digest(report["terms"]))
        self.assertEqual(mandate["mandate_digest"], events["approval"]["digest"])
        for commitment in ("release_sha256","invoice_sha256"):
            self.assertEqual(mandate[commitment], events["supplier_binding"][commitment])
        self.assertEqual(mandate["artifact_sha256"], events["supplier_gate"]["observed"]["artifact_digest"])
        engine = self.engine()
        original = supplier.finance_mandate
        for field in ("case_id", "terms_sha256", "release_sha256", "invoice_sha256", "artifact_sha256"):
            def foreign_scope(*args):
                return dict(original(*args), **{field: "0" * 64})
            with self.subTest(field=field), patch.object(supplier, "finance_mandate", side_effect=foreign_scope):
                case = self.prepare(engine, "scope")
            result = self.post(engine, case)
            self.assertEqual((result["decision"], result["fields"]), ("DENY", ["finance_scope"]))
            self.assertEqual(self.rows("SELECT id FROM transactions WHERE grant_id=?", (case["id"],)), [])
        # A failed authorization never consumes the economic invoice.
        self.assertEqual(self.post(engine, self.prepare(engine, "scope"))["decision"], "COMMITTED")

    def test_owner_signature_cannot_substitute_for_finance_and_unbound_case_cannot_post(self):
        engine = self.engine()
        original = supplier.signed
        def owner_substitution(key, doc):
            return original(engine.key if doc["format"] == "portal/finance-mandate/1" else key, doc)
        with patch.object(supplier, "signed", side_effect=owner_substitution):
            case = self.prepare(engine, "buyer")
        self.assertEqual(self.post(engine, case)["fields"], ["finance_signature"])
        plain = Engine(self.directory / "ledger.sqlite", self.directory / "resource.key")
        case = self.prepare(engine, "buyer", bind=False)
        for writer in (plain, engine):
            self.assertEqual(self.post(writer, case)["reason"], "supplier_binding_required")
        self.assertEqual(self.rows("SELECT count(*) FROM transactions"), [(0,)])

    def test_colliding_finance_and_owner_pins_stop_startup(self):
        for suffix in ("", ".pub"):
            (self.directory / ("finance-approver.key" + suffix)).write_bytes(
                (self.directory / ("resource.key" + suffix)).read_bytes())
        with self.assertRaisesRegex(ValueError, "independent key"):
            self.engine()

    def test_v1_binding_sealed_before_upgrade_remains_payable_but_format_cannot_downgrade_new_case(self):
        engine = self.engine()
        original = supplier._record
        def store_v1(db, case, kind, actor, binding):
            policy, invoice = binding["policy"], binding["invoice"]
            policy["format"] = "portal/procurement-approval/1"
            del policy["supplier_id"], policy["finance_authority"], invoice["supplier_id"]
            binding["policy_signature"] = supplier.signed(engine.key, policy)
            binding["invoice_signature"] = supplier.signed(engine.supplier, invoice)
            del binding["finance_mandate"], binding["finance_signature"]
            return original(db, case, kind, actor, binding)
        with patch.object(supplier, "_record", side_effect=store_v1):
            before = self.prepare(engine, "past")
        with engine._write() as db:
            db.execute("DROP TABLE portal_supplier_v1")  # pre-migration schema
        migrated = self.engine()
        self.assertEqual(self.post(migrated, before)["decision"], "COMMITTED")
        self.assertEqual(self.post(migrated, before)["decision"], "REPLAY")
        with patch.object(supplier, "_record", side_effect=store_v1):
            after = self.prepare(migrated, "later")
        reopened = self.engine()
        denied = self.post(reopened, after)
        self.assertEqual(denied["decision"], "DENY")
        self.assertIn("finance_signature", denied["fields"])
        # A new mandate for an already-paid v1 economic invoice is also blocked.
        duplicate = self.prepare(reopened, "past")
        self.assertEqual(self.post(reopened, duplicate)["reason"], "invoice_already_paid")
