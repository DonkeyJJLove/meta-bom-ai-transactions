"""Technical tests of the passive runner using synthetic local callables only."""
import gzip
import json
from pathlib import Path
import tempfile
import unittest

from . import large_model_eval as runner

PIN = "12" * 32


class TestLargeModelEval(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.corpus = self.root / "frozen"
        self.out = self.root / "run"
        self.manifest = runner.prepare(self.corpus, ["tech-small"], 1)

    def invoke(self, generate, resume=False, identify=lambda: PIN, options=None):
        return runner.run_campaign(self.corpus, self.out, "test-stub", PIN, 2, resume,
                                   "technical_stub", identify, generate, options=options)

    def rows(self):
        return list(map(json.loads, (self.out / "cases.jsonl").read_bytes().splitlines()))

    def test_deterministic_and_checksum_sensitive(self):
        self.assertEqual(self.manifest, runner.prepare(self.root / "again", ["tech-small"], 1))
        manifest, records = runner.load_dataset(self.corpus)
        self.assertEqual(len(records), 21)
        self.assertEqual(manifest["case_ids"], [r["case_id"] for r in records])
        for case in records:
            prompt = runner.local.make_prompt(case)
            self.assertEqual(case["prompt_sha256"], runner.sha(prompt.encode()))
            document = json.loads(prompt.removeprefix(runner.local.GUIDE))
            self.assertEqual(set(document), {"case_id", "terms", "events", "receipt", "checkpoint"})
        archive = self.corpus / "fixtures.jsonl.gz"
        archive.write_bytes(gzip.compress(gzip.decompress(archive.read_bytes()) + b" "))
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            runner.load_dataset(self.corpus)

    def test_three_transport_faults_resume_once_and_count_all_attempts(self):
        def failures(prompt):
            raise TimeoutError()

        initial = self.invoke(failures)
        self.assertEqual((initial["completed"], initial["remaining"], initial["stop_reason"]),
                         (3, 18, "transport_errors"))
        self.assertEqual(initial["no_valid_answer"], 3)
        with self.assertRaises(FileExistsError):
            self.invoke(failures)
        original = self.rows()
        answers = iter([("anything", {}), ('{"verdict":"CONFIRMED"}', {"finish_reason": "length"})]
                       + [('{"verdict":"UNKNOWN"}', {})] * 16)
        completed = self.invoke(lambda p: next(answers), resume=True)
        self.assertTrue(completed["run_complete"])
        self.assertTrue(completed["identity_stable"])
        self.assertEqual(completed["no_valid_answer"], 5)
        self.assertEqual(completed["correct"] + completed["incorrect"] + completed["no_valid_answer"], 21)
        self.assertEqual(self.rows()[:3], original)
        self.assertEqual(self.rows()[3]["error"], "invalid_verdict")
        self.assertEqual(self.rows()[4]["error"], "generation_limit")
        first_bytes = (self.out / "cases.jsonl").read_bytes()
        self.invoke(lambda _: self.fail("resubmitted a previously attempted case"), resume=True)
        self.assertEqual((self.out / "cases.jsonl").read_bytes(), first_bytes)
        with self.assertRaisesRegex(ValueError, "configuration"):
            self.invoke(failures, resume=True, options={"seed": 3})

    def test_interruption_is_charged_once_and_retains_unverified_session(self):
        def interrupt(prompt):
            raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            self.invoke(interrupt)
        seen = []
        def answer(prompt):
            seen.append(prompt)
            return '{"verdict":"VIOLATION"}', {}
        final = self.invoke(answer, resume=True)
        self.assertEqual(len(seen), 20)
        rows = self.rows()
        self.assertEqual(rows[0]["error"], "interrupted_inflight")
        self.assertEqual(len({r["case_id"] for r in rows}), 21)
        self.assertFalse(final["identity_stable"])
        self.assertEqual(final["stop_reason"], "model_identity_unverified")
        self.assertEqual(final["remaining"], 0)
        self.assertIsNone(final["sessions"][0]["digest_after"])

    def test_wrong_pin_before_or_after(self):
        with self.assertRaisesRegex(ValueError, "pinned"):
            self.invoke(lambda p: self.fail("generation without matching identity"), identify=lambda: "00" * 32)
        self.assertFalse(self.out.exists())
        identities = iter([PIN, "00" * 32])
        final = self.invoke(lambda p: ('{"verdict":"BLOCKED"}', {}), identify=lambda: next(identities))
        self.assertFalse(final["run_complete"])
        self.assertEqual(final["completed"], 21)
        self.assertEqual(final["stop_reason"], "model_identity_unverified")
