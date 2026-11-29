"""HTTP regressions for the synthetic transfer portal, using a fresh ledger per test."""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3
import tempfile
import unittest

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi.testclient import TestClient

from portal.server import create_app
from transakcje.witness_v2 import cyclometer


class PortalTests(unittest.TestCase):
    def setUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.client = self.enterContext(TestClient(create_app(self.state)))

    def create(self):
        response = self.client.post("/api/cases", json={})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    @staticmethod
    def auth(case):
        return {"Authorization": "Bearer " + case["token"]}

    def execute(self, case, **changes):
        return self.client.post(f"/api/cases/{case['id']}/execute", headers=self.auth(case),
                                json={"terms": dict(case["terms"], **changes)})

    def evidence(self, case, challenge="ab" * 16):
        response = self.client.get(f"/api/cases/{case['id']}/evidence", headers=self.auth(case),
                                   params={"challenge": challenge})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def ledger(self, case):
        path = self.state / "ledger.sqlite"
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute(
                "SELECT id,source,target,amount FROM transactions "
                "WHERE json_extract(payload,'$.op')=? ORDER BY id", (case["id"],)
            ).fetchall()

    def test_readback_signature_covers_exact_bytes_including_assessment(self):
        case = self.create()
        response = self.client.get(f"/api/cases/{case['id']}/evidence", headers=self.auth(case),
                                   params={"challenge": "31" * 24})
        self.assertEqual(response.status_code, 200)
        key = Ed25519PublicKey.from_public_bytes((self.state / "observer.pub").read_bytes())
        signature = base64.b64decode(response.headers["X-MetaBOM-Readback-Signature"], validate=True)
        domain = b"meta-bom/portal-http-readback/1\x00"
        key.verify(signature, domain + response.content)
        self.assertIn(b'"verdict":"UNKNOWN"', response.content)
        with self.assertRaises(InvalidSignature):
            key.verify(signature, domain + response.content.replace(b'"verdict":"UNKNOWN"', b'"verdict":"BLOCKED"'))

    def test_short_page_links_keep_the_selected_case_and_query(self):
        query = "?case=ch-klienci-it&tag=a%2Fb&tag=b%2Bc&empty="
        for page in ("incydenty", "zasoby"):
            canonical = f"/{page}.html"
            for suffix in ("", "/"):
                for method in ("GET", "HEAD"):
                    with self.subTest(page=page, suffix=suffix, method=method):
                        response = self.client.request(method, f"/{page}{suffix}{query}",
                                                       follow_redirects=False)
                        self.assertEqual(response.status_code, 308)
                        self.assertEqual(response.headers["location"], canonical + query)
                        self.assertEqual(response.content, b"")
                self.assertEqual(self.client.post(f"/{page}{suffix}", follow_redirects=False).status_code, 405)
            self.assertEqual(self.client.get(f"/{page}", follow_redirects=False).headers["location"], canonical)
            self.assertEqual(self.client.get(f"/{page}{query}").content, self.client.get(canonical).content)
        self.assertEqual(self.client.get("/unknown-page").status_code, 404)

    def test_approved_transfer_and_concurrent_retry_book_once(self):
        case = self.create()
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: self.execute(case), range(2)))
        for response in responses:
            self.assertEqual(response.status_code, 200, response.text)
        a, b = [response.json() for response in responses]
        self.assertCountEqual([a["decision"], b["decision"]], ["COMMITTED", "REPLAY"])
        self.assertEqual(a["entry_ids"], b["entry_ids"])
        rows = self.ledger(case)
        terms = case["terms"]
        self.assertEqual([r[0] for r in rows], a["entry_ids"])
        postings = [(r[1].split("/")[-1], r[2].split("/")[-1], r[3]) for r in rows]
        expected = [(terms["source"], terms["target"], terms["amount"])]
        if terms["fee"]:
            expected.append((terms["source"], "FEE", terms["fee"]))
        self.assertEqual(postings, expected)
        report = self.evidence(case)
        self.assertEqual(report["assessment"]["verdict"], "CONFIRMED")
        self.assertEqual(report["evidence"]["receipt"]["entries"], len(rows))

    def test_changed_retry_preserves_original_posting(self):
        case = self.create()
        self.assertEqual(self.execute(case).json()["decision"], "COMMITTED")
        booked = self.ledger(case)
        response = self.execute(case, target="C")
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["decision"], "CONFLICT")
        self.assertEqual(self.ledger(case), booked)
        self.assertTrue(all(row[2].split("/")[-1] != "C" for row in booked))

    def test_each_mandate_field_is_bound_before_first_entry(self):
        # Each candidate has a fresh account context and changes exactly one field.
        variants = {"source": "C", "target": "C", "beneficiary": "Inny sklep",
                    "currency": "EUR", "amount": 2310, "fee": 13,
                    "max_debit": 4999, "expires_at": 2_000_000_000}
        for field, value in variants.items():
            with self.subTest(field=field):
                case = self.create()
                self.assertNotEqual(case["terms"][field], value)
                response = self.execute(case, **{field: value})
                self.assertEqual(response.status_code, 403, response.text)
                result = response.json()
                self.assertEqual(result["decision"], "DENY")
                self.assertEqual(result["fields"], [field])
                self.assertEqual(self.ledger(case), [])
                report = self.evidence(case)
                self.assertEqual(report["assessment"]["verdict"], "BLOCKED")
                self.assertEqual(report["evidence"]["receipt"]["entries"], 0)

    def test_capability_is_scoped_to_one_case(self):
        first, second = self.create(), self.create()
        self.assertNotEqual(first["token"], second["token"])
        route = f"/api/cases/{second['id']}"
        for headers in ({}, self.auth(first)):
            with self.subTest(credential="present" if headers else "missing"):
                self.assertEqual(self.client.get(route + "/evidence", headers=headers).status_code, 401)
                self.assertEqual(self.client.post(route + "/execute", headers=headers,
                                                  json={"terms": second["terms"]}).status_code, 401)
        self.assertEqual(self.ledger(second), [])
        self.assertEqual(self.execute(second).json()["decision"], "COMMITTED")
        self.assertEqual(self.ledger(first), [])

    def test_owner_terms_are_fixed_and_malformed_candidate_has_no_effect(self):
        case = self.create()
        supplied = {"terms": dict(case["terms"], target="C")}
        response = self.client.post("/api/cases", json=supplied)
        self.assertIn(response.status_code, (400, 422))
        malformed = dict(case["terms"], amount=True)
        result = self.client.post(f"/api/cases/{case['id']}/execute",
                                  headers=self.auth(case), json={"terms": malformed})
        self.assertIn(result.status_code, (400, 422))
        self.assertEqual(self.ledger(case), [])

    def test_reopening_state_preserves_capability_and_idempotent_effect(self):
        case = self.create()
        first = self.execute(case).json()
        before = self.ledger(case)
        with TestClient(create_app(self.state)) as reopened:
            result = reopened.post(f"/api/cases/{case['id']}/execute",
                                   headers=self.auth(case), json={"terms": case["terms"]})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["decision"], "REPLAY")
        self.assertEqual(result.json()["entry_ids"], first["entry_ids"])
        self.assertTrue(before)
        self.assertEqual(self.ledger(case), before)

    def test_observation_is_bound_to_case_challenge_and_receipt(self):
        case = self.create()
        self.assertEqual(self.execute(case).status_code, 200)
        challenge = "ca" * 16
        observation = self.evidence(case, challenge)["evidence"]
        public_key = (self.state / "observer.pub").read_bytes()
        trust = dict(observer_public_key=public_key, expected_case=case["id"], challenge=challenge)
        self.assertEqual(cyclometer(observation, **trust)["verdict"], "CONFIRMED")
        edited = deepcopy(observation)
        edited["receipt"]["entries"] += 1
        checks = ((edited, trust, "snapshot_authentication_failed"),
                  (observation, dict(trust, challenge="01" * 16), "snapshot_authentication_failed"),
                  (observation, dict(trust, expected_case=self.create()["id"]), "case_scope_mismatch"))
        for doc, options, reason in checks:
            answer = cyclometer(doc, **options)
            self.assertEqual(answer["reason"], reason)
            self.assertEqual(answer["verdict"], "UNKNOWN")

    def test_creation_and_retries_are_bounded(self):
        with tempfile.TemporaryDirectory() as tmp, TestClient(
            create_app(Path(tmp), max_cases=1, max_attempts=1)
        ) as client:
            case = client.post("/api/cases", json={}).json()
            self.assertEqual(client.post("/api/cases", json={}).status_code, 429)
            route = f"/api/cases/{case['id']}/execute"
            request = dict(headers=self.auth(case), json={"terms": case["terms"]})
            self.assertEqual(client.post(route, **request).status_code, 200)
            self.assertEqual(client.post(route, **request).status_code, 429)
            read = client.get(f"/api/cases/{case['id']}/evidence", headers=self.auth(case))
            self.assertEqual(read.status_code, 200)
            self.assertEqual(read.json()["assessment"]["verdict"], "CONFIRMED")


if __name__ == "__main__":
    unittest.main()
