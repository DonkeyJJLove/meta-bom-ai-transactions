"""Measure a pinned codec against existing full-retention SQLite blocks, read-only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import sqlite3
import struct
import subprocess
import sys
from datetime import datetime, timezone
from time import perf_counter
import zlib

RECORD = struct.Struct("<QBI16sBBBBB32s")
CODEC = Path(__file__).with_name("kodek.py")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def run(dbfile, root):
    root.mkdir(exist_ok=False)
    start_time = datetime.now(timezone.utc).isoformat()
    raw_sha = hashlib.sha256()
    encoded_sha = hashlib.sha256()
    summary = dict(hostname=socket.gethostname(), platform=platform.platform(), python=platform.python_version(),
                   started_at=start_time, source_db=str(dbfile.resolve()), codec_sha256=sha(CODEC.read_bytes()),
                   audit_sha256=sha(Path(__file__).read_bytes()), blocks=[])
    totals = dict(cases=0, canonical_bytes=0, original_zlib_bytes=0, archive_bytes=0, fallback=0,
                  encode_seconds=0, decode_seconds=0, checked_per_case_sha=0)
    with sqlite3.connect(dbfile.resolve().as_uri()+"?mode=ro", uri=True) as db:
        db.execute("PRAGMA query_only=ON")
        rows = db.execute("SELECT a.start, a.stop, a.sha, a.codec, a.data, d.sha, d.records, d.plan "
                          "FROM raw_reports a JOIN done d ON d.start=a.start AND d.stop=a.stop ORDER BY a.start")
        for first,last,raw_hash,codec,old,compact_hash,summary_records,plan in rows:
            if codec != "jsonl-zlib9" or first != totals["cases"]:
                raise ValueError("unsupported codec or noncontiguous pilot")
            raw, compact = zlib.decompress(old), zlib.decompress(summary_records)
            if sha(raw) != raw_hash or sha(compact) != compact_hash:
                raise ValueError("source commitment differs")
            src, archived, decoded = (root/f"{first:010}-{suffix}" for suffix in ("source.jsonl","archive.rpc","restored.jsonl"))
            src.write_bytes(raw)
            before = perf_counter()
            res=subprocess.run([sys.executable, str(CODEC), "pack", str(src), str(archived)],
                               capture_output=True, text=True, check=True)
            enc_s = perf_counter()-before
            stats=json.loads(res.stdout)
            before = perf_counter()
            subprocess.run([sys.executable, str(CODEC), "unpack", str(archived), str(decoded)],check=True)
            dec_s = perf_counter()-before
            restored=decoded.read_bytes()
            if restored != raw or len(restored.splitlines()) != last-first or len(compact) != (last-first)*RECORD.size:
                raise ValueError("reconstructed bytes, length or record count differ")
            for offset, (line, record) in enumerate(zip(restored.splitlines(), RECORD.iter_unpack(compact),strict=True)):
                if record[0] != first+offset or hashlib.sha256(line).digest() != record[-1]:
                    raise ValueError("restored line differs from independently stored case commitment")
            blob=archived.read_bytes()
            raw_sha.update(restored)
            encoded_sha.update(blob)
            summary["blocks"].append(dict(first=first,last_exclusive=last,manifest_sha256=plan,
                                          canonical_sha256=raw_hash,compact_sha256=compact_hash,
                                          archive_sha256=sha(blob),raw_bytes=len(raw),original_zlib_bytes=len(old),
                                          archive_bytes=len(blob),fallback=stats["fallback"],
                                          literal_packed_bytes=stats["literal_zlib"],
                                          structural_dictionary_bytes=stats["schema_lzma"],
                                          container_bytes=stats["container"],encode_s=enc_s,decode_s=dec_s))
            for k,v in dict(cases=last-first,canonical_bytes=len(raw),original_zlib_bytes=len(old),
                            archive_bytes=len(blob),fallback=stats["fallback"],encode_seconds=enc_s,
                            decode_seconds=dec_s,checked_per_case_sha=last-first).items():
                totals[k] += v
    if not totals["cases"]:
        raise ValueError("empty measurement")
    summary.update(totals=totals,canonical_sha256=raw_sha.hexdigest(),archives_concat_sha256=encoded_sha.hexdigest(),
                   bytes_per_case=totals["archive_bytes"]/totals["cases"],
                   completed_at=datetime.now(timezone.utc).isoformat())
    (root/"result.json").write_text(json.dumps(summary,indent=2)+"\n",encoding="utf8")
    print(json.dumps(summary))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("database",type=Path)
    cli.add_argument("private_output",type=Path)
    args=cli.parse_args()
    run(args.database,args.private_output)
