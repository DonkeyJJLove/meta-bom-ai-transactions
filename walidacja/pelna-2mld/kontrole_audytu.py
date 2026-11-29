"""Negative controls for the read-only result verifier, using a sealed Moon pilot."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform
import sqlite3
import zlib

from cryptography.exceptions import InvalidSignature
import audyt_moon as audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pilot", type=Path)
    parser.add_argument("--manifest-file-sha256", required=True)
    args = parser.parse_args()
    raw = (args.pilot / "manifest.json").read_bytes()
    plan = sha256(raw).hexdigest()
    if plan != args.manifest_file_sha256 or platform.node().lower() != "moon":
        raise ValueError("run on Moon with the sealed pilot manifest")
    spec = json.loads(raw)
    if spec["cases"] != 32:
        raise ValueError("negative controls require the dedicated 32-case pilot")
    pins = [bytes.fromhex(spec[key]) for key in ("observer_pin","fee_pin")]
    uri = (args.pilot / "journal.sqlite").resolve().as_uri() + "?mode=ro"
    findings = {}
    with closing(sqlite3.connect(uri,uri=True)) as original:
        for condition in ("unaltered", "gate_reason", "signed_effect", "sample_omitted", "input_hash", "wrong_observer"):
            with closing(sqlite3.connect(":memory:")) as trial:
                original.backup(trial)
                trust = pins.copy()
                records, samples = trial.execute("SELECT records,sample FROM done WHERE start=0").fetchone()
                if condition == "gate_reason":
                    records = bytearray(zlib.decompress(records))
                    first = list(audit.RECORD.unpack_from(records))
                    first[7] = 4
                    audit.RECORD.pack_into(records,0,*first)
                    trial.execute("UPDATE done SET records=?,sha=? WHERE start=0",(zlib.compress(records),audit.sha(records)))
                if condition in ("signed_effect","sample_omitted"):
                    samples = json.loads(zlib.decompress(samples))
                    if condition == "signed_effect":
                        samples[0]["evidence"]["receipt"]["entries"] += 1
                    else:
                        samples.pop()
                    trial.execute("UPDATE done SET sample=? WHERE start=0",(zlib.compress(audit.canonical(samples)),))
                if condition == "input_hash":
                    trial.execute("UPDATE done SET input_sha=? WHERE start=0", ("0"*64,))
                if condition == "wrong_observer":
                    trust[0] = bytes.fromhex(spec["approval_pin"])
                try:
                    outcome = audit.audit_blocks(trial,plan,32,spec["batch_size"],0,32,
                                  lambda a,b,s:audit.sample_map(a,b,s,*trust))
                except (ValueError,InvalidSignature) as error:
                    if condition == "unaltered":
                        raise
                    findings[condition] = {"rejected":True,"reason":str(error) or type(error).__name__}
                else:
                    if condition != "unaltered" or outcome["checked"] != 32 or outcome["uncompleted_in_range"]:
                        raise RuntimeError(f"unexpected acceptance or incomplete pilot: {condition}")
                    findings[condition] = {"accepted":True,"checked":outcome["checked"]}
    print(json.dumps({"utc":datetime.now(timezone.utc).isoformat(),"host":platform.node(),
          "pilot_manifest_sha256":plan,"verifier_sha256":audit.sha(Path(audit.__file__).read_bytes()),
          "controls":findings},ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
