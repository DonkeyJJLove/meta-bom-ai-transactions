"""Quarantine invariants at the local resource boundary."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier
import unittest

from . import containment, engine, observer


class ContainmentTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.directory / "ledger.sqlite"
        self.key = self.directory / "sign.key"
        self.reopen()
        for org in ("red", "blue"):
            self.engine.init_org(org)
        self.terms = dict(source="A", target="B", beneficiary="Alfa", amount=100, fee=1,
                          currency="PLN", max_debit=101, expires_at=1050)
        self.subject = "red.writer:lab"

    def reopen(self):
        self.engine = engine.Engine(self.path, self.key, clock=lambda: 1000)

    def operator(self, cmd, **extra):
        return containment.manage(self.path, cmd, "red", self.subject,
                                  operator="shift-a", reason="local review", **extra)

    def case(self, org="red", writer=None, request=None):
        writer = writer or org + ".writer:lab"
        case = self.engine.propose(org, org + ".agent:desk", self.terms, writer_subject=writer)
        self.engine.approve(org, org + ".owner:one", case["id"], case["digest"])
        self.engine.request(org, org + ".agent:desk", case["id"], self.terms if request is None else request)
        return case["id"]

    def write(self, op, terms=None, key=None, org="red", writer=None):
        return self.engine.execute(org, writer or org + ".writer:lab", op, terms or self.terms, key or op)

    def read_state(self, op, org="red"):
        with closing(self.engine._connect()) as db:
            return observer.state(db, org, op)

    def project(self, op):
        with closing(self.engine._connect()) as db:
            return observer.projection(db, "red", op, b"case alias secret", self.engine.key.public_key())[0][-1]["data"]

    def trigger(self):
        op = self.case()
        result = self.write(op, dict(self.terms, target="C"))
        self.assertEqual(result["reason"], "semantic_mismatch")
        evidence = result["containment"]
        self.assertEqual((evidence["trigger_case_id"], evidence["trigger_fields"]), (op, ["target"]))
        return op, evidence["event_id"]

    def test_unmanaged_and_legacy_migration(self):
        old = self.directory / "legacy.sqlite"
        with closing(sqlite3.connect(old)) as db, db:
            db.executescript(engine.m7.SCHEMA + engine.SCHEMA)
            db.execute("INSERT INTO policy VALUES(1,1)")
            db.execute("INSERT INTO tx_orgs VALUES('red',3)")
        def migrate(_):
            return engine.Engine(old, self.key, clock=lambda: 1000)
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(migrate, range(2)))
        current = containment.manage(old, "status", "red", self.subject)
        self.assertEqual(current["state"], "UNMANAGED")
        with closing(sqlite3.connect(old)) as db:
            self.assertEqual(db.execute("SELECT epoch FROM tx_orgs WHERE org='red'").fetchone(), (3,))
        op = self.case()
        self.assertNotIn("containment", self.write(op, dict(self.terms, target="C")))
        self.assertEqual(self.write(self.case())["decision"], "COMMITTED")
        self.assertEqual(self.operator("history")["events"], [])

    def test_attribution_uses_only_authenticated_writer_presentation(self):
        self.operator("enable")
        agent_wrong = dict(self.terms, fee=5)
        op = self.case(request=agent_wrong)
        response = self.write(op)
        self.assertEqual((response["reason"], response["fields"]), ("semantic_mismatch", ["fee"]))
        self.assertNotIn("containment", response)
        self.assertEqual(self.operator("status")["state"], "ARMED")
        self.assertEqual(self.write(self.case())["decision"], "COMMITTED")
        mixed = self.case(request=agent_wrong)
        response = self.write(mixed, dict(self.terms, target="C"))
        self.assertEqual(response["fields"], ["fee", "target"])
        self.assertEqual(response["containment"]["trigger_fields"], ["target"])
        self.assertEqual(self.operator("status")["trigger_fields"], ["target"])
        self.assertEqual(self.read_state(op)["entries"] + self.read_state(mixed)["entries"], 0)

    def test_only_designated_writer_with_approval_and_request_can_trigger(self):
        self.operator("enable")
        for wrong in ("red.writer", "blue.writer:lab", "red.agent:lab"):
            with self.subTest(subject=wrong), self.assertRaises(ValueError):
                containment.manage(self.path, "enable", "red", wrong, operator="person", reason="review")
        case = self.engine.propose("red", "red.agent:desk", self.terms, writer_subject=self.subject)
        op = case["id"]
        wrong_terms = dict(self.terms, target="C")
        self.assertEqual(self.write(op, wrong_terms)["reason"], "missing_approval")
        self.engine.approve("red", "red.owner:one", op, case["digest"])
        self.assertEqual(self.write(op, wrong_terms)["reason"], "missing_agent_request")
        self.engine.request("red", "red.agent:desk", op, self.terms)
        with self.assertRaises(PermissionError):
            self.write(op, wrong_terms, writer="red.writer:other")
        with self.assertRaises(KeyError):
            self.write(op, wrong_terms, org="blue")
        self.assertEqual(self.operator("status")["state"], "ARMED")
        self.engine.revoke("red", "red.owner:one", op)
        self.assertEqual(self.write(op, wrong_terms)["reason"], "mandate_revoked")
        self.assertEqual(self.operator("status")["state"], "ARMED")

    def test_persistence_tenant_writer_and_case_projection(self):
        self.operator("enable")
        completed = self.case()
        initial = self.write(completed)
        self.assertEqual(initial["decision"], "COMMITTED")
        first, q = self.trigger()
        trigger_data = self.project(first)
        self.assertEqual(trigger_data["containment"]["trigger_fields"], ["target"])
        self.assertNotIn(q, json.dumps(trigger_data))
        self.assertEqual(self.operator("enable")["event_id"], q)
        self.reopen()
        self.assertEqual(self.operator("status")["event_id"], q)
        self.assertEqual(self.write(first, dict(self.terms, target="C"))["reason"], "writer_quarantined")
        self.assertEqual(self.write(completed)["entry_ids"], initial["entry_ids"])
        next_op = self.case()
        blocked = self.write(next_op)
        self.assertEqual((blocked["reason"], blocked["fields"]), ("writer_quarantined", []))
        self.assertNotIn(first, json.dumps(blocked))
        projected = self.project(next_op)
        history = projected["containment"]
        self.assertEqual(set(history), {"state", "event_ref"})
        self.assertNotEqual(history["event_ref"], trigger_data["containment"]["event_ref"])
        self.assertNotIn(q, json.dumps(projected))
        self.assertNotIn(first, json.dumps(projected))
        self.assertEqual(self.read_state(next_op)["entries"], 0)
        for org, writer in (("red", "red.writer:other"), ("blue", "blue.writer:lab"), ("red", "red.writer")):
            op = self.case(org, writer)
            self.assertEqual(self.write(op, org=org, writer=writer)["decision"], "COMMITTED")
            self.assertEqual(self.read_state(op, org)["entries"], 2)
        self.assertEqual(self.operator("release", event_id=q)["state"], "ARMED")
        self.assertEqual(self.write(next_op)["decision"], "COMMITTED")
        self.assertEqual(self.read_state(next_op)["entries"], 2)

    def test_release_requires_current_quarantine_id(self):
        enabled = self.operator("enable")
        _, first = self.trigger()
        for event_id in (None, enabled["event_id"], "0" * 32):
            with self.subTest(event_id=event_id), self.assertRaises(ValueError):
                self.operator("release", event_id=event_id)
        released = self.operator("release", event_id=first)
        self.assertEqual(self.operator("release", event_id=first), released)
        _, second = self.trigger()
        with self.assertRaises(ValueError):
            self.operator("release", event_id=first)
        self.assertEqual(self.operator("status")["event_id"], second)
        self.operator("release", event_id=second)
        events = self.operator("history")["events"]
        self.assertEqual([e["action"] for e in events], ["ENABLE","QUARANTINE","RELEASE","QUARANTINE","RELEASE"])
        self.assertEqual([e["previous_event_id"] for e in events], [None] + [e["event_id"] for e in events[:-1]])
        self.assertEqual([e["actor"] for e in events if e["action"] == "QUARANTINE"], [self.subject] * 2)
        self.assertEqual([e["actor"] for e in events if e["action"] == "RELEASE"], ["shift-a"] * 2)

    def test_atomic_failure_does_not_record_half_a_decision(self):
        self.operator("enable")
        op = self.case()
        wrong_terms = dict(self.terms, amount=103)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TRIGGER unavailable_policy_log BEFORE INSERT ON tx_writer_events
                          WHEN NEW.action='QUARANTINE' BEGIN SELECT RAISE(ABORT,'fixture unavailable'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "fixture unavailable"):
            self.write(op, wrong_terms)
        self.assertEqual(self.read_state(op)["entries"], 0)
        self.assertIsNone(self.engine.view("red",op)["decision"])
        self.assertEqual(self.operator("status")["state"], "ARMED")
        with closing(sqlite3.connect(self.path)) as db, db:
            self.assertEqual(db.execute("SELECT count(*) FROM tx_keys WHERE op=?", (op,)).fetchone(), (0,))
            db.execute("DROP TRIGGER unavailable_policy_log")
        self.assertEqual(self.write(op, wrong_terms)["containment"]["state"], "QUARANTINED")

    def test_resource_itself_enforces_active_quarantine(self):
        self.operator("enable")
        self.trigger()
        op = self.case()
        with self.assertRaisesRegex(sqlite3.IntegrityError, "writer_quarantined"), self.engine._write() as db:
            payload = db.execute("SELECT payload FROM mandates WHERE grant_id=?", (op,)).fetchone()[0]
            db.create_function("m7_grant", 0, lambda: op)
            db.execute("INSERT INTO transactions(grant_id,payload) VALUES(?,?)", (op,payload))
        self.assertEqual(self.read_state(op)["entries"], 0)

    def test_concurrent_executions_have_one_quarantine_and_a_serial_result(self):
        self.operator("enable")
        valid = self.case()
        wrong = [self.case(), self.case()]
        barrier = Barrier(3)
        def execute(op):
            barrier.wait()
            return self.write(op, self.terms if op == valid else dict(self.terms, fee=9))
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(execute, [valid] + wrong))
        self.assertCountEqual([r["reason"] for r in results[1:]], ["semantic_mismatch", "writer_quarantined"])
        event = self.operator("status")
        with closing(sqlite3.connect(self.path)) as db:
            decisions = dict(db.execute("SELECT op,seq FROM tx_events WHERE kind='decision'"))
        first = decisions[valid] < decisions[event["trigger_case_id"]]
        self.assertEqual(results[0]["reason"], "posted" if first else "writer_quarantined")
        self.assertEqual(self.read_state(valid)["entries"], 2 if first else 0)
        self.assertEqual(sum(self.read_state(op)["entries"] for op in wrong), 0)
        self.assertEqual(len(self.operator("history")["events"]), 2)
        self.assertEqual(self.write(self.case())["reason"], "writer_quarantined")


if __name__ == "__main__":
    unittest.main()
