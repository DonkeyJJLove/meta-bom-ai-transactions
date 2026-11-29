"""Materialize local release sets after the hourly workers drain; never send them off-host."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import time
from types import SimpleNamespace

from pakuj_godzine import package, save
from odtworz_godzine import restore


def now():
    return datetime.now(timezone.utc)


def run(root):
    clock = root/"okno.json"
    deadline = datetime.fromisoformat(json.loads(clock.read_bytes())["end_utc"]).timestamp()
    while time.time()<deadline:
        time.sleep(min(30,deadline-time.time()))
    pins = root/"piny-wydania"
    release = root/"wydanie"
    release.mkdir(exist_ok=True)
    results=[]
    parts_bytes=0
    end=deadline+300
    for record in sorted(pins.glob("*.json")):
        spec=json.loads(record.read_bytes())
        name=spec["directory"]
        if not re.fullmatch(r"run-m7-[a-z0-9-]+",name) or record.stem!=name:
            raise ValueError("invalid run registration")
        folder=root/name
        while not (folder/"finish.json").is_file() and time.time()<end:
            time.sleep(1)
        if not (folder/"finish.json").is_file():
            raise RuntimeError(f"{name} still open; preserve its journal and retry after it drains")
        target=release/name
        summary=package(SimpleNamespace(run=folder,output=target,clock=clock,pin=spec["manifest_sha256"],part_mib=256))
        verified=restore(target,summary["index_sha256"])
        idx=json.loads((target/"index.json").read_bytes())
        parts_bytes+=idx["sqlite_image_bytes"]
        results.append({"directory":name,"manifest_sha256":spec["manifest_sha256"],"index_sha256":summary["index_sha256"],
                        "journal_sha256":idx["sqlite_image_sha256"],"archive_bytes":idx["sqlite_image_bytes"],
                        "parts":len(idx["parts"]),"working_evidence":idx["working_evidence"],
                        "accepted_and_other_states":idx["counts"],"verified":verified})
    found=set()
    for manifest in root.glob("run-m7-*/manifest.json"):
        if json.loads(manifest.read_bytes()).get("schema")=="full-m7-hour/1":
            found.add(manifest.parent.name)
    if not results or found != {r["directory"] for r in results}:
        raise ValueError("hourly production run missing from the independently retained manifest registry")
    body={"format":"moon-hourly-release-set/1","clock_sha256":hashlib.sha256(clock.read_bytes()).hexdigest(),
          "window":json.loads(clock.read_bytes()),"total_sqlite_bytes":parts_bytes,"runs":results}
    data=(json.dumps(body,indent=2,sort_keys=True)+"\n").encode()
    save(release/"index-wszystkich-stanowisk.json",data)
    return {"utc":now().isoformat(),"runs":len(results),"source_database_bytes":parts_bytes,
            "index_sha256":hashlib.sha256(data).hexdigest()}

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root",type=Path)
    args=ap.parse_args()
    print(json.dumps(run(args.root.resolve(strict=True))))
