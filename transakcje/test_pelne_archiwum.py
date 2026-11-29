"""Independent regressions for all-report retention, durability and the disk floor."""
from contextlib import closing
import errno
import hashlib
import json
from pathlib import Path
import sqlite3
import struct
import tempfile
import unittest
from unittest.mock import patch
import zlib

from . import kampania_pelna as k


class FullRetention(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root/"000.bin").write_bytes(struct.pack("<QBI",0,0,751380))
        self.spec = dict(input_dir=str(self.root), retain_all_reports=True, cases=1,
                         min_free_gib=12, workers=1, batch_size=1, **k.pins(self.root))
        self.lane = self.root/"lanes"/"0"
        self.lane.mkdir(parents=True)
        self.db = sqlite3.connect(self.root/"journal.sqlite")
        self.addCleanup(self.db.close)
        self.db.executescript(
            "CREATE TABLE done(start INTEGER PRIMARY KEY,stop,plan,sha,records,sample,input_sha);"
            "CREATE TABLE progress(lane INTEGER PRIMARY KEY,cursor,completed,plan);"
            "CREATE TABLE attempts(id TEXT PRIMARY KEY,lane,start,at,ended,status);"
            "INSERT INTO progress VALUES(0,0,0,'p');"
            "INSERT INTO attempts VALUES('t',0,0,'start',NULL,'running');")
        self.db.execute(k.ARCHIVE_SCHEMA)
        self.db.commit()

    def measure(self):
        code, result = k.active_batch(self.root,self.lane,"p",self.spec,0,1)
        self.assertEqual(code,0)
        return result

    def commit(self,result):
        return k.commit_block(self.db,self.root,self.spec,"p",0,0,1,0,"t",result)

    def state(self):
        return tuple(self.db.execute("SELECT (SELECT COUNT(*) FROM done),(SELECT COUNT(*) FROM raw_reports),"
                                     "(SELECT completed FROM progress),(SELECT status FROM attempts)").fetchone())

    def test_exact_bytes_scope_and_real_signature_preserved(self):
        result=self.measure()
        self.assertEqual(self.commit(result),0)
        raw, digest = self.db.execute("SELECT data,sha FROM raw_reports").fetchone()
        decoded=zlib.decompress(raw)
        self.assertEqual(hashlib.sha256(decoded).hexdigest(),digest)
        self.assertTrue(decoded.endswith(b"\n"))
        report=json.loads(decoded)
        with closing(sqlite3.connect(self.lane/"active-0"/"cases.sqlite")) as active:
            original=zlib.decompress(active.execute("SELECT val FROM cases WHERE idx=0").fetchone()[0])
        self.assertEqual(decoded,original+b"\n")
        compact=zlib.decompress(self.db.execute("SELECT records FROM done").fetchone()[0])
        self.assertEqual(hashlib.sha256(original).digest(),compact[-32:])
        self.assertEqual(report["evidence"]["proof"]["challenge"],report["challenge"])
        self.assertEqual(self.state(),(1,1,1,"completed"))
        self.assertEqual(k.validate_tip(self.db,0,self.spec,"p"),(1,1))

    def test_floor_race_after_signed_response_preserves_batch_for_real_resume(self):
        result=self.measure()
        free=12*(1<<30)+2048
        usage=k.shutil.disk_usage(self.root)._replace(free=free)
        with patch.object(k.shutil,"disk_usage",return_value=usage):
            self.assertEqual(self.commit(result),75)
        self.assertEqual(self.state(),(0,0,0,"running"))
        resumed=self.measure()
        self.assertEqual(result,resumed)
        self.assertEqual(self.commit(resumed),0)
        self.assertEqual(self.state(),(1,1,1,"completed"))

    def test_atomic_rollback_on_failure_after_archive_insert(self):
        result=self.measure()
        self.db.execute("CREATE TRIGGER block_advance BEFORE UPDATE ON progress BEGIN "
                        "SELECT RAISE(ABORT,'simulated interrupted checkpoint'); END")
        self.db.commit()
        with self.assertRaisesRegex(sqlite3.IntegrityError,"simulated"):
            self.commit(result)
        self.assertEqual(self.state(),(0,0,0,"running"))
        self.db.execute("DROP TRIGGER block_advance")
        self.db.commit()
        self.assertEqual(self.commit(result),0)

    def test_altered_full_bytes_even_with_recomputed_block_hash_are_rejected(self):
        self.assertEqual(self.commit(self.measure()),0)
        data=self.db.execute("SELECT data FROM raw_reports").fetchone()[0]
        raw=zlib.decompress(data).replace(b"Case-0",b"Case-X")
        self.assertNotEqual(raw,zlib.decompress(data))
        self.db.execute("UPDATE raw_reports SET data=?,sha=?",(zlib.compress(raw),hashlib.sha256(raw).hexdigest()))
        self.db.commit()
        with self.assertRaisesRegex(ValueError,"commitment"):
            k.validate_tip(self.db,0,self.spec,"p")

    def test_missing_archive_is_not_a_complete_checkpoint(self):
        self.assertEqual(self.commit(self.measure()),0)
        self.db.execute("DELETE FROM raw_reports")
        self.db.commit()
        with self.assertRaisesRegex(ValueError,"missing full"):
            k.validate_tip(self.db,0,self.spec,"p")

    def test_semantic_archive_preserves_all_canonical_bytes_before_commit(self):
        self.spec["report_archive"] = {"codec":k.SEMANTIC_CODEC}
        result = self.measure()
        self.assertEqual(self.commit(result),0)
        digest,codec,data = self.db.execute("SELECT sha,codec,data FROM raw_reports").fetchone()
        self.assertEqual(codec,k.SEMANTIC_CODEC)
        with closing(sqlite3.connect(self.lane/"active-0"/"cases.sqlite")) as active:
            expected=zlib.decompress(active.execute("SELECT val FROM cases WHERE idx=0").fetchone()[0])+b"\n"
        self.assertEqual(k.semantic_codec().unpack(data),expected)
        self.assertEqual(hashlib.sha256(expected).hexdigest(),digest)
        self.assertEqual(k.validate_tip(self.db,0,self.spec,"p"),(1,1))

    def test_wrong_codec_or_altered_roundtrip_keeps_evidence_outside_denominator(self):
        self.spec["report_archive"] = {"codec":k.SEMANTIC_CODEC}
        with patch.object(k.semantic_codec(),"unpack",return_value=b"altered"):
            with self.assertRaisesRegex(ValueError,"changed inside archive"):
                self.measure()
        self.assertEqual(self.state(),(0,0,0,"running"))
        self.assertTrue((self.lane/"active-0"/"cases.sqlite").exists())
        self.assertEqual(self.commit(self.measure()),0)
        self.db.execute("UPDATE raw_reports SET codec='jsonl-zlib9'")
        self.db.commit()
        with self.assertRaisesRegex(ValueError,"unsupported codec"):
            k.validate_tip(self.db,0,self.spec,"p")

    def test_operating_system_and_sqlite_out_of_space_are_recognized(self):
        self.assertTrue(k.disk_full(OSError(errno.ENOSPC,"disk full")))
        err=sqlite3.OperationalError("SQLITE_FULL")
        err.sqlite_errorcode=sqlite3.SQLITE_FULL
        self.assertTrue(k.disk_full(err))
        self.assertFalse(k.disk_full(sqlite3.OperationalError("unrelated")))


if __name__ == "__main__":
    unittest.main()
