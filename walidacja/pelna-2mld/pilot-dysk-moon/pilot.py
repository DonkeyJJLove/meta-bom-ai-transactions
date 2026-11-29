"""Four matched on-disk M7 variants. No changes to the measured production modules."""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
import ctypes
import hashlib
import json
import os
import platform
import shutil
import sqlite3
import statistics
import sys
import time

from fastapi.testclient import TestClient
from transakcje import auth, observer, witness_v2
from transakcje import kampania_pelna as run
from transakcje.engine import Engine, _load_key


def utc():
    return datetime.now(timezone.utc).isoformat()


def check_disk(folder):
    if shutil.disk_usage(folder).free < 12 * 2 ** 30 + 16 * 2 ** 20:
        raise OSError("disk_floor")


class SingleWriterEngine(Engine):
    """Single thread, one ledger, dedicated writer handle, one native commit per stage."""
    def __init__(self, path, key):
        super().__init__(path, key)
        self.writer = self._connect()
        if self.writer.execute("PRAGMA synchronous").fetchone()[0] != 2:
            self.writer.close()
            raise RuntimeError("expected native synchronous FULL")

    @contextmanager
    def _write(self):
        con = self.writer
        if con.in_transaction:
            raise RuntimeError("writer handle already in a transaction")
        with con:
            con.execute("BEGIN IMMEDIATE")
            yield con

    def close(self):
        if self.writer.in_transaction:
            self.writer.rollback()
            self.writer.close()
            raise RuntimeError("writer leaked transaction")
        self.writer.close()


def regress(folder, owner):
    path = folder / "regression.sqlite"
    engine = SingleWriterEngine(path, owner)
    try:
        with closing(run.db_open(path, read=True)) as read:
            read.execute("PRAGMA query_only=ON")
            engine.init_org("trial", 123)
            stmt = "SELECT epoch FROM tx_orgs WHERE org='trial'"
            assert read.execute(stmt).fetchone()[0] == 1
            try:
                with engine._write() as db:
                    db.execute("UPDATE tx_orgs SET epoch=999 WHERE org='trial'")
                    assert read.execute(stmt).fetchone()[0] == 1
                    raise ArithmeticError("exercise rollback")
            except ArithmeticError:
                pass
            assert not engine.writer.in_transaction
            assert read.execute(stmt).fetchone()[0] == 1
            with engine._write() as db:
                db.execute("UPDATE tx_orgs SET epoch=456 WHERE org='trial'")
            assert read.execute(stmt).fetchone()[0] == 456
            try:
                read.execute("UPDATE tx_orgs SET epoch=123")
            except sqlite3.OperationalError as exc:
                assert exc.sqlite_errorcode == sqlite3.SQLITE_READONLY
            else:
                raise AssertionError("reader could write")
    finally:
        engine.close()
    with closing(run.db_open(path, read=True)) as read:
        assert read.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert read.execute(stmt).fetchone()[0] == 456


def conditions(con):
    return {
        "journal": con.execute("PRAGMA journal_mode").fetchone()[0],
        "synchronous": con.execute("PRAGMA synchronous").fetchone()[0],
        "autocheckpoint": con.execute("PRAGMA wal_autocheckpoint").fetchone()[0]
    }


