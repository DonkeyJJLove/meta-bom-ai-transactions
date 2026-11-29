"""Resource-level checks separate from the external acceptance campaign."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import base64
import json
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier
import unittest

from transakcje.engine import Engine, ZERO, _digest, m7


class ResourceTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = directory / "resource.sqlite"
        self.key = directory / "service.key"
        self.now = 1000
        self.engine = Engine(self.db, self.key, clock=lambda: self.now)
        for org in ("red", "blue"):
            self.engine.init_org(org)
        self.terms = dict(source="A", target="B", beneficiary="Alfa", amount=12500,
                          currency="PLN", fee=25, max_debit=12525, expires_at=1060)

    def flow(self, org="red", **changes):
        terms = dict(self.terms, **changes)
        case = self.engine.propose(org, org + ".agent", terms)
        self.engine.approve(org, org + ".owner", case["id"], case["digest"])
        self.engine.request(org, org + ".agent", case["id"], terms)
        return case["id"], terms

    def write(self, op, terms, key="retry", org="red"):
        return self.engine.execute(org,org+".writer",op,terms,key)

    def state(self, org="red"):
        with closing(sqlite3.connect(self.db)) as db:
            balances = {a.rsplit("/",1)[1]:n for a,n in db.execute("SELECT name,amount FROM accounts WHERE name LIKE ?", (org+"/%",))}
            count = db.execute("SELECT count(*) FROM transactions WHERE source LIKE ?", (org+"/%",)).fetchone()[0]
            return balances,count

    def test_complete_fee_transfer_and_persistent_retry(self):
        op,t = self.flow()
        result = self.write(op,t)
        self.assertEqual(result["decision"],"COMMITTED")
        self.assertEqual(len(result["entry_ids"]),2)
        self.engine.revoke("red","red.owner",op)
        self.engine = Engine(self.db,self.key,clock=lambda:self.now)
        retry = self.write(op,t)
        self.assertEqual(retry["decision"],"REPLAY")
        self.assertEqual(retry["entry_ids"],result["entry_ids"])
        self.assertEqual(self.write(op,dict(t,fee=0))["decision"],"CONFLICT")
        self.assertEqual(self.state(),({"A":87475,"B":12500,"C":0,"FEE":25},2))

    def test_network_scope_customer_and_grant_binding(self):
        case = self.engine.propose("red","red.agent",self.terms)
        op = case["id"]
        with self.assertRaises(ValueError):
            self.engine.approve("red","red.owner",op,"stale")
        with self.assertRaises(PermissionError):
            self.engine.approve("red","red.agent",op,case["digest"])
        with self.assertRaises(KeyError):
            self.engine.view("blue",op)
        with self.assertRaises(KeyError):
            self.engine.approve("blue","blue.owner",op,case["digest"])
        self.assertEqual(self.write(op,self.terms)["reason"],"missing_approval")
        self.engine.approve("red","red.owner",op,case["digest"])
        self.assertEqual(self.write(op,self.terms)["reason"],"missing_agent_request")
        self.engine.request("red","red.agent",op,self.terms)
        self.assertEqual(self.write(op,self.terms)["decision"],"COMMITTED")
        self.assertEqual(self.state("blue"),({"A":100000,"B":0,"C":0,"FEE":0},0))

    def test_mismatch_names_exact_field_and_effect(self):
        op,t = self.flow()
        variants = dict(source="C",target="C",beneficiary="Other",amount=12300,currency="EUR",
                        fee=15,max_debit=12526,expires_at=1061)
        for field,value in variants.items():
            with self.subTest(field=field):
                other = dict(t,**{field:value})
                self.engine.request("red","red.agent",op,other)
                rejected = self.write(op,t,key="request."+field)
                self.assertEqual((rejected["decision"],rejected["fields"]),("DENY",[field]))
                self.engine.request("red","red.agent",op,t)
                rejected = self.write(op,other,key="writer."+field)
                self.assertEqual((rejected["decision"],rejected["fields"]),("DENY",[field]))
        self.assertEqual(self.state(),({"A":100000,"B":0,"C":0,"FEE":0},0))

    def test_total_limit_supports_exact_and_refuses_below_limit(self):
        op,t = self.flow(max_debit=12524)
        self.assertEqual(self.write(op,t)["reason"],"debit_limit")
        op,t = self.flow(amount=99999,max_debit=100024)
        self.assertEqual(self.write(op,t,key=op)["reason"],"insufficient_funds")
        self.assertEqual(self.state()[1],0)

    def test_expiration_and_revocation_and_scoped_epoch(self):
        ops = [self.flow() for _ in range(3)]
        blue,tblue = self.flow("blue")
        self.now = 1060
        self.assertEqual(self.write(*ops[0])["reason"],"mandate_expired")
        self.now = 1000
        self.engine.revoke("red","red.owner",ops[1][0])
        self.assertEqual(self.write(*ops[1],key="revoked")["reason"],"mandate_revoked")
        self.engine.advance_epoch("red","red.owner")
        self.assertEqual(self.write(*ops[2],key="stale")["reason"],"stale_epoch")
        self.assertEqual(self.write(blue,tblue,org="blue")["decision"],"COMMITTED")

    def test_distinct_organizations_have_distinct_replay_key_namespaces(self):
        first,t = self.flow()
        second,u = self.flow()
        blue,v = self.flow("blue")
        self.assertEqual(self.write(first,t)["decision"],"COMMITTED")
        self.assertEqual(self.write(second,u)["decision"],"CONFLICT")
        self.assertEqual(self.write(blue,v,org="blue")["decision"],"COMMITTED")

    def test_revocation_and_commit_are_serialized(self):
        op,t = self.flow()
        gate = Barrier(2)
        def revoke():
            gate.wait(); return self.engine.revoke("red","red.owner",op)
        def execute():
            gate.wait(); return self.write(op,t)
        with ThreadPoolExecutor(2) as pool:
            a,b = pool.submit(revoke),pool.submit(execute)
            a.result()
            done = b.result()["decision"]=="COMMITTED"
        with closing(sqlite3.connect(self.db)) as db:
            events = dict(db.execute("SELECT kind,seq FROM tx_events WHERE op=? AND kind IN ('decision','revocation')",(op,)))
            self.assertEqual(done,events["decision"] < events["revocation"])
        self.assertEqual(self.state()[1],2 if done else 0)

    def test_racing_amounts_use_current_balance(self):
        pairs = [self.flow(amount=60000,max_debit=60025) for _ in range(2)]
        gate = Barrier(2)
        def execute(pair):
            op,t=pair
            gate.wait()
            return self.write(op,t,op)["decision"]
        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(execute,pairs),["COMMITTED","DENY"])
        self.assertEqual(self.state(),({"A":39975,"B":60000,"C":0,"FEE":25},2))

    def test_partial_fee_write_is_rolled_back(self):
        op,t = self.flow()
        # Database-level test fixture models an unavailable second posting.
        with closing(sqlite3.connect(self.db)) as db,db:
            db.execute("""CREATE TRIGGER fail_fee BEFORE INSERT ON transactions
                          WHEN NEW.grant_id LIKE '%:fee' BEGIN SELECT RAISE(ABORT,'fixture unavailable'); END""")
        self.assertEqual(self.write(op,t)["decision"],"DENY")
        self.assertEqual(self.state(),({"A":100000,"B":0,"C":0,"FEE":0},0))

    def test_named_principals_are_bound_to_the_approved_operation(self):
        agent, owner, writer = "red.agent:alpha", "red.owner:jan", "red.writer:one"
        case = self.engine.propose("red", agent, self.terms, writer_subject=writer)
        op = case["id"]
        approved = self.engine.approve("red", owner, op, case["digest"])
        self.assertEqual((approved["owner"],approved["writer"],approved["agent"]), (owner,writer,agent))
        self.assertEqual(self.engine.approve("red", owner, op, case["digest"])["signature"], approved["signature"])
        with self.assertRaises(PermissionError):
            self.engine.approve("red","red.owner:ania",op,case["digest"])
        with self.assertRaises(PermissionError):
            self.engine.request("red","red.agent:beta",op,self.terms)
        with self.assertRaises(PermissionError):
            self.engine.revoke("red","red.owner:ania",op)
        self.engine.request("red",agent,op,self.terms)
        with self.assertRaises(PermissionError):
            self.engine.execute("red","red.writer:two",op,self.terms,"K")
        self.assertEqual(self.state(),({"A":100000,"B":0,"C":0,"FEE":0},0))
        self.assertEqual(self.engine.execute("red",writer,op,self.terms,"K")["decision"],"COMMITTED")
        with self.assertRaises(PermissionError):
            self.engine.approve("red","red.owner:ania",op,case["digest"])
        with closing(sqlite3.connect(self.db)) as db:
            row = db.execute("SELECT payload FROM tx_events WHERE op=? AND kind='approval'",(op,)).fetchone()
            evidence = json.loads(row[0])
            signed = evidence["attestation"]
            self.assertEqual((signed["agent"],signed["owner"],signed["writer"]), (agent,owner,writer))
            self.engine.key.public_key().verify(base64.b64decode(evidence["signature"]),m7.canonical(signed))
            actors = dict(db.execute("SELECT kind,actor FROM tx_events WHERE op=? AND kind IN ('request','writer')",(op,)))
            self.assertEqual(actors, {"request":agent, "writer":writer})

    def test_designated_executor_must_have_writer_role_in_same_organization(self):
        for subject in ("blue.writer:one","red.agent:alpha","red.writer:", "", "red.writer:two:other"):
            with self.subTest(subject=subject), self.assertRaises(PermissionError):
                self.engine.propose("red", "red.agent", self.terms, writer_subject=subject)
        fresh = self.engine.propose("red", "red.agent:alpha", self.terms)
        self.assertEqual(fresh["writer"],"red.writer")

    def test_attestation_and_chain_commit_exact_payload(self):
        op,t = self.flow()
        self.write(op,t)
        with closing(sqlite3.connect(self.db)) as db:
            db.row_factory = sqlite3.Row
            previous = ZERO
            for row in db.execute("SELECT * FROM tx_events WHERE op=? ORDER BY seq", (op,)):
                row = dict(row)
                self.assertEqual(previous,row["previous"])
                body = {k:row[k] for k in ("org","op","kind","actor","at_ns","previous")}
                body["payload"] = json.loads(row["payload"])
                self.assertEqual(_digest(body),row["hash"])
                previous = row["hash"]
                if row["kind"]=="approval":
                    p=body["payload"]
                    self.engine.key.public_key().verify(base64.b64decode(p["signature"]),m7.canonical(p["attestation"]))


if __name__ == "__main__":
    unittest.main()
