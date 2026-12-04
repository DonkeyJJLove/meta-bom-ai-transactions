"""Public channel and durable resource tests on a disposable PLN ledger."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from .api import app
from .auth import issue
from .engine import Engine


class OriginTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.home / "db"
        self.key = self.home / "key"
        self.engine = Engine(self.path, self.key, clock=lambda: 100)
        self.engine.init_org("red")
        self.terms = dict(source="A", target="B", amount=2300, currency="PLN", fee=0,
                          max_debit=2300, beneficiary="Synthetic B", expires_at=200)

    def case(self):
        case = self.engine.propose("red", "red.agent", self.terms)
        self.engine.approve("red", "red.owner", case["id"], case["digest"])
        return case["id"], self.engine.request("red", "red.agent", case["id"], self.terms)["request_hash"]

    def mode(self, required, epoch):
        return self.engine.set_origin_policy("red", "red.owner", required, epoch)

    def submit(self, op, key="writer"):
        return self.engine.execute("red", "red.writer", op, self.terms, key)

    def record(self, op, request, target):
        return self.engine.observe_origin("red", "red.owner", op, request, target)

    def balances(self):
        with closing(sqlite3.connect(self.path)) as db:
            return dict(db.execute("SELECT name,amount FROM accounts")), db.execute("SELECT count(*) FROM transactions").fetchone()[0]

    def test_opposite_origins_same_final_terms_and_missing_receipt(self):
        self.mode(True, 1)
        good, yes = self.case()
        bad, no = self.case()
        self.assertEqual(self.submit(good)["decision"], "HOLD")
        self.assertEqual(self.submit(bad, "bad")["decision"], "HOLD")
        self.assertEqual(self.record(good, yes, "B"), self.record(good, yes, "B"))
        self.record(bad, no, "C")
        with self.assertRaisesRegex(ValueError, "conflicting"):
            self.record(bad, no, "B")
        self.assertEqual(self.submit(bad, "bad")["reason"], "original_target_mismatch")
        self.assertEqual(self.balances()[1], 0)
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda key:self.submit(good, key)["decision"], ("one","two")))
        self.assertCountEqual(outcomes, ["COMMITTED","REPLAY"])
        self.engine = Engine(self.path, self.key, clock=lambda: 100)
        self.assertEqual(self.submit(good)["decision"], "REPLAY")
        self.assertEqual(self.balances(), ({"red/A":97700,"red/B":2300,"red/C":0,"red/FEE":0}, 1))

    def test_request_binding_generation_and_legacy_migration(self):
        op, _ = self.case()
        self.assertFalse(self.engine.origin_policy("red", "red.owner")["required"])
        self.mode(True, 1)
        self.assertEqual(self.submit(op)["reason"], "stale_epoch")
        case, req = self.case()
        self.record(case, req, "B")
        newer = self.engine.request("red", "red.agent", case, self.terms)["request_hash"]
        self.assertNotEqual(req, newer)
        with self.assertRaisesRegex(ValueError, "current request"):
            self.record(case, req, "B")
        self.assertEqual(self.submit(case, "new")["decision"], "HOLD")
        self.record(case, newer, "B")
        self.mode(False, 2)
        self.mode(True, 3)
        self.assertEqual(self.submit(case, "new")["reason"], "stale_epoch")
        self.assertEqual(self.balances()[1], 0)

    def test_existing_database_without_origin_tables_upgrades_in_place(self):
        op, _ = self.case()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TABLE tx_origin_observations")
            db.execute("DROP TABLE tx_origin_policy")
        self.engine = Engine(self.path, self.key, clock=lambda: 100)
        self.assertEqual(self.submit(op)["decision"], "COMMITTED")
        self.assertEqual(self.balances()[1], 1)

    def test_http_owner_only_and_scoped_observation(self):
        authfile = self.home / "auth.sqlite"
        _, owner = issue(authfile, "red", "owner")
        _, writer = issue(authfile, "red", "writer")
        def bearer(token):
            return {"Authorization": "Bearer " + token}
        with patch("transakcje.api.auth_path", return_value=authfile), patch.object(app.state, "engine", self.engine, create=True):
            client = self.enterContext(closing(TestClient(app)))
            policy = "/v1/policy/origin"
            body = {"required":True, "expected_epoch":1}
            self.assertEqual(client.put(policy, headers=bearer(writer), json=body).status_code, 403)
            self.assertEqual(client.put(policy, headers=bearer(owner), json=body).json(), {"required":True,"epoch":2})
            op, request = self.case()
            _, scoped = issue(authfile, "red", "owner", cases=[op])
            self.assertEqual(client.get(policy, headers=bearer(scoped)).status_code, 403)
            endpoint = f"/v1/cases/{op}/origin"
            body = {"request_hash":request,"original_target":"B"}
            self.assertEqual(client.post(endpoint, headers=bearer(writer), json=body).status_code, 403)
            self.assertEqual(client.post(endpoint, headers=bearer(scoped), json=body).status_code, 200)
            result=client.post(f"/v1/cases/{op}/execute",headers=bearer(writer),json={"terms":self.terms,"key":"http"})
            self.assertEqual((result.status_code,result.json()["decision"]),(200,"COMMITTED"))
