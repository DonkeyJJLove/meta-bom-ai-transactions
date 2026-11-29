"""Package a closed hourly Moon ledger as exact byte ranges and verify every part."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zlib

TABLES = {"done", "raw_reports", "timings", "dispatch", "failures"}
FLOOR = 12 << 30
CHUNK = 8 << 20


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(path, content):
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError(f"Conflicting retained file {path.name}")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def read_db(path, immutable=False):
    uri = path.resolve(strict=True).as_uri() + "?mode=ro" + ("&immutable=1" if immutable else "")
    conn = sqlite3.connect(uri, uri=True, timeout=60)
    conn.execute("PRAGMA query_only=ON")
    return conn


def part_files(source, target, size):
    total = hashlib.sha256()
    parts = []
    with source.open("rb") as src:
        while src.tell() < source.stat().st_size:
            begin = src.tell()
            piece = target / f"journal-{len(parts):04d}.bin"
            block = hashlib.sha256()
            existed = piece.exists()
            temp = None
            try:
                if not existed:
                    if shutil.disk_usage(target).free < FLOOR + min(size,source.stat().st_size-begin):
                        raise OSError("disk floor before writing release part")
                    temp = tempfile.NamedTemporaryFile(dir=target, delete=False)
                while src.tell() - begin < size:
                    raw = src.read(min(CHUNK, size - (src.tell() - begin)))
                    if not raw:
                        break
                    total.update(raw)
                    block.update(raw)
                    if temp:
                        temp.write(raw)
                if temp:
                    temp.flush()
                    os.fsync(temp.fileno())
                    temp.close()
                    os.link(temp.name, piece)
            finally:
                if temp:
                    temp.close()
                    Path(temp.name).unlink(missing_ok=True)
            length = src.tell() - begin
            if piece.stat().st_size != length or digest(piece) != block.hexdigest():
                raise ValueError(f"Damaged release part {piece.name}")
            parts.append(dict(file=piece.name, offset=begin, length=length, sha256=block.hexdigest()))
    return total.hexdigest(), parts


def tails(run, target, db, plan, verifier):
    keep = []
    for folder in sorted((run/"workers").glob("*/*")):
        if not folder.is_dir() or not folder.name.isdecimal():
            continue
        start = int(folder.name)
        request = db.execute("SELECT stop,status FROM dispatch WHERE start=?", (start,)).fetchone()
        if not request:
            raise ValueError("unassigned working directory")
        committed = db.execute("SELECT stop,sha FROM raw_reports WHERE start=?", (start,)).fetchone()
        for nm in ("reports.z", "partial.z"):
            p = folder/nm
            if not p.is_file():
                continue
            packed = p.read_bytes()
            raw = zlib.decompress(packed)
            data_sha = hashlib.sha256(raw).hexdigest()
            lines = raw.splitlines()
            if len(lines) > request[0]-start:
                raise ValueError("working block exceeds assignment")
            if committed:
                if committed != (start+len(lines), data_sha):
                    raise ValueError("uncommitted and committed evidence disagree")
                keep.append(dict(start=start, count=len(lines), status=request[1], duplicate_of="raw_reports", sha256=data_sha))
                continue
            for i, line in enumerate(lines, start):
                report = json.loads(line)
                if report["index"] != i or verifier.canonical(report) != line:
                    raise ValueError("noncanonical working evidence")
                verifier.verify_report(report, bytes.fromhex(plan["observer_pin"]), bytes.fromhex(plan["fee_pin"]))
            out = target/f"tail-{start}-{nm}"
            save(out, packed)
            keep.append(dict(start=start, count=len(lines), status=request[1], file=out.name,
                             sha256=digest(out), uncompressed_sha256=data_sha))
        error = folder/"exception.json"
        if error.is_file():
            data = error.read_bytes()
            if b"mbtx_" in data or b"mbtx2_" in data or b"Bearer " in data:
                raise ValueError("failure includes sensitive material; original remains on Moon for review")
            if set(json.loads(data)) != {"index","error","report","traceback"}:
                raise ValueError("unrecognized failure format")
            out=target/f"failure-{start}.json"
            save(out,data)
            keep.append(dict(start=start,status="failure material",file=out.name,sha256=digest(out)))
    return keep


def package(args):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"pelna-2mld"))
    import audyt_moon as verifier
    run, target = args.run.resolve(strict=True), args.output.resolve()
    if target.is_relative_to(run) or run.is_relative_to(target):
        raise ValueError("export must use a distinct directory")
    target.mkdir(parents=True, exist_ok=True)
    manifest = (run/"manifest.json").read_bytes()
    plan = json.loads(manifest)
    if hashlib.sha256(manifest).hexdigest() != args.pin or plan["schema"] != "full-m7-hour/1":
        raise ValueError("wrong campaign identity")
    finish = (run/"finish.json").read_bytes()
    if json.loads(finish)["plan"] != args.pin:
        raise ValueError("unsealed campaign")
    clock = args.clock.read_bytes()
    if hashlib.sha256(clock).hexdigest() != plan["clock"]["file_sha256"]:
        raise ValueError("incorrect observation window")
    for name, data in (("manifest.json",manifest),("finish.json",finish),("clock.json",clock)):
        save(target/name,data)
    source = run/"journal.sqlite"
    wal = run/"journal.sqlite-wal"
    snapshot = None
    try:
        if wal.exists() and wal.stat().st_size:
            if shutil.disk_usage(target).free < FLOOR+source.stat().st_size+wal.stat().st_size:
                raise OSError("disk floor before closed-database snapshot")
            with tempfile.NamedTemporaryFile(dir=target,delete=False) as f:
                snapshot=Path(f.name)
            with closing(read_db(source)) as original, closing(sqlite3.connect(snapshot)) as copied:
                original.backup(copied)
            source=snapshot
        with closing(read_db(source,immutable=True)) as db:
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables!=TABLES or db.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
                raise ValueError("unexpected or damaged result database")
            counts = {status:dict(blocks=n,assigned=assigned,materialized=actual) for status,n,assigned,actual in
                      db.execute("SELECT d.status,count(*),sum(d.stop-d.start),sum(coalesce(x.stop-x.start,0)) FROM dispatch d LEFT JOIN done x USING(start) GROUP BY d.status")}
            if counts!=json.loads(finish)["counts"]:
                raise ValueError("sealed counts do not match journal")
            tail = tails(run,target,db,plan,verifier)
        overall, parts = part_files(source,target,args.part_mib<<20)
        index = dict(format="moon-hourly-release/1", run=run.name, manifest_sha256=args.pin,
                     clock_sha256=plan["clock"]["file_sha256"], finish_sha256=hashlib.sha256(finish).hexdigest(),
                     sqlite_image_sha256=overall, sqlite_image_bytes=source.stat().st_size,
                     sqlite_backup_used=snapshot is not None, counts=counts, parts=parts, working_evidence=tail)
        save(target/"index.json", (json.dumps(index,indent=2,sort_keys=True)+"\n").encode())
        return dict(utc=datetime.now(timezone.utc).isoformat(),run=run.name,parts=len(parts),
                    bytes=index["sqlite_image_bytes"],sha256=overall, index_sha256=digest(target/"index.json"),
                    counts=counts,working_entries=len(tail))
    finally:
        if snapshot:
            snapshot.unlink(missing_ok=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--clock", required=True, type=Path)
    p.add_argument("--pin", required=True)
    p.add_argument("--part-mib", type=int, default=256)
    args=p.parse_args()
    if not 1 <= args.part_mib <= 512:
        p.error("part-mib must be in 1..512")
    print(json.dumps(package(args)))
