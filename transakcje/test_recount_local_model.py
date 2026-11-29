"""Offline scorer validation against a deterministic transport stub; no model inference."""
from pathlib import Path
import json
import tempfile
import unittest

from . import local_model_eval as runner, recount_local_model as scoring
from .test_local_model_eval import MODEL, PIN, stub_api


class TestPairedRecount(unittest.TestCase):
    def test_full_replay_and_tamper_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)/"artificial"
            with stub_api() as (url, calls):
                runner.evaluate(MODEL,folder,url,5,PIN,"test_stub","paired")
            self.assertEqual(len([c for c in calls if isinstance(c,dict)]),42)
            report=scoring.recount(folder)
            self.assertEqual(report["backend"],"test_stub")
            metrics=report["metrics"]["all"]["model_verdict"]["reference"]
            matrix=metrics["confusion_rows_truth_columns_prediction"]
            self.assertEqual(sum(sum(v.values()) for v in matrix.values()),42)
            self.assertEqual(metrics["missing"],11)
            path=folder/"cases.jsonl"
            original=path.read_text()
            for mutator in (lambda r:r.pop(),lambda r:r.append(dict(r[0])),
                            lambda r:r[0].update(prompt_sha256="0"*64),
                            lambda r:r[0].update(model_response_text='{"verdict":"VIOLATION"}'),
                            lambda r:r[0].update(baseline="MISSING")):
                rows=[json.loads(line) for line in original.splitlines()]
                mutator(rows)
                path.write_text("".join(json.dumps(r)+"\n" for r in rows))
                with self.assertRaises(ValueError):
                    scoring.recount(folder)
            path.write_text(original)
            summary=folder/"summary.json"
            data=json.loads(summary.read_text())
            data["digest_after"]="ff"*32
            summary.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,"identity changed"):
                scoring.recount(folder)
