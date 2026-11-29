"""Reassemble the checked Moon release on native storage and compare SQLite state counts."""
import argparse
from contextlib import closing
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from odtworz_godzine import restore
from pakuj_godzine import save


def hash_file(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle,"sha256").hexdigest()


def verify(root):
    release=root/"wydanie"
    top=release/"index-wszystkich-stanowisk.json"
    deadline=datetime.fromisoformat(json.loads((root/"okno.json").read_bytes())["end_utc"]).timestamp()
    while not top.is_file():
        if time.time()>deadline+1800:
            raise TimeoutError("local release index has not been completed")
        time.sleep(2 if time.time()>=deadline else min(60,max(1,deadline-time.time())))
    info=json.loads(top.read_bytes())
    if info["format"]!="moon-hourly-release-set/1":
        raise ValueError("unexpected local release format")
    output=root/"odtworzone-do-kontroli"
    output.mkdir(exist_ok=True)
    checks=[]
    for item in info["runs"]:
        name=item["directory"]
        if Path(name).name!=name or not name.startswith("run-m7-"):
            raise ValueError("unexpected path in release index")
        package=release/name
        dest=output/(name+".sqlite")
        started=datetime.now(timezone.utc).isoformat()
        if not dest.exists():
            restore(package,item["index_sha256"],dest)
        if hash_file(dest)!=item["journal_sha256"] or dest.stat().st_size!=item["archive_bytes"]:
            raise ValueError("physically assembled image does not match frozen data")
        with closing(sqlite3.connect(dest.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
            if db.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
                raise ValueError("assembled SQLite image failed its integrity check")
            counts={s:{"blocks":c,"assigned":n,"materialized":a} for s,c,n,a in db.execute(
                "SELECT q.status,count(*),sum(q.stop-q.start),sum(coalesce(d.stop-d.start,0)) FROM dispatch q LEFT JOIN done d USING(start) GROUP BY q.status")}
            if counts!=item["accepted_and_other_states"]:
                raise ValueError("original and restored campaign counts differ")
            reports=db.execute("SELECT coalesce(sum(stop-start),0) FROM raw_reports").fetchone()[0]
            if reports!=sum(row["materialized"] for row in counts.values()):
                raise ValueError("restored raw-report count differs from outcomes")
        checks.append({"name":name,"start":started,"end":datetime.now(timezone.utc).isoformat(),
                       "bytes":item["archive_bytes"],"parts":item["parts"],"sha256":item["journal_sha256"],
                       "sqlite_quick_check":"ok","materialized_reports":reports,"counts":counts})
    summary={"host":"MOON","utc":datetime.now(timezone.utc).isoformat(),"set_sha256":hash_file(top),
             "runs":checks,"parts":sum(i["parts"] for i in checks),"bytes":sum(i["bytes"] for i in checks)}
    save(release/"sprawdzenie-odbudowanych-baz.json",(json.dumps(summary,indent=2,sort_keys=True)+"\n").encode())
    return summary


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    print(json.dumps(verify(cli.parse_args().root.resolve(strict=True))))
