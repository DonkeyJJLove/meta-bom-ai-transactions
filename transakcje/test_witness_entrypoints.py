"""Current default client and byte-identical historical experiment replay."""
import gzip
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from . import calibration, extended_calibration, large_model_eval, local_model_eval, witness, witness_v2
from .archive_v1 import witness as archived


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT/"walidacja"


class EntrypointTests(unittest.TestCase):
    def test_release_with_unanchored_fee_is_unknown_from_original_cli_and_import(self):
        folder = ROOT/"transakcje/badanie/B-wydanie"
        key = bytes.fromhex(json.loads((folder/"run.json").read_text())["observer_public_key_hex"])
        with gzip.open(folder/"cases.jsonl.gz","rt") as f:
            row = next(r for r in map(json.loads,f) if r["profile"]=="positive_fee")
        envelope = next(call["response"] for call in reversed(row["calls"])
                        if call["path"].endswith("/evidence") and call["status"]==200)
        self.assertEqual(archived.cyclometer(envelope)["verdict"],"CONFIRMED")
        self.assertIs(witness.cyclometer,witness_v2.cyclometer)
        self.assertEqual(witness.cyclometer(envelope)["reason"],"missing_observer_pin")
        self.assertEqual(witness.cyclometer(envelope,observer_public_key=key)["reason"],"independent_fee_policy_missing")
        with tempfile.TemporaryDirectory() as tmp:
            pub,packet=Path(tmp)/"key.pub",Path(tmp)/"evidence.jsonl"
            pub.write_bytes(key)
            packet.write_text(json.dumps(envelope)+"\n")
            result=subprocess.run([sys.executable,"-m","transakcje.witness","--input",str(packet),
                                   "--observer-pub",str(pub)],capture_output=True,text=True,check=True)
            self.assertEqual(json.loads(result.stdout)["verdict"],"UNKNOWN")

    def test_historical_source_names_and_contents(self):
        hashes = {"transakcje.extended_calibration":"2c9294280e158f6bbc03acf4cf7a10f833342b0d92a73c562d519f7abdd850e0",
                  "transakcje.witness":"b66d1fa6cf52bd216e73658b0d3f51f6bf09978f266a54c14e8f5e449389dd38"}
        for module in (extended_calibration,extended_calibration.witness):
            self.assertEqual(large_model_eval.version_hash(module),hashes[module.__name__])
        self.assertIs(extended_calibration.METHODS["cyclometer"],archived.cyclometer)

    def test_reproduces_frozen_42_252_1050_observations(self):
        cases = local_model_eval.selected_cases("paired")
        data = "".join(calibration.canon(row)+"\n" for row in cases).encode()
        self.assertEqual(len(cases),42)
        self.assertEqual(large_model_eval.sha(data),"8154f5e51ea53fa3e41abfb6125b7f63b26e2cec10d2bc9a87efe099dd2571bb")
        with tempfile.TemporaryDirectory() as tmp:
            small = DATA/"rozszerzone/kalibracja"
            conf = json.loads((small/"wyniki.json").read_text())
            regenerated = Path(tmp)/"252"
            extended_calibration.run(regenerated,conf["seed"],conf["per_scenario"])
            self.assertEqual(gzip.decompress((regenerated/"proby.jsonl.gz").read_bytes()),
                             gzip.decompress((small/"proby.jsonl.gz").read_bytes()))
            public,rows = large_model_eval.load_dataset(DATA/"duze-modele")
            self.assertEqual(len(rows),1050)
            fresh = large_model_eval.prepare(Path(tmp)/"1050")
            self.assertEqual((fresh["fixture_sha256"],fresh["case_ids"]),(public["fixture_sha256"],public["case_ids"]))


if __name__=="__main__":
    unittest.main()
