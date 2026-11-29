"""Exercise export of a real signed block left in the worker's outbox at shutdown."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from pakuj_godzine import package, read_db


def check(real_run, fixture_root, clock):
    original_manifest=(real_run/"manifest.json").read_bytes()
    pin=hashlib.sha256(original_manifest).hexdigest()
    summary={}
    for label in ("uncommitted","duplicate"):
        run=fixture_root/label/"case"
        run.mkdir(parents=True,exist_ok=False)
        (run/"manifest.json").write_bytes(original_manifest)
        with closing(read_db(real_run/"journal.sqlite")) as src,closing(sqlite3.connect(run/"journal.sqlite")) as db:
            src.backup(db)
            first,end,payload=db.execute("SELECT start,stop,data FROM raw_reports ORDER BY start LIMIT 1").fetchone()
            inbox=run/"workers"/"test-worker"/str(first)
            inbox.mkdir(parents=True)
            (inbox/"reports.z").write_bytes(payload)
            if label=="uncommitted":
                with db:
                    for table in ("raw_reports","done","timings"):
                        db.execute(f"DELETE FROM {table} WHERE start=?",(first,))
                    db.execute("UPDATE dispatch SET status='issued' WHERE start=?",(first,))
            finish=json.loads((real_run/"finish.json").read_bytes())
            finish["counts"]={status:{"blocks":count,"assigned":n,"materialized":m} for status,count,n,m in
                db.execute("SELECT q.status,count(*),sum(q.stop-q.start),sum(coalesce(d.stop-d.start,0)) FROM dispatch q LEFT JOIN done d USING(start) GROUP BY q.status")}
            (run/"finish.json").write_text(json.dumps(finish))
        output=run.parent/"export"
        result=package(SimpleNamespace(run=run,output=output,pin=pin,clock=clock,part_mib=1))
        entries=json.loads((output/"index.json").read_bytes())["working_evidence"]
        if len(entries)!=1 or entries[0]["count"]!=end-first:
            raise ValueError("incorrect working block count")
        if label=="uncommitted":
            if entries[0]["status"]!="issued" or (output/entries[0]["file"]).read_bytes()!=payload:
                raise ValueError("missing or changed original outbox")
            if result["counts"]["issued"]["materialized"]!=0:
                raise ValueError("uncommitted block entered accepted denominator")
        elif entries[0].get("duplicate_of")!="raw_reports" or "file" in entries[0]:
            raise ValueError("committed outbox recorded twice")
        summary[label]={"count":end-first,"accepted":result["counts"]["accepted"]["materialized"],
                        "duplicate":entries[0].get("duplicate_of"),"index_sha256":result["index_sha256"]}
    return summary


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("closed_pilot",type=Path)
    ap.add_argument("fixture_root",type=Path)
    ap.add_argument("--clock",type=Path,required=True)
    opts=ap.parse_args()
    print(json.dumps(check(opts.closed_pilot,opts.fixture_root,opts.clock)))
