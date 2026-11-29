"""Differential and failure-boundary tests for the one-hour, full M7 workload on Moon."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
import zlib

from . import kampania_godzinna as h, kampania_pelna as k


class Hourly(unittest.TestCase):
    def setUp(self):
        scratch=tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root=Path(scratch.name)
        self.spec={"min_free_gib":12,"deadline_ns":time.perf_counter_ns()+120_000_000_000,"start_ns":0,
                   **k.pins(self.root)}

    def test_all_16_profiles_have_identical_semantics_with_independent_stores(self):
        owner=self.root/"keys"/"owner"
        cred=self.root/"cred.sqlite"
        engine=h.TimedEngine(self.root/"source.sqlite",owner)
        def run(engine,authdb,client):
            records=[]
            with closing(k.db_open(engine.db_path,read=True)) as reader:
                for i in range(16):
                    r=k.run_case(i,engine,reader,client,authdb,k.observer.private_key(self.root/"keys"/"observer"),
                                 k._load_key(self.root/"keys"/"fee"),self.spec)
                    k.check(r)
                    records.append((r["decision"]["decision"],r["decision"]["reason"],r["decision"]["fields"],
                                    r["witness"]["verdict"],r["witness"]["reason"],r["witness"]["fields"],
                                    [(leg[2],leg[3],leg[4]) for leg in r["legs"]],r["balances"]))
            return records

        def app(engine,authdb):
            return k.observer.create_app(engine.db_path,authdb,self.root/"keys"/"observer",Path(str(owner)+".pub"))
        with h.ram_databases(engine.db_path,cred,self.root):
            accelerated=run(engine,cred,h.DirectClient(app(engine,cred)))
            ro=engine.db_path.resolve().as_uri()+"?mode=ro"
            with closing(sqlite3.connect(ro,uri=True)) as reader:
                self.assertEqual(reader.execute("PRAGMA query_only").fetchone()[0],1)
                with self.assertRaises(sqlite3.OperationalError):
                    reader.execute("DELETE FROM tx_orgs")
                self.assertEqual(reader.execute("SELECT count(*) FROM transactions").fetchone()[0],4)
        with closing(sqlite3.connect(engine.db_path)) as physical:
            self.assertEqual(physical.execute("SELECT count(*) FROM transactions").fetchone()[0],0)
        ref=h.TimedEngine(self.root/"reference.sqlite",owner)
        other=self.root/"ref-auth.sqlite"
        with h.TestClient(app(ref,other)) as client:
            original=run(ref,other,client)
        self.assertEqual(accelerated,original)

    def test_failed_ram_run_preserves_immutable_source_events_on_disk(self):
        engine=h.TimedEngine(self.root/"base.sqlite",self.root/"keys"/"owner")
        with self.assertRaisesRegex(RuntimeError,"synthetic interruption"):
            with h.ram_databases(engine.db_path,self.root/"auth.sqlite",self.root):
                engine.init_org("example")
                engine.propose("example","example.agent",k.inputs(0)[1])
                raise RuntimeError("synthetic interruption")
        with closing(sqlite3.connect(self.root/"failed-ledger.sqlite")) as evidence:
            self.assertEqual(evidence.execute("SELECT kind FROM tx_events").fetchall(),[("proposal",)])

    def test_verification_finished_before_deadline_but_durable_commit_late(self):
        work=self.root/"work"
        work.mkdir()
        db=sqlite3.connect(self.root/"journal.sqlite")
        self.addCleanup(db.close)
        h.prepare_db(db)
        db.execute("INSERT INTO dispatch VALUES(0,1,'t','issued')")
        db.commit()
        report=dict(start=0,stop=1,first_ns=10,effect_ns=15,checked_ns=20,sha="fake",input_sha="fixture",
                    records=zlib.compress(b"test"),raw_sha="raw",payload=zlib.compress(b"test"),work=str(work))
        with patch.object(h.time,"perf_counter_ns",return_value=101):
            h.commit(db,self.root,self.spec|{"start_ns":0,"deadline_ns":100},"manifest",report)
        self.assertEqual(db.execute("SELECT status FROM dispatch").fetchone()[0],"late")
        self.assertEqual(db.execute("SELECT first_ns,last_effect_ns,postcheck_ns,commit_ns FROM timings").fetchone(),
                         (10,15,20,101))
        self.assertEqual(db.execute("SELECT count(*) FROM raw_reports").fetchone()[0],1)

    def test_charge_to_window_stops_at_the_disk_floor_and_preserves_material(self):
        work=self.root/"pending"
        work.mkdir()
        db=sqlite3.connect(self.root/"journal.sqlite")
        self.addCleanup(db.close)
        h.prepare_db(db)
        db.execute("INSERT INTO dispatch VALUES(0,1,'t','issued')")
        db.commit()
        r=dict(start=0,stop=1,records=b"x",payload=b"y",work=str(work))
        with patch.object(k,"paused",return_value=75):
            h.commit(db,self.root,self.spec,"manifest",r)
        self.assertEqual(db.execute("SELECT status FROM dispatch").fetchone()[0],"disk_floor")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM done").fetchone()[0],0)
        self.assertTrue(work.exists())


if __name__=="__main__":
    unittest.main()
