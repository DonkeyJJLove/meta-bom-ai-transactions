"""Offline durability checks. Fixtures never contact local inference providers."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import gzip
from itertools import count
import json
import sqlite3
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import million_passive as runner


class Backend:
    def __init__(self):
        self.calls = []
        self.reject = None
        self.effect = None

    def identify(self,m,full):
        return "0"*64 if self.reject == m else runner.MODELS[m][2]

    def generate(self,m,prompt):
        self.calls.append((m,prompt))
        return self.effect(m,prompt) if self.effect else ('{"verdict":"UNKNOWN"}',{})


class MillionTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.out = self.base/"campaign"
        self.fake = Backend()

    def campaign(self, n=5, block=2, **kw):
        config = runner.plan(n,block,"unit-test-million","offline_test_double")
        return runner.run(self.out,config,self.fake,min_free_gib=0,**kw)

    def status(self):
        with closing(runner.readonly(self.out)) as db:
            return runner.status(db)

    def test_full_plan_allocates_one_case_before_first_generation(self):
        def stop(m,prompt):
            (self.out/"STOP").touch()
            return '{"verdict":"BLOCKED"}',{}
        self.fake.effect = stop
        res = self.campaign(1000000,210)
        self.assertEqual((res["target_pairs"],res["finalized"],res["state"]),(3000000,1,"stopped"))
        with closing(runner.readonly(self.out)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM cases").fetchone()[0],1)
        self.assertEqual(len(list((self.out/"blocks").glob("*.gz"))),1)

    def test_rotation_pairing_recovery_from_ambiguous_call_and_raw_sample(self):
        def crash(m,prompt):
            if len(self.fake.calls) == 2:
                raise KeyboardInterrupt()
            return '{"verdict":"BLOCKED"}',{}
        self.fake.effect = crash
        result = self.campaign()
        self.assertEqual(result["state"],"interrupted")
        self.assertEqual(result["models"]["qwen32"]["inflight"],1)
        self.fake.effect = None
        result = self.campaign(resume=True)
        self.assertEqual((result["finalized"],result["remaining"],result["cases_with_three_finalized"]),(15,0,5))
        self.assertEqual((result["cases_with_three_valid"],result["cases_with_three_confirmed_responses"]),(4,4))
        self.assertEqual(result["models"]["qwen32"]["interrupted"],1)
        self.assertEqual(len(set(self.fake.calls)),15)
        self.assertEqual(len(self.fake.calls),15)
        samples = runner.samples(self.out,15)
        prompts = [(x["model"],x["case"]["prompt"]) for x in samples["pairs"]]
        self.assertEqual(len(set(prompts)),15)
        self.assertEqual(self.fake.calls[0][1],self.fake.calls[1][1])
        self.assertEqual(len(set(x["case"]["id"] for x in samples["pairs"])),5)
        self.assertEqual([m for m,_ in self.fake.calls[:5]],[0,1,2,1,1])
        self.assertEqual(self.campaign(resume=True)["state"],"complete")
        self.assertEqual(len(self.fake.calls),15)
        with self.assertRaisesRegex(ValueError,"differ"):
            self.campaign(n=6,resume=True)

    def test_decoder_limit_transport_pin_and_storage_failures(self):
        responses = iter([('{"verdict":"BLOCKED"}',{"finish_reason":"length"}),("garbage",{}),OSError()])
        def reply(m,prompt):
            raw = next(responses)
            if isinstance(raw,Exception):
                raise raw
            return raw
        self.fake.effect = reply
        result = self.campaign(n=1)
        self.assertEqual([s["valid"] for s in result["models"].values()],[0,0,0])
        self.assertEqual(result["models"]["qwen7"]["invalid"],1)
        self.assertEqual(result["models"]["gptoss"]["transport"],1)
        self.assertEqual(result["cases_with_three_confirmed_responses"],0)
        self.out = self.base/"bad-pin"
        self.fake.reject = 2
        with self.assertRaisesRegex(ValueError,"pin"):
            self.campaign()
        self.assertEqual(self.status()["state"],"verification_failed")
        self.assertEqual(len(self.fake.calls),3)
        self.fake.reject = None
        with self.assertRaisesRegex(ValueError,"historical pin"):
            self.campaign(resume=True)
        self.out = self.base/"disk-floor"
        with patch.object(runner,"disk_ok",return_value=False):
            self.assertEqual(self.campaign()["state"],"disk_floor")
        self.assertEqual(len(self.fake.calls),3)

    def test_failed_or_missing_post_pin_is_never_replaced_with_a_later_positive_pin(self):
        for fault in ('negative', 'missing', 'missing-final', 'missing-both', 'after-early'):
            with self.subTest(fault=fault):
                self.out = self.base/fault
                # The test double can complete inside one Windows clock tick.
                # Give each journal event its own instant so a post-pin moved
                # back to "started" is provably earlier than the response.
                origin = datetime(2026, 1, 1, tzinfo=timezone.utc)
                ticks = count()
                def clock():
                    return (origin + timedelta(microseconds=next(ticks))).isoformat()
                with patch.object(runner.large, 'utc', side_effect=clock):
                    self.assertTrue(self.campaign(n=1)['identity']['resume_identity_verified'])
                with closing(sqlite3.connect(self.out/'progress.sqlite')) as db, db:
                    scope = "WHERE block=0 AND model=1 AND stage='after_block'"
                    if fault == 'negative':
                        db.execute('UPDATE checks SET fingerprint=NULL '+scope)
                    elif fault == 'missing':
                        db.execute('DELETE FROM checks '+scope)
                    elif fault == 'missing-final':
                        db.execute("DELETE FROM checks WHERE stage='session_final_full'")
                    elif fault == 'after-early':
                        started,ended=db.execute('SELECT started,ended FROM attempts WHERE model=1').fetchone()
                        self.assertLess(started,ended)
                        db.execute("UPDATE checks SET utc=(SELECT started FROM attempts WHERE model=1) "+scope)
                    else:
                        db.execute("DELETE FROM checks WHERE block=0 AND model=1 AND stage IN ('before_block','after_block')")
                    before = db.execute('SELECT count(*) FROM checks').fetchone()
                calls = len(self.fake.calls)
                self.assertLess(self.status()['identity']['responses_in_verified_sessions'],3)
                with self.assertRaisesRegex(ValueError,'historical pin'):
                    self.campaign(n=1,resume=True)
                self.assertEqual(len(self.fake.calls),calls)
                with closing(runner.readonly(self.out)) as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM checks').fetchone(),before)

    def test_legacy_manifest_must_match_all_original_sources_except_operational_guard(self):
        self.campaign(n=1)
        f=self.out/'plan.json'
        plan=json.loads(f.read_bytes())
        plan['source_sha256'].pop(runner.pin_guard.__name__)
        plan['source_sha256']['runner']=runner.FROZEN_RUNNER_SHA
        runner.local.write_summary(f,plan)
        with closing(sqlite3.connect(self.out/'progress.sqlite')) as db, db:
            db.execute('UPDATE plan SET json=?,hash=?',(runner.c.canon(plan),runner.c.digest(plan)))
        self.assertTrue(self.campaign(n=1,resume=True)['identity']['resume_identity_verified'])
        with patch.object(runner.pin_guard, 'APPROVED_LEGACY_SUCCESSOR', '0'*64):
            with self.assertRaisesRegex(ValueError, 'differ'):
                self.campaign(n=1,resume=True)
        plan['seed']='different'
        runner.local.write_summary(f,plan)
        with closing(sqlite3.connect(self.out/'progress.sqlite')) as db, db:
            db.execute('UPDATE plan SET json=?,hash=?',(runner.c.canon(plan),runner.c.digest(plan)))
        with self.assertRaisesRegex(ValueError,'differ'):
            self.campaign(n=1,resume=True)

    def test_freeze_reconstructs_identical_records_across_block_boundaries(self):
        a = runner.freeze(0,23,"other-test-seed")
        b = runner.freeze(0,1,"other-test-seed") + runner.freeze(1,22,"other-test-seed")
        self.assertEqual(a,b)
        self.assertEqual(len(set(r["scenario"] for r in a[:21])),21)
        self.assertEqual(len(set(r["id"] for r in a)),23)
        for r in a:
            self.assertEqual(r["hash"],runner.large.sha(r["prompt"].encode()))

    def test_resume_checks_fingerprint_of_frozen_block(self):
        def stop(m,prompt):
            (self.out/"STOP").touch()
            return '{}',{}
        self.fake.effect = stop
        self.campaign()
        path = runner.block_path(self.out,0)
        with gzip.open(path,"wb") as handle:
            handle.write(b'{}\n')
        with self.assertRaisesRegex(ValueError,"frozen block"):
            self.campaign(resume=True)
        self.assertEqual(self.status()["state"],"verification_failed")


if __name__ == "__main__":
    unittest.main()
