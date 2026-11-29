"""Read-only comparison of durable throughput during common complete minute buckets."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import statistics

MINUTE = 60_000_000_000


def durable_commits(root, external_pin, expected_station):
    body = (root / "manifest.json").read_bytes()
    if hashlib.sha256(body).hexdigest() != external_pin:
        raise ValueError("hour manifest differs from supplied external pin")
    m = json.loads(body)
    if m["station"] != expected_station or m["workers"] != 4 or m["batch_size"] != 32:
        raise ValueError("comparison requires two physical 4-worker stations with 32-case blocks")
    if not (root / "finish.json").is_file():
        raise ValueError("station is still running")
    finish = json.loads((root / "finish.json").read_bytes())
    counts = Counter()
    partial = Counter()
    with closing(sqlite3.connect((root/"journal.sqlite").resolve().as_uri()+"?mode=ro", uri=True)) as con:
        con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN")
        for idx, stop, plan, first, effect, checked, commit in con.execute(
            """SELECT x.start,x.stop,x.plan,t.first_ns,t.last_effect_ns,t.postcheck_ns,t.commit_ns
                 FROM done x JOIN dispatch d USING(start) JOIN timings t USING(start)
                WHERE d.status='accepted' ORDER BY t.commit_ns"""):
            size = stop - idx
            if plan != external_pin or not 1 <= size <= 32 or not (
                    m["start_ns"] <= first <= effect <= checked <= commit < m["deadline_ns"]):
                raise ValueError("invalid accepted dispatch")
            minute = (commit - m["start_ns"]) // MINUTE
            counts[minute] += size
            if size != 32:
                partial[minute] += 1
        if con.execute("SELECT count(*) FROM failures").fetchone()[0]:
            raise ValueError("a failed station requires separate analysis")
    if finish["counts"]["accepted"]["materialized"] != sum(counts.values()):
        raise ValueError("native aggregate disagrees with immutable minute recount")
    return m, counts, partial


def compare(reference, ref_pin, anchor, wal_pin):
    a, reference_counts, ref_partial = durable_commits(reference, ref_pin, "reference")
    b, anchor_counts, wal_partial = durable_commits(anchor, wal_pin, "wal-anchor")
    if a["clock"] != b["clock"]:
        raise ValueError("different experiment clocks")
    if set(a["source_pins"]) - set(b["source_pins"]) or any(
            b["source_pins"][s] != h for s,h in a["source_pins"].items()):
        raise ValueError("frozen reference code differs across stations")
    first = max(min(reference_counts),min(anchor_counts)) + 1
    stop = min(max(reference_counts),max(anchor_counts))
    rows = [dict(minute_from_window_start=m,reference=reference_counts[m],writer=anchor_counts[m])
            for m in range(first, stop)]
    if not rows or any(not x["reference"] or not x["writer"] for x in rows):
        raise ValueError("insufficient common coverage")
    if any(ref_partial[r["minute_from_window_start"]] or wal_partial[r["minute_from_window_start"]] for r in rows):
        raise ValueError("an uneven block needs a separate per-profile recount")
    duration = len(rows)*60
    total_ref = sum(r["reference"] for r in rows)
    total_wal = sum(r["writer"] for r in rows)
    return dict(at_utc=datetime.now(timezone.utc).isoformat(),reference_pin=ref_pin,writer_pin=wal_pin,
                clock=a["clock"],workers_each=4,block_size=32,common_full_seconds=duration,
                accepted_cases_in_common_minutes={"reference":total_ref,"writer":total_wal},
                common_cases_per_second={"reference":total_ref/duration,"writer":total_wal/duration},
                ratio=total_wal/total_ref,median_minute_ratio=statistics.median(
                    row["writer"]/row["reference"] for row in rows),per_complete_minute=rows,
                source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("writer", type=Path)
    parser.add_argument("--reference-pin", required=True)
    parser.add_argument("--writer-pin", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = compare(args.reference,args.reference_pin,args.writer,args.writer_pin)
    with args.out.open("x", encoding="utf8") as f:
        json.dump(report,f,indent=2)
        f.write("\n")
    print(json.dumps({k:v for k,v in report.items() if k != "per_complete_minute"}))
