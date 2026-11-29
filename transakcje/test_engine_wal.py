"""Check real rollback-to-WAL upgrades and bound contention in the constructor."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import tempfile
from threading import Barrier, Event
import time
import unittest
from unittest.mock import patch

from . import engine


def legacy_database(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript(engine.m7.SCHEMA + engine.SCHEMA)
        db.execute("INSERT INTO policy VALUES(1,1)")
        db.execute("INSERT INTO tx_orgs VALUES('prior',17)")


class WalMigrationTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / "legacy.sqlite"
        self.key = self.folder / "sign.key"
        legacy_database(self.path)
        self.connect = sqlite3.connect

    def verify(self, path):
        with closing(self.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(db.execute("SELECT org,epoch FROM tx_orgs").fetchall(), [("prior",17)])
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE name='tx_writer_quarantine'").fetchall(),
                             [("tx_writer_quarantine",)])

    def test_upgrade_retries_real_busy_and_keeps_the_migration_timeout(self):
        busy = Event()
        observed_timeouts = []
        class ObservedConnection(sqlite3.Connection):
            def execute(self, sql, *args):
                try:
                    if sql == "BEGIN IMMEDIATE":
                        observed_timeouts.append(super().execute("PRAGMA busy_timeout").fetchone()[0])
                    return super().execute(sql, *args)
                except sqlite3.OperationalError as exc:
                    if sql == "PRAGMA journal_mode=WAL" and (exc.sqlite_errorcode & 255) == sqlite3.SQLITE_BUSY:
                        busy.set()
                    raise
        def connect(path, *, timeout):
            return self.connect(path, timeout=0.5, factory=ObservedConnection)
        with closing(self.connect(self.path)) as blocker, ThreadPoolExecutor(max_workers=1) as pool:
            blocker.execute("BEGIN IMMEDIATE")
            with patch.object(engine.sqlite3, "connect", connect):
                run = pool.submit(engine.Engine, self.path, self.key)
                try:
                    self.assertTrue(busy.wait(4), "no real WAL contention was observed")
                finally:
                    blocker.rollback()
                run.result(timeout=4)
        self.assertEqual(observed_timeouts,[500])
        self.verify(self.path)

    def test_busy_budget_expires_without_partial_migration(self):
        with closing(self.connect(self.path)) as blocker:
            blocker.execute("BEGIN IMMEDIATE")
            def short_connection(path, *, timeout):
                return self.connect(path, timeout=0.04)
            started = time.monotonic()
            with patch.object(engine.sqlite3, "connect", short_connection), self.assertRaises(sqlite3.OperationalError) as error:
                engine.Engine(self.path,self.key)
            self.assertEqual(error.exception.sqlite_errorcode & 255, sqlite3.SQLITE_BUSY)
            self.assertLess(time.monotonic() - started, 2)
            self.assertFalse(blocker.execute("SELECT 1 FROM sqlite_master WHERE name='tx_writer_quarantine'").fetchone())
            blocker.rollback()
        engine.Engine(self.path,self.key)
        self.verify(self.path)

    def test_readonly_error_is_propagated_without_retry(self):
        wal_calls = []
        def read_only(path, *, timeout):
            db = self.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=0.5)
            db.set_trace_callback(lambda sql: wal_calls.append(sql) if sql=="PRAGMA journal_mode=WAL" else None)
            return db
        with patch.object(engine.sqlite3, "connect", read_only), self.assertRaises(sqlite3.OperationalError) as error:
            engine.Engine(self.path,self.key)
        self.assertEqual(error.exception.sqlite_errorcode & 255, sqlite3.SQLITE_READONLY)
        self.assertEqual(len(wal_calls),1)

    def test_simultaneous_legacy_migrations(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            for i in range(64):
                path = self.folder / f"migration-{i}.sqlite"
                shutil.copyfile(self.path,path)
                start = Barrier(2)
                def migrate():
                    start.wait(timeout=4)
                    engine.Engine(path,self.key)
                jobs = [pool.submit(migrate) for _ in range(2)]
                for job in jobs:
                    job.result(timeout=4)
                self.verify(path)


if __name__ == "__main__":
    unittest.main()
