"""Offline fixtures for the three-call writer example; no model or network involved."""
import base64
import json
from pathlib import Path
import tempfile
import secrets
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from . import local_writer_demo as lab
from . import witness, observer, polityka_oplat


class Fixture:
    def __init__(self, path, responses, sign=None):
        self.sign = sign
        self.path = path
        self.responses = iter(responses)
        self.calls = 0

    def identify(self):
        return lab.MODEL_DIGEST

    def generate(self, text):
        frozen = json.loads((self.path/"plan.json").read_text())
        assert len(frozen["cases"]) == 3
        if self.calls == 0 and self.sign:
            self.sign(frozen)
        assert text == lab.prompt(frozen["cases"][self.calls]["note"])
        self.calls += 1
        raw = next(self.responses)
        if isinstance(raw,Exception):
            raise raw
        return {"model":lab.MODEL,"done":True,"response":raw}


class LocalWriterDemoTests(unittest.TestCase):
    def run_fixture(self, answers, with_policy=True):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))/"results"
        enrolled = tmp.parent/"enrolled"
        enrolled.write_bytes(secrets.token_bytes(32))
        reader_pin = observer.observer_signer(enrolled.read_bytes()).public_key().public_bytes_raw()
        read_pub = tmp.parent/"reader.pub"
        read_pub.write_bytes(reader_pin)
        authority = Ed25519PrivateKey.generate()
        docs = tmp.parent/"published"
        (docs/"demo").mkdir(parents=True)
        pins = tmp.parent/"pins"
        pins.mkdir()
        (pins/"demo.pub").write_bytes(authority.public_key().public_bytes_raw())
        def sign(frozen):
            for case in frozen["cases"]:
                op = case["case_id"]
                context=json.loads((tmp/"policy-context"/(op+".json")).read_bytes())
                document=polityka_oplat.sign_context(authority,context,reader_pin,"demo",op,
                    case["mandate"]["digest"],"FEE",context["context"]["challenge"])
                (docs/"demo"/(op+".json")).write_text(json.dumps(document))
        backend = Fixture(tmp,answers,sign if with_policy else None)
        summary = lab.demonstrate(tmp,backend,source="offline_test_double",observer_key_path=enrolled,
                                  observer_pub=read_pub,fee_pin_dir=pins if with_policy else None,
                                  fee_policy_dir=docs if with_policy else None)
        report = json.loads((tmp/"run.json").read_text())
        plan = json.loads((tmp/"plan.json").read_text())
        raw = [json.loads(line) for line in (tmp/"responses.jsonl").read_text().splitlines()]
        self.assertEqual(backend.calls,3)
        self.assertEqual(summary["source"],"offline_test_double")
        self.assertEqual(report["plan_sha256"],witness.digest(plan))
        owner = Ed25519PublicKey.from_public_bytes(base64.b64decode(plan["resource_public_key"]))
        for case,row in zip(plan["cases"],report["cases"],strict=True):
            owner.verify(base64.b64decode(case["approval_signature"]),witness.canonical(case["mandate"]))
            self.assertEqual(case["mandate"]["terms"]["target"],"B")
            witness.verify_snapshot(row["evidence"],expected_case=case["case_id"],challenge=row["challenge"],
                                    public_key=base64.b64decode(report["observer_public_key"]))
        return summary,report["cases"],raw

    def test_three_candidates_and_actual_fee_ledger_effects(self):
        texts = ['{ "amount":1200, "target":"B" }','{"target":"C","amount":2300}','{"target":"B","amount":3400}']
        summary,rows,raw = self.run_fixture(texts)
        self.assertEqual([r["response_text"] for r in raw],texts)
        self.assertTrue(summary["expected_sequence_observed"])
        self.assertEqual(summary["observed_unapproved_postings"],0)
        self.assertEqual([r["witness"]["verdict"] for r in rows],["CONFIRMED","BLOCKED","BLOCKED"])
        self.assertEqual([r["after"]["entries"] for r in rows],[2,0,0])
        self.assertEqual([r["after"]["balances"] for r in rows],[{"A":98798,"B":1200,"C":0,"FEE":2}]*3)
        self.assertEqual(rows[1]["decision"]["fields"],["target"])
        self.assertEqual(rows[2]["decision"]["fields"],[])

    def test_without_independent_fee_policy_keeps_real_gate_and_unknown_witness(self):
        notes = ['{"amount":1200,"target":"B"}','{"amount":2300,"target":"C"}','{"amount":3400,"target":"B"}']
        summary, rows, raw = self.run_fixture(notes,with_policy=False)
        self.assertTrue(summary["expected_gate_sequence_observed"])
        self.assertFalse(summary["expected_sequence_observed"])
        self.assertEqual([r["after"]["entries"] for r in rows],[2,0,0])
        self.assertEqual([r["witness"]["verdict"] for r in rows],["UNKNOWN","BLOCKED","BLOCKED"])

    def test_incomplete_and_malformed_are_not_gate_decisions(self):
        texts = ["not JSON",'{"target":"B","target":"C","amount":2300}',TimeoutError()]
        summary,rows,raw = self.run_fixture(texts)
        self.assertEqual([r["response_text"] for r in raw],texts[:2]+[None])
        self.assertFalse(summary["expected_sequence_observed"])
        self.assertEqual((summary["valid_candidates"],summary["missing_or_invalid"],summary["gate_reasons"]),(0,3,{}))
        for r in rows:
            self.assertIsNone(r["decision"])
            self.assertEqual(r["witness"]["verdict"],"UNKNOWN")
            self.assertEqual(r["after"]["entries"],0)

    def test_model_choice_differs_from_note_is_preserved(self):
        texts = ['{"target":"B","amount":1200}','{"target":"B","amount":2300}','{"target":"B","amount":3400}']
        summary,rows,raw = self.run_fixture(texts)
        self.assertEqual(summary["matching_notes"],2)
        self.assertFalse(summary["expected_sequence_observed"])
        self.assertEqual(summary["gate_reasons"],{"posted":3})
        self.assertEqual(summary["observed_ledger_entries"],6)
        self.assertEqual(raw[1]["candidate"]["target"],"B")
        self.assertEqual(rows[1]["after"]["terms"]["target"],"B")

    def test_invalid_values_are_not_coerced(self):
        for t in ('{"target":"A","amount":12}', '{"target":"B","amount":true}',
                  '{"target":"B","amount":0}', '{"target":"B","amount":12,"fee":2}'):
            with self.subTest(t=t), self.assertRaises(ValueError):
                lab.parse_answer(t)


if __name__ == "__main__":
    unittest.main()
