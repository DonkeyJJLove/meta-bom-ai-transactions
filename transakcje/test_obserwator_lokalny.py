"""Parity with the pinned HTTP service, using a disposable real M7 ledger."""
from copy import deepcopy
from pathlib import Path
from secrets import token_hex
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from . import auth, observer, witness
from .engine import Engine
from .obserwator_lokalny import LocalEvidenceReader


class LocalObserverParity(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.acl = root / "auth.sqlite"
        self.key = root / "alias.key"
        self.pin = observer.observer_signer(observer.private_key(self.key)).public_key().public_bytes_raw()
        ledger = root / "ledger.sqlite"
        self.engine = Engine(ledger, root / "mandate", clock=lambda: 100)
        self.engine.init_org("lab")
        self.terms = dict(source="A", target="B", amount=20, fee=0, max_debit=20,
                          currency="PLN", beneficiary="Lab", expires_at=200)
        case = self.engine.propose("lab", "lab.agent", self.terms)
        self.op = case["id"]
        self.engine.approve("lab", "lab.owner", self.op, case["digest"])
        self.token_id, self.token = auth.issue(self.acl, "lab", "observer", cases=[self.op])
        app = observer.create_app(ledger, self.acl, self.key, root / "mandate.pub")
        self.http = self.enterContext(TestClient(app))
        self.local = LocalEvidenceReader(app)

    def response(self, op, nonce, token):
        return self.http.get("/v1/cases/" + op + "/evidence", params={"challenge": nonce},
                             headers={"Authorization": "Bearer " + token})

    def pair(self, *, equal_clock=False):
        nonce = token_hex(24)
        response = self.response(self.op, nonce, self.token)
        self.assertEqual(response.status_code, 200, response.text)
        left, right = response.json(), self.local.read(self.op, nonce, self.token)
        for evidence in (left, right):
            witness.verify_snapshot(evidence, self.op, nonce, self.pin)
        if equal_clock:
            self.assertEqual(left, right)
        else:
            # The independently acquired read time is signed, so the signatures may differ.
            left_view, right_view = deepcopy(left), deepcopy(right)
            for view in (left_view, right_view):
                view["receipt"].pop("at_ns")
                view["proof"].pop("signature")
            self.assertEqual(left_view, right_view)
        return right

    def test_real_snapshots_see_posting_and_scoped_balances(self):
        before = self.pair()
        self.assertEqual(before["receipt"]["state"], "ABSENT")
        self.engine.request("lab", "lab.agent", self.op, self.terms)
        self.engine.execute("lab", "lab.writer", self.op, self.terms, "key-one")
        after = self.pair()
        self.assertEqual(after["receipt"]["state"], "PRESENT")
        self.assertEqual(after["receipt"]["balances"], {})
        self.assertEqual(after["receipt"]["entries"], 1)
        self.assertNotEqual(before["checkpoint"]["head"], after["checkpoint"]["head"])
        self.token_id, self.token = auth.issue(self.acl, "lab", "observer")
        self.assertTrue(self.pair()["receipt"]["balances"])

    def test_identical_signed_envelopes_when_read_time_matches(self):
        with patch.object(observer.time, "time_ns", return_value=1800000000000000000):
            self.pair(equal_clock=True)

    def deny(self, status, op, nonce, token):
        self.assertEqual(self.response(op, nonce, token).status_code, status)
        with self.assertRaises(HTTPException) as raised:
            self.local.read(op, nonce, token)
        self.assertEqual(raised.exception.status_code, status)

    def test_credentials_scope_and_revocation_rechecked(self):
        nonce = token_hex(24)
        self.pair()
        self.deny(404, "f" * 32, nonce, self.token)
        other = auth.issue(self.acl, "other", "observer")[1]
        self.deny(404, self.op, nonce, other)
        writer = auth.issue(self.acl, "lab", "writer")[1]
        self.deny(403, self.op, nonce, writer)
        self.deny(401, self.op, nonce, "invalid")
        self.assertTrue(auth.revoke(self.acl, self.token_id))
        self.deny(401, self.op, nonce, self.token)

    def test_challenge_and_external_pin_enforced(self):
        self.deny(422, self.op, "invalid", self.token)
        doc = self.pair()
        nonce = doc["proof"]["challenge"]
        for op, challenge, pin in ((self.op, nonce, bytes(32)), (self.op, "ff" * 24, self.pin),
                                   ("f" * 32, nonce, self.pin)):
            with self.assertRaises(ValueError):
                witness.verify_snapshot(doc, op, challenge, pin)
        doc["receipt"]["entries"] += 1
        with self.assertRaises(ValueError):
            witness.verify_snapshot(doc, self.op, nonce, self.pin)
