"""Export every retained result from a stopped full-m7-lab/1 campaign."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import zlib

REPORT_FIELDS = {"index", "profile", "amount", "approved", "decision", "challenge",
                 "evidence", "witness", "fee_policy", "legs", "balances"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_db(path):
    con = sqlite3.connect(path.resolve(strict=True).as_uri() + "?mode=ro", uri=True)
    con.execute("PRAGMA query_only=ON")
    return con


def digest_file(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def export(directory, destination, expected_pin):
    manifest = (directory / "manifest.json").read_bytes()
    plan = json.loads(manifest)
    if sha(manifest) != expected_pin or plan["schema"] != "full-m7-lab/1":
        raise ValueError("unexpected campaign identity or format")
    if not (directory / "STOP").is_file():
        raise ValueError("stop this cohort and wait for process exit before export")
    destination.mkdir(parents=True, exist_ok=False)
    (destination / "manifest.json").write_bytes(manifest)
    archive = destination / "journal-v1.sqlite"
    with closing(read_db(directory / "journal.sqlite")) as source:
        tables = {x[0] for x in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables != {"done", "progress", "attempts"}:
            raise ValueError("unexpected publication journal tables")
        attempts = dict(source.execute("SELECT status,COUNT(*) FROM attempts GROUP BY status"))
        if attempts.get("running", 0):
            raise ValueError("main checkpoint still contains a running attempt")
        with closing(sqlite3.connect(archive)) as copy:
            source.backup(copy)
    with closing(read_db(archive)) as frozen:
        if frozen.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("inconsistent exported journal")
        ranges = list(frozen.execute("SELECT start,stop FROM done ORDER BY start"))
        if any(left[1] > right[0] for left, right in zip(ranges, ranges[1:])):
            raise ValueError("overlapping completed ranges")
        if any(pin != expected_pin for (pin,) in frozen.execute("SELECT DISTINCT plan FROM done")):
            raise ValueError("mixed campaign pins")
        progress = list(frozen.execute("SELECT lane,cursor,completed FROM progress ORDER BY lane"))
        if sum(stop - start for start, stop in ranges) != sum(row[2] for row in progress):
            raise ValueError("journal accounting disagrees with lane totals")
    open_blocks = []
    for lane, cursor, _ in progress:
        folder = directory / "lanes" / str(lane)
        for active in sorted(folder.glob("active-*")):
            first = int(active.name.split("-")[1])
            if first != cursor:
                raise ValueError("unexpected working ledger position")
            last = min(first + plan["batch_size"], plan["cases"])
            report_file = destination / f"otwarte-{lane}-{first}.jsonl.gz"
            seen = []
            with closing(read_db(active / "cases.sqlite")) as db:
                if db.execute("SELECT * FROM info").fetchall() != [(expected_pin, first, last)]:
                    raise ValueError("working ledger identity")
                with report_file.open("xb") as f, gzip.GzipFile(fileobj=f, filename="", mode="wb", mtime=0) as gz:
                    for i, packed, expected_sha in db.execute("SELECT idx,val,sha FROM cases ORDER BY idx"):
                        raw = zlib.decompress(packed)
                        report = json.loads(raw)
                        if (sha(raw) != expected_sha or set(report) != REPORT_FIELDS or
                                i != first + len(seen) or i >= last or report["index"] != i or b"\n" in raw):
                            raise ValueError("inconsistent working report")
                        gz.write(raw + b"\n")
                        seen.append(i)
            open_blocks.append(dict(lane=lane, start=first, limit=last, saved=len(seen),
                                    file=report_file.name, sha256=digest_file(report_file)))
    counts = Counter()
    for block in open_blocks:
        counts["full_reports_outside_committed_blocks"] += block["saved"]
    merged = []
    for start, stop in ranges:
        if merged and merged[-1][1] == start:
            merged[-1][1] = stop
        else:
            merged.append([start, stop])
    result = dict(host=plan["environment"]["hostname"], utc=datetime.now(timezone.utc).isoformat(),
                  manifest_sha256=expected_pin, journal_sha256=digest_file(archive),
                  committed=sum(r[2] for r in progress), committed_blocks=len(ranges),
                  committed_ranges=merged, attempts=attempts, working_blocks=open_blocks,
                  counts=dict(counts))
    with (destination / "index.json").open("x", encoding="utf8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--manifest-pin", required=True)
    args = parser.parse_args()
    print(json.dumps(export(args.directory, args.destination, args.manifest_pin)))