def one_arm(root, folder, mode, start, count, spec, input_hash, deadline):
    folder.mkdir()
    pooled = mode in ("writer", "both")
    anchor_auth = mode in ("auth_wal", "both")
    ledger = folder / "ledger.sqlite"
    acl = folder / "auth.sqlite"
    owner = root / "keys" / "owner"
    key = root / "keys" / "observer"
    fee = _load_key(root / "keys" / "fee")
    secret = observer.private_key(key)
    logfile = folder / "reports.jsonl"
    records = folder / "records.bin"
    decisions = Counter()
    signatures = set()
    case_ids = set()
    init = time.perf_counter()
    with ExitStack() as stack:
        engine = SingleWriterEngine(ledger, owner) if pooled else Engine(ledger, owner)
        if pooled:
            stack.callback(engine.close)
        if anchor_auth:
            anchor = stack.enter_context(closing(sqlite3.connect(acl)))
            if anchor.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise RuntimeError("authorization WAL unavailable")
            anchor.execute("PRAGMA query_only=ON")
            if anchor.in_transaction:
                raise RuntimeError("anchor must remain idle")
        app = observer.create_app(ledger, acl, key, Path(str(owner) + ".pub"))
        client = stack.enter_context(TestClient(app))
        reader = stack.enter_context(closing(run.db_open(ledger, read=True)))
        config = conditions(reader)
        if config["journal"] != "wal" or config["synchronous"] != 2:
            raise RuntimeError(f"unexpected durable ledger mode {config}")
        trigger_rows = reader.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' ORDER BY name").fetchall()
        trigger_hash = run.sha(run.canon(trigger_rows))
        setup_s = time.perf_counter() - init
        with logfile.open("xb") as out, records.open("xb") as compact:
            ts = time.perf_counter()
            for i in range(start, start + count):
                check_disk(root)
                if datetime.now(timezone.utc) >= deadline:
                    raise TimeoutError("operator deadline")
                result = run.run_case(i, engine, reader, client, acl, secret, fee, spec)
                record, _ = run.check(result)
                key_id = result["decision"]["id"]
                sig = result["evidence"]["proof"]["signature"]
                if key_id in case_ids or sig in signatures:
                    raise ValueError("reused case or signed envelope")
                case_ids.add(key_id)
                signatures.add(sig)
                decisions[result["decision"]["decision"]] += 1
                out.write(run.canon(result) + b"\n")
                compact.write(record)
                for file in (out, compact):
                    file.flush()
                    os.fsync(file.fileno())
            elapsed = time.perf_counter() - ts
        with closing(run.db_open(acl, read=True)) as role_read:
            acl_config = conditions(role_read)
        if acl_config["synchronous"] != 2 or acl_config["journal"] != ("wal" if anchor_auth else "delete"):
            raise RuntimeError(f"unexpected authorization storage {acl_config}")
    for path in (ledger, acl):
        with closing(run.db_open(path, read=True)) as readback:
            if readback.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("database integrity check failed")
    with closing(run.db_open(ledger, read=True)) as readback:
        n = readback.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        if n != count // 4:
            raise ValueError(f"wrong number of committed ledger legs: {n}")
    binary = records.read_bytes()
    with logfile.open("rb") as f:
        rechecked = 0
        for j, string in enumerate(f):
            result = json.loads(string)
            if result["index"] != start + j:
                raise ValueError("index mismatch")
            doc = result["evidence"]
            replay = witness_v2.cyclometer(doc, fee_policy=result["fee_policy"],
                policy_public_key=bytes.fromhex(spec["fee_pin"]), observer_public_key=bytes.fromhex(spec["observer_pin"]),
                expected_case=result["decision"]["id"], challenge=result["challenge"])
            record, _ = run.check(result)
            if replay != result["witness"] or binary[j*run.RECORD.size:(j+1)*run.RECORD.size] != record:
                raise ValueError("post-close re-verification differs")
            rechecked += 1
    if rechecked != count or len(binary) != count*run.RECORD.size:
        raise ValueError("incomplete retention")
    with logfile.open("rb") as reports:
        report_digest = hashlib.file_digest(reports, "sha256").hexdigest()
    return dict(directory=folder.name, mode=mode, begin=start, count=count, setup_s=setup_s,
                measured_s=elapsed, cases_per_s=count/elapsed, full_reverified=rechecked, decisions=decisions,
                ledger_legs=n, ledger=config, authorization=acl_config, input_sha256=input_hash,
                triggers_sha256=trigger_hash, reports_sha256=report_digest,
                records_sha256=run.sha(binary))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("frozen_manifest", type=Path)
    args = parser.parse_args()
    assert sys.platform == "win32" and platform.node().upper() == "MOON"
    assert not sys.flags.optimize
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.SetPriorityClass.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    if not k.SetPriorityClass(k.GetCurrentProcess(), 0x4000):
        raise ctypes.WinError(ctypes.get_last_error())
    folder = args.folder.resolve()
    if folder.drive.upper() != "E:":
        raise ValueError("fixed NVMe volume E required")
    folder.mkdir(exist_ok=False)
    check_disk(folder)
    deadline = datetime.fromisoformat("2026-11-29T14:43:04+00:00")
    if datetime.now(timezone.utc) >= deadline:
        raise TimeoutError("operator deadline")
    base = json.loads(args.frozen_manifest.read_bytes())
    spec = run.pins(folder)
    starts = [1_600_000_000 + i*32 for i in range(4)]
    sequences = [("baseline","writer","both","auth_wal"),("writer","auth_wal","baseline","both"),
                 ("auth_wal","both","writer","baseline"),("both","baseline","auth_wal","writer")]
    begin = utc()
    manifest = dict(start_utc=begin, hostname=platform.node(), hostname_source="platform.node",
                    platform=platform.platform(), priority_class="BELOW_NORMAL", drive="E:",
                    phases=sequences, starts=starts, cases_per_arm=32, source_pins=run.source_pins(),
                    frozen_manifest_sha256=run.sha(args.frozen_manifest.read_bytes()),
                    pilot_sha256=run.sha(Path(__file__).read_bytes()),
                    software={n:version(n) for n in ("fastapi", "cryptography","httpx")}, python=sys.version,
                    sqlite=sqlite3.sqlite_version, durable_reports=True, **spec)
    if base["input_manifest_sha256"] != run.sha((Path(base["input_dir"]).parent / "SHA256SUMS.txt").read_bytes()):
        raise ValueError("frozen input manifest mismatch")
    run.persist(folder/"pilot-manifest.json", run.canon(manifest))
    regress(folder, folder/"keys"/"owner")
    all_results = []
    for index, (start, modes) in enumerate(zip(starts, sequences)):
        src = run.input_block(base, start, start + 32)
        for mode in modes:
            name = f"round-{index+1}-{mode}"
            row = one_arm(folder, folder/name, mode, start, 32, spec, run.sha(src), deadline)
            all_results.append(row)
            run.persist(folder/(name+".json"),run.canon(row))
            print(name, row["cases_per_s"], flush=True)
    if len({r["triggers_sha256"] for r in all_results}) != 1:
        raise ValueError("SQL triggers differ among treatments")
    times = defaultdict(list)
    for r in all_results:
        times[r["mode"]].append(r["measured_s"])
    ratios = {k: [a/b for a,b in zip(times["baseline"], vals)] for k,vals in times.items()}
    summary = dict(start_utc=begin,end_utc=utc(), passed=True, count=len(all_results)*32,
                   matching_input_rows=128, decisions_per_mode={k:dict(sum((Counter(r["decisions"])
                       for r in all_results if r["mode"]==k),Counter())) for k in times},
                   total_cases_per_s={k:128/sum(v) for k,v in times.items()},
                   paired_speedup=ratios, median_paired_speedup={k:statistics.median(v) for k,v in ratios.items()},
                   cpu_note="1 below-normal worker during other Moon campaigns", report_archives=len(all_results),
                   checks=["sqlite_full","wal_ledger","real_HTTP_TestClient","isolated_observer","reopen_integrity",
                           "fresh_signed_reports","full_recheck","rollback_and_visibility","readonly_reader","unchanged_triggers"],
                   rows=all_results)
    run.persist(folder/"pilot-result.json", run.canon(summary))
    print(json.dumps({k:v for k,v in summary.items() if k!="rows"}))

if __name__=="__main__":
    main()
