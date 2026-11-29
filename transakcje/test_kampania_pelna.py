"""Moon regressions for the full-path harness, independent of long campaign totals."""
from contextlib import closing
import copy
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zlib

from fastapi.testclient import TestClient
from . import kampania_pelna as k


class Tests(unittest.TestCase):
    def test_material_inputs_reject_changed_profile_and_short_data(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = directory / "000.bin"
            path.write_bytes(struct.pack("<QBI",0,0,751380))
            spec = {"input_dir":tmp}
            self.assertEqual(k.input_block(spec,0,1),path.read_bytes())
            with self.assertRaisesRegex(ValueError,"short"):
                k.input_block(spec,0,2)
            path.write_bytes(struct.pack("<QBI",0,1,751380))
            with self.assertRaisesRegex(ValueError,"differ"):
                k.input_block(spec,0,1)

    def test_boundary_does_not_skip_input_shard(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            # Sparse unless the host filesystem materializes the hole.
            first = struct.pack("<QBI",9_999_999,15,1+((9_999_999*2654435761+6751379)%1_000_000))
            second = struct.pack("<QBI",10_000_000,0,751380)
            with (directory/"000.bin").open("wb") as f:
                f.seek(9_999_999*13)
                f.write(first)
            (directory/"001.bin").write_bytes(second)
            self.assertEqual(k.input_block({"input_dir":tmp},9_999_999,10_000_001),first+second)

    def test_resume_preserves_committed_effect_and_observes_freshly(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = k.pins(root)
            owner, alias = root/"keys"/"owner", root/"keys"/"observer"
            engine = k.Engine(root/"ledger.sqlite", owner)
            app = k.observer.create_app(engine.db_path, root/"auth.sqlite", alias, Path(str(owner)+".pub"))
            with closing(k.db_open(engine.db_path,read=True)) as reader, TestClient(app) as client:
                def read():
                    return k.run_case(1,engine,reader,client,root/"auth.sqlite",
                                      k.observer.private_key(alias),k._load_key(root/"keys"/"fee"),spec)
                first, second = read(), read()
                self.assertEqual(first["decision"],second["decision"])
                self.assertNotEqual(first["challenge"],second["challenge"])
                for report in (first,second):
                    record, sample = k.check(report)
                    self.assertEqual(len(record),66)
                    self.assertEqual(record[-32:],sha256(sample).digest())
                    self.assertEqual(json.loads(sample)["witness"]["verdict"],"CONFIRMED")
                self.assertEqual(reader.execute("SELECT count(*) FROM transactions").fetchone()[0],2)
                self.assertEqual(reader.execute("SELECT kind,count(*) FROM tx_events GROUP BY kind ORDER BY kind")
                                       .fetchall(),[(s,1) for s in ("approval","decision","proposal","request","writer")])
                for key, replacement in (("balances",{}),("legs",[])):
                    bad = dict(second)
                    bad[key] = replacement
                    with self.subTest(key=key), self.assertRaises(ValueError):
                        k.check(bad)
                bad = copy.deepcopy(second)
                bad["witness"]["verdict"] = "BLOCKED"
                with self.assertRaisesRegex(ValueError,"signed witness"):
                    k.check(bad)

    def test_detect_corrupt_committed_checkpoint(self):
        with TemporaryDirectory() as tmp, sqlite3.connect(":memory:") as db:
            root = Path(tmp)
            raw = struct.pack("<QBI",0,0,751380)
            (root/"000.bin").write_bytes(raw)
            db.executescript("CREATE TABLE progress(lane,cursor,completed,plan);"
                             "CREATE TABLE done(start,stop,plan,sha,records,input_sha);")
            db.execute("INSERT INTO progress VALUES (0,1,1,'p')")
            db.execute("INSERT INTO done VALUES (0,1,'p',?,?,?)",(k.sha(b'a'),zlib.compress(b'a'),k.sha(raw)))
            spec={"batch_size":1,"workers":1,"cases":1,"input_dir":tmp}
            # A mismatching hash must halt before a shard can be resumed.
            db.execute("UPDATE done SET sha='invalid'")
            with self.assertRaisesRegex(ValueError,"inconsistent"):
                k.validate_tip(db,0,spec,"p")

    def test_manual_stop_and_disk_floor(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(k.shutil,"disk_usage",return_value=k.shutil.disk_usage(root)._replace(free=0)):
                self.assertEqual(k.paused(root,12),75)
                (root/"STOP").touch()
                self.assertEqual(k.paused(root,12),76)
                (root/"FAIL-immutable.json").touch()
                self.assertEqual(k.paused(root,12),1)


if __name__ == "__main__":
    unittest.main()
