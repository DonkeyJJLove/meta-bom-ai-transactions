"""Check the exact wire budget and the provenance of supplementary runs."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import local_budget_control as control


class TestLocalBudgetControl(unittest.TestCase):
    def test_paired_control_uses_512_on_wire_and_in_output(self):
        corpus = Path(__file__).resolve().parents[1] / "walidacja/duze-modele/korpus-105"
        model, pin = "test-stub:only", "ef" * 32
        calls = []

        def request(address, path, timeout, payload=None):
            self.assertEqual(address, ("127.0.0.1", 11434))
            if path == "/api/tags":
                return {"models": [{"name": model, "digest": pin, "size": 2_000_000,
                                    "details": {"format": "gguf"}}]}
            self.assertEqual(path, "/api/generate")
            self.assertEqual(payload["options"], dict(control.large.OPTIONS, num_predict=512))
            self.assertEqual(payload["format"], control.local.SCHEMA)
            self.assertNotIn('"oracle_observable"', payload["prompt"])
            calls.append(payload["prompt"])
            return {"model": model, "done": True, "done_reason": "length" if len(calls) == 1 else "stop",
                    "response": '{"verdict":"CONFIRMED"}', "eval_count": 8}

        with tempfile.TemporaryDirectory() as d, patch.object(control.local, "request", side_effect=request):
            out = Path(d) / "stub"
            summary = control.run(corpus, out, model, pin, 2, "http://127.0.0.1:11434", 512, False)
            self.assertEqual((summary["completed"], summary["no_valid_answer"], summary["identity_stable"]),
                             (105, 1, True))
            self.assertEqual(summary["options"]["num_predict"], 512)
            self.assertEqual(len(set(calls)), 105)
            rows = list(map(json.loads, (out / "cases.jsonl").read_bytes().splitlines()))
            self.assertEqual(rows[0]["error"], "generation_limit")
            self.assertEqual(rows[0]["ollama_metrics"]["done_reason"], "length")
            self.assertEqual(json.loads((out / "supplement.json").read_bytes())["fixture_sha256"],
                             control.SUBSET_SHA256)
        self.assertEqual(control.large.OPTIONS["num_predict"], 64)
