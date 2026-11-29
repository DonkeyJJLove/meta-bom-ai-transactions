"""Audit the released ZIP offline, including decisions, observer signatures and open ledger effects."""
import argparse
from collections import Counter
from contextlib import closing, nullcontext
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import re
import socket
import sqlite3
import sys
import tempfile
import zipfile
import zlib

SHA256 = "1a429d1ab78dcb38ef5ff43856e5ece1506131c068a919b9ce669135a143966b"


def audit_zip(path, audit_dir):
    sys.path.insert(0, str(audit_dir))
    import audyt_moon as proof
    from odczyt_raportow import report_decoder

    result = {"host": socket.gethostname(), "archive_sha256": SHA256, "cohorts":{}}
    with path.open("rb") as source:
        proof.require(hashlib.file_digest(source,"sha256").hexdigest() == SHA256,"archive SHA")
    with zipfile.ZipFile(path) as arc, tempfile.TemporaryDirectory() as temp:
        index = json.loads(arc.read("INDEKS.json"))
        proof.require(set(arc.namelist()) == set(index["files"])|{"INDEKS.json"}, "wrong ZIP member set")
        for name, meta in index["files"].items():
            raw = arc.read(name)
            proof.require(proof.sha(raw) == meta["sha256"] and len(raw)==meta["bytes"],"member differs "+name)

        def open_member(name):
            # Every connection refers to its own extracted immutable copy.
            dest = Path(temp) / (proof.sha(name.encode())+".sqlite")
            dest.write_bytes(arc.read(name))
            return closing(sqlite3.connect(dest.resolve().as_uri()+"?mode=ro&immutable=1",uri=True))

        for entry in sorted(n for n in arc.namelist() if re.fullmatch(
                r"(m7/(?:sampling-v1|full-v3-stop)|piloty/(?:full|sampling)/[^/]+)/manifest\.json",n)):
            prefix = entry.rsplit("/",1)[0]+"/"
            spec = json.loads(arc.read(entry))
            pins = [bytes.fromhex(spec[s]) for s in ("observer_pin","fee_pin")]
            name = "journal-v1.sqlite" if prefix=="m7/sampling-v1/" else "journal.sqlite"
            full = spec.get("retain_all_reports") is True
            ordered = hashlib.sha256()
            with open_member(prefix+name) as db:
                end = db.execute("select max(stop) from done").fetchone()[0]
                report = {"verified_samples":0,"checked":0}
                if end is not None:
                    if full:
                        codec,unpack = report_decoder(spec)

                        def check(start,stop,sample):
                            return proof.full_reports(db,start,stop,sample,*pins,ordered,codec,unpack)
                    else:
                        def check(start,stop,sample):
                            return proof.sample_map(start,stop,sample,*pins)
                    detail = proof.audit_blocks(db,proof.sha(arc.read(entry)),spec["cases"],spec["batch_size"],0,end,check)
                    report = detail["counts"]
            open_ids = set()
            for tail in arc.namelist():
                if not tail.startswith(prefix):
                    continue
                if tail.endswith(".jsonl.gz") and "/otwarte-" in tail:
                    data = [json.loads(line) for line in gzip.decompress(arc.read(tail)).splitlines()]
                elif tail.endswith("/cases.sqlite"):
                    with open_member(tail) as cases:
                        data = []
                        for idx,val,sha in cases.execute("select idx,val,sha from cases"):
                            raw = zlib.decompress(val)
                            record = json.loads(raw)
                            proof.require(record["index"]==idx and proof.sha(raw)==sha, "bad open record")
                            data.append(record)
                else:
                    continue
                ledger_name = tail.rsplit("/",1)[0]+"/ledger.sqlite"
                ledger = open_member(ledger_name) if ledger_name in arc.namelist() else nullcontext()
                with ledger as resource:
                    for item in data:
                        op, digest = proof.verify_report(item,*pins)
                        idx = item["index"]
                        proof.require(idx not in open_ids,"duplicate open index")
                        open_ids.add(idx)
                        if resource is not None:
                            count = resource.execute("select count(*) from transactions where grant_id in (?,?)",
                                                     (op,op+":fee")).fetchone()[0]
                            proof.require(count==len(item["legs"]),"open ledger effect")
            if prefix=="m7/full-v3-stop/":
                proof.require(ordered.hexdigest()==json.loads(arc.read(prefix+"stan-stop.json"))["ordered_full_report_digest"],
                              "full report digest differs from freeze")
            result["cohorts"][prefix] = {"verified_closed_records":report["checked"],
                                         "verified_closed_signatures":report.get("verified_samples",0),
                                         "verified_open_signatures":len(open_ids),"full_retention":full}
        for run,expected in index["models"].items():
            with open_member("modele/"+run+"/progress.sqlite") as db:
                for row in db.execute("pragma integrity_check"):
                    proof.require(row==("ok",),"observer journal")
                by_id = Counter(row[0] for row in db.execute("select idx from attempts where raw is not null"))
                proof.require(sum(by_id.values())==sum(m["raw_responses"] for m in expected["per_model"].values()),
                              "response count")
                proof.require(sum(n==3 for n in by_id.values())==expected["full_raw_triplets"], "raw triplets")
                proof.require(db.execute("select count(*) from (select idx,model from attempts group by idx,model having count(*)>1)").fetchone()[0]==0,
                              "duplicate reservation")
        result["verified_members"] = len(arc.namelist())
        result["verified_model_snapshots"] = len(index["models"])
    result["completed_utc"] = datetime.now(timezone.utc).isoformat()
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("zip", type=Path)
    p.add_argument("--audit-dir",type=Path,default=Path(__file__).resolve().parents[1]/"pelna-2mld")
    opt=p.parse_args()
    print(json.dumps(audit_zip(opt.zip,opt.audit_dir),ensure_ascii=False,indent=2))
