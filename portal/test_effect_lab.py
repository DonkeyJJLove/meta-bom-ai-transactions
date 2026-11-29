"""Exercise both real resource tables and the independent proof classifier."""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
import hashlib
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from fastapi import HTTPException
from fastapi.testclient import TestClient

from portal import effect_lab
from portal.server import Laboratory, create_app
from transakcje.observer import observer_signer
from transakcje.witness import canonical


class EffectLabTests(unittest.TestCase):
    challenge = "c2" * 24
    expected = {
        "registry-approved": [], "registry-content": ["sha256"], "registry-publisher": ["issuer"],
        "registry-channel": ["audience"], "outbox-approved": [], "outbox-audience": ["audience"],
        "outbox-scope": ["classification", "sha256"], "outbox-channel": ["channel"],
    }

    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.lab = Laboratory(self.directory, 30, 16)
        self.resources = effect_lab.EffectLab(self.lab)
        self.client = self.enterContext(TestClient(create_app(self.directory, max_cases=30)))
        self.observer = observer_signer(self.lab.observer_secret)
        self.owner_key = (self.directory / "resource.key.pub").read_bytes()

    def verify(self, packet, op, nonce=None):
        return effect_lab.assess(packet, op, nonce or self.challenge, self.lab.observer_pin, self.owner_key)

    def observed(self, evidence):
        return {"evidence": evidence, "signature": effect_lab.signature(self.observer, evidence)}

    def test_fixtures_source_signatures_independent_pins_and_persisted_bytes(self):
        catalog = self.client.get("/api/resources").json()
        self.assertEqual(set(catalog["fixtures"]), set(self.expected))
        pins = catalog["public_keys"]
        self.assertEqual(pins, {
            "algorithm": "Ed25519", "owner": base64.b64encode(self.owner_key).decode(),
            "observer": base64.b64encode((self.directory / "observer.pub").read_bytes()).decode(),
        })
        with closing(sqlite3.connect(self.resources.path)) as db:
            for variant, fields in self.expected.items():
                with self.subTest(variant=variant):
                    response = self.client.post("/api/resources/run", json={
                        "variant": variant, "challenge": self.challenge,
                    })
                    self.assertEqual(response.status_code, 201, response.text)
                    result = response.json()
                    packet = result["packet"]
                    evidence = packet["evidence"]
                    op = evidence["case"]
                    self.assertEqual(evidence["fields"], fields)
                    self.assertEqual(evidence["decision"], "DENY" if fields else "COMMITTED")
                    self.assertEqual(result["verdict"], "BLOCKED" if fields else "CONFIRMED")
                    self.assertEqual(self.verify(packet, op), result["verdict"])

                    for key, value, sig in (
                        (pins["owner"], evidence["grant"], evidence["grant_signature"]),
                        (evidence["issuer_pub"], evidence["request"], evidence["request_signature"]),
                        (pins["observer"], evidence, packet["signature"]),
                    ):
                        Ed25519PublicKey.from_public_bytes(base64.b64decode(key)).verify(
                            base64.b64decode(sig), canonical(value)
                        )

                    entries = []
                    for table in ("outbox", "registry"):
                        for dest, classification, content in db.execute(
                            f"SELECT destination,classification,content FROM {table} WHERE case_id=?", (op,)
                        ):
                            entries.append({
                                "resource": table, "audience": dest, "classification": classification,
                                "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content),
                            })
                            self.assertEqual(evidence["grant"]["bytes"], len(content))
                            self.assertEqual(evidence["request"]["bytes"], len(content))
                            expected_data = effect_lab.RELEASE if table == "registry" else effect_lab.PUBLIC_NOTE
                            self.assertEqual(content, expected_data)
                    self.assertEqual(evidence["entries"], entries)
                    self.assertEqual(len(entries), 0 if fields else 1)

    def test_invalid_packets_never_confirm_or_raise(self):
        packet = self.resources.run("registry-approved", self.challenge)["packet"]
        op = packet["evidence"]["case"]
        for candidate in (None, [], {}, {"evidence": None, "signature": 0}, {"signature": ""}, self.observed([])):
            self.assertEqual(self.verify(candidate, op), "UNKNOWN")
        tests = {
            "format": None, "variant": [], "decision": {}, "fields": "issuer", "issuer_pub": "*" * 44,
            "grant": None, "request": [], "entries": ["bad"], "grant_signature": "", "request_signature": {},
        }
        for field, value in tests.items():
            with self.subTest(field=field):
                evidence = deepcopy(packet["evidence"])
                evidence[field] = value
                self.assertEqual(self.verify(self.observed(evidence), op), "UNKNOWN")
        for key, value in (("bytes", True), ("sha256", "short"), ("resource", []), ("classification", None)):
            with self.subTest(entry=key):
                evidence = deepcopy(packet["evidence"])
                evidence["entries"][0][key] = value
                self.assertEqual(self.verify(self.observed(evidence), op), "UNKNOWN")
        # Valid observer signature cannot repair an invalid source proof.
        for source, signature_field, signing_key in (
            ("grant", "grant_signature", self.lab.engine.key),
            ("request", "request_signature", self.lab.engine.supplier),
        ):
            with self.subTest(source=source):
                evidence = deepcopy(packet["evidence"])
                evidence[source]["case"] = "a" * 32
                evidence[signature_field] = effect_lab.signature(signing_key, evidence[source])
                self.assertEqual(self.verify(self.observed(evidence), op), "UNKNOWN")
                evidence[source]["case"] = op
                name = "allow" if source == "grant" else "terms"
                del evidence[source][name]["issuer"]
                evidence[signature_field] = effect_lab.signature(signing_key, evidence[source])
                self.assertEqual(self.verify(self.observed(evidence), op), "UNKNOWN")
        for source, signer in (("grant", self.lab.engine.key), ("request", self.lab.engine.supplier)):
            evidence = deepcopy(packet["evidence"])
            evidence[source]["bytes"] += 1
            evidence[source + "_signature"] = effect_lab.signature(signer, evidence[source])
            self.assertEqual(self.verify(self.observed(evidence), op), "UNKNOWN")
        evidence = deepcopy(packet["evidence"])
        evidence["entries"][0]["bytes"] += 1
        self.assertEqual(self.verify({"evidence": evidence, "signature": packet["signature"]}, op), "UNKNOWN")
        self.assertEqual(self.verify(self.observed(evidence), op), "VIOLATION")
        self.assertEqual(self.verify(packet, "1" * 32), "UNKNOWN")
        self.assertEqual(self.verify(packet, op, "1" * 32), "UNKNOWN")
        different_key = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
        for pins in [(None, self.owner_key), (b"", self.owner_key), (different_key, self.owner_key),
                     (self.lab.observer_pin, different_key), (self.owner_key, self.owner_key)]:
            self.assertEqual(effect_lab.assess(packet, op, self.challenge, *pins), "UNKNOWN")

    def test_readback_reads_both_tables_under_a_fresh_challenge(self):
        approved = self.resources.run("outbox-approved", self.challenge)["packet"]["evidence"]["case"]
        denied = self.resources.run("outbox-audience", self.challenge)["packet"]["evidence"]["case"]
        fresh = "f1" * 16
        with closing(sqlite3.connect(self.resources.path)) as db:
            db.execute("UPDATE outbox SET content=? WHERE case_id=?", (b"x" * len(effect_lab.PUBLIC_NOTE), approved))
            db.commit()
            report = self.resources.read(approved, fresh)
            self.assertEqual(report["packet"]["evidence"]["challenge"], fresh)
            self.assertEqual(report["verdict"], "VIOLATION")
            db.execute("DELETE FROM outbox WHERE case_id=?", (approved,))
            db.commit()
            self.assertEqual(self.resources.read(approved, fresh)["verdict"], "UNKNOWN")
            db.execute("INSERT INTO registry VALUES (?,?,?,?)", (denied, "outside", "disclosed", b"unexpected"))
            db.commit()
            self.assertEqual(self.resources.read(denied, fresh)["verdict"], "VIOLATION")
            for value in ("{", "NaN", b"unexpected storage type"):
                db.execute("UPDATE runs SET approval=? WHERE id=?", (value, denied))
                db.commit()
                self.assertEqual(self.resources.read(denied, fresh)["verdict"], "UNKNOWN")

    def test_legacy_source_documents_remain_verifiable(self):
        for variant, expected in (("outbox-approved", "CONFIRMED"), ("registry-content", "BLOCKED")):
            evidence = self.resources.run(variant, self.challenge)["packet"]["evidence"]
            for name, key in (("grant", self.lab.engine.key), ("request", self.lab.engine.supplier)):
                del evidence[name]["bytes"]
                evidence[name + "_signature"] = effect_lab.signature(key, evidence[name])
            self.assertEqual(self.verify(self.observed(evidence), evidence["case"]), expected)

    def test_quota_atomic_across_resources_and_persistent_after_restart(self):
        self.lab.max_cases = 1
        start = Barrier(2)

        def run(variant):
            start.wait(timeout=5)
            try:
                return self.resources.run(variant, self.challenge)["verdict"]
            except HTTPException as exc:
                return exc.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(run, ["outbox-approved", "registry-approved"]))
        self.assertCountEqual(outcomes, [429, "CONFIRMED"])
        restarted = self.enterContext(TestClient(create_app(self.directory, max_cases=1)))
        self.assertEqual(restarted.post("/api/resources/run", json={
            "challenge": self.challenge, "variant": "outbox-approved",
        }).status_code, 429)

    def test_invalid_inputs_fail_before_writes(self):
        for variant, nonce in (("unknown", self.challenge), ([], self.challenge),
                               ("outbox-approved", 12), ("outbox-approved", "-")):
            result = self.client.post("/api/resources/run", json={"variant": variant, "challenge": nonce})
            self.assertEqual(result.status_code, 422)
        with closing(sqlite3.connect(self.resources.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM runs").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
