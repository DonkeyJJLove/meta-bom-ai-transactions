"""Ile różnych indeksów i par (profil, kwota) pokrywają przyjęte bloki godzinne."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

PERIOD = 1_000_000
TOTAL = 2_000_000_000


def merge(ranges):
    result = []
    for a,b in sorted(ranges):
        if result and a <= result[-1][1]:
            result[-1][1] = max(b, result[-1][1])
        else:
            result.append([a,b])
    return result


def coverage(ranges):
    spans = merge(ranges)
    unique_indices = sum(b-a for a,b in spans)
    residues = []
    for a,b in spans:
        if b-a >= PERIOD:
            residues = [(0,PERIOD)]
            break
        start = a % PERIOD
        end = start + b-a
        residues.append((start,min(end,PERIOD)))
        if end > PERIOD:
            residues.append((0,end-PERIOD))
    # Kwota jest bijekcją reszt modulo milion, a profil zależy od reszty mod 16.
    pairs = sum(b-a for a,b in merge(residues))
    materialized = sum(b-a for a,b in ranges)
    return dict(accepted_rows=materialized,unique_indices=unique_indices,duplicate_indices=materialized-unique_indices,
                unique_profile_amount_pairs=pairs,possible_profile_amount_pairs=PERIOD,
                distinct_intervals=len(spans),first_index=spans[0][0] if spans else None,
                last_index=spans[-1][1]-1 if spans else None)


def inspect(root):
    data=(root/"manifest.json").read_bytes()
    spec=json.loads(data)
    digest=hashlib.sha256(data).hexdigest()
    if spec["schema"]!="full-m7-hour/1" or spec["hostname"].upper()!="MOON":
        raise ValueError("oczekiwano godzinnego przebiegu na Moon")
    dbpath=(root/"journal.sqlite").resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(dbpath,uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        rows=db.execute("""SELECT x.start,x.stop,x.plan,r.stop,t.first_ns,t.last_effect_ns,t.postcheck_ns,t.commit_ns
            FROM dispatch d JOIN done x USING(start) JOIN raw_reports r USING(start)
            JOIN timings t USING(start) WHERE d.status='accepted' ORDER BY x.start""")
        ranges=[]
        for a,b,pin,rb,first,effect,checked,committed in rows:
            if (not 0 <= a < b <= TOTAL or b!=rb or pin!=digest or
                not spec["start_ns"] <= first <= effect <= checked <= committed < spec["deadline_ns"]):
                raise ValueError("niespójny zamknięty blok")
            ranges.append((a,b))
        expected=db.execute("SELECT COUNT(*) FROM dispatch WHERE status='accepted'").fetchone()[0]
        if expected!=len(ranges) or coverage(ranges)["duplicate_indices"]:
            raise ValueError("brak dowodu lub nakładanie się bloków w przebiegu")
    return {"name":root.name,"station":spec["station"],"plan":digest,"workers":spec["workers"],
            "blocks":len(ranges),**coverage(ranges)},ranges


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("runs",type=Path,nargs="+")
    args=ap.parse_args()
    if len({p.resolve() for p in args.runs})!=len(args.runs):
        raise ValueError("ten sam przebieg podano kilkukrotnie")
    info,all_ranges=[],[]
    for path in args.runs:
        result,ranges=inspect(path)
        info.append(result)
        all_ranges.extend(ranges)
    output=dict(utc=datetime.now(timezone.utc).isoformat(),runs=info,across_listed_runs=coverage(all_ranges))
    with args.out.open("x",encoding="utf-8") as f:
        json.dump(output,f,ensure_ascii=False,indent=2)
    print(json.dumps(output,ensure_ascii=False))
