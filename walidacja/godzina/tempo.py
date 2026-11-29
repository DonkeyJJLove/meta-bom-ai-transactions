"""Rozliczenie przepustowości na podstawie czasu trwałego zapisu każdego bloku."""
import argparse
from contextlib import closing
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3


def read(path):
    manifest = (path/"manifest.json").read_bytes()
    spec = json.loads(manifest)
    if spec["hostname"].upper() != "MOON" or spec["schema"] != "full-m7-hour/1":
        raise ValueError("spodziewano się godzinnej kampanii Moon")
    if not (path/"finish.json").is_file():
        raise ValueError("przebieg nadal trwa")
    plan = hashlib.sha256(manifest).hexdigest()
    if json.loads((path/"finish.json").read_bytes())["plan"] != plan:
        raise ValueError("niespójne zamknięcie")
    by_minute = [0]*60
    lo, hi = None, None
    uri = (path/"journal.sqlite").resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri,uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        expected = db.execute("SELECT count(*) FROM dispatch WHERE status='accepted'").fetchone()[0]
        seen = 0
        for start,stop,first,commit,pin in db.execute(
                "SELECT x.start,x.stop,t.first_ns,t.commit_ns,x.plan FROM done x JOIN dispatch d USING(start) "
                "JOIN timings t USING(start) WHERE d.status='accepted'"):
            if pin != plan or not spec["start_ns"]<=first<=commit<spec["deadline_ns"] or stop<=start:
                raise ValueError("blok poza oknem lub wersją badania")
            minute = (commit-spec["start_ns"])//60_000_000_000
            by_minute[minute] += stop-start
            lo = first if lo is None else min(lo,first)
            hi = commit if hi is None else max(hi,commit)
            seen += 1
        if expected != seen:
            raise ValueError("brak danych dla przyjętego bloku")
    active_s = (hi-lo)/1e9 if lo is not None else 0
    n = sum(by_minute)
    return dict(name=path.name,station=spec["station"],workers=spec["workers"],manifest_sha256=plan,
                accepted=n,accepted_blocks=seen,seconds_first_start_to_last_commit=active_s,
                per_second_in_active_span=n/active_s if active_s else None,per_second_in_hour=n/3600,
                clock=spec["clock"],by_minute=by_minute)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("runs",type=Path,nargs="+")
    args=parser.parse_args()
    runs=[read(path) for path in args.runs]
    if len({r["manifest_sha256"] for r in runs})!=len(runs) or any(r["clock"]!=runs[0]["clock"] for r in runs):
        raise ValueError("nieporównywalne okna lub powtórzona seria")
    args.out.mkdir(parents=True,exist_ok=False)
    with (args.out/"tempo.csv").open("x",newline="",encoding="utf-8") as f:
        writer=csv.writer(f)
        writer.writerow(["minute_from_station_window_start"]+[r["name"] for r in runs])
        for i in range(60):
            writer.writerow([i]+[r["by_minute"][i] for r in runs])
    output=dict(utc=datetime.now(timezone.utc).isoformat(),unit="separately committed cases per minute",
                observation="monotonic timestamp after each results block commits",runs=runs)
    with (args.out/"tempo.json").open("x",encoding="utf-8") as f:
        json.dump(output,f,indent=2,ensure_ascii=False)
    print([(r["name"],r["accepted"],r["per_second_in_hour"]) for r in runs])
