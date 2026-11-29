"""Deadline-bound full M7 measurement on Moon. Each durable block has all signed reports."""
from __future__ import annotations

import argparse
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import struct
import sys
import time
import traceback
import uuid
import zlib

from fastapi.testclient import TestClient
from . import kampania_pelna as k
from .obserwator_lokalny import LocalEvidenceReader

REFERENCE_PIN = "ce9bfbcb64e0e7b10c2bd3cd3dc9d770efa7ba461ea0b4311886d4a76012d51b"
INPUT_PIN = "9252003c7d694e35e1efd454fac116d7aec879945ac01d6031bf2d664979d24f"
TEMPLATE = None
FULL_CODEC = "jsonl-zlib1"


class DirectResult:
    def __init__(self, evidence):
        self.evidence = evidence

    def raise_for_status(self):
        # The production endpoint raised an exception at call time on failure.
        pass

    def json(self):
        return self.evidence


class DirectClient:
    def __init__(self, app):
        self.reader = LocalEvidenceReader(app)

    def get(self, path, *, params, headers):
        prefix, op, endpoint = path.rsplit("/",2)
        if prefix != "/v1/cases" or endpoint != "evidence" or set(params) != {"challenge"}:
            raise ValueError("unexpected observation route")
        scheme, token = headers["Authorization"].split(" ",1)
        if scheme != "Bearer":
            raise ValueError("unexpected credential type")
        return DirectResult(self.reader.read(op,params["challenge"],token))


class TimedEngine(k.Engine):
    def execute(self, *args, **kwargs):
        result = super().execute(*args, **kwargs)
        self.effect_ns = time.perf_counter_ns()
        return result


@contextmanager
def ram_databases(ledger, credentials, error_dir):
    """Run the original SQL on independent connections to an isolated RAM store.

    Seed the exact schema and triggers from the disk-initialized M7 database.
    The redirect is local to a single process for the lifetime of a block.
    Every caller still opens a connection, starts transactions and enforces
    its own role and constraints. Read-only URI connections are query_only.
    """
    original = sqlite3.connect
    aliases = {}
    with ExitStack() as stack:
        anchors = {}
        for name,path in (("ledger",ledger),("credentials",credentials)):
            uri = "file:hour-" + uuid.uuid4().hex + "?mode=memory&cache=shared"
            anchor = stack.enter_context(closing(original(uri,uri=True)))
            anchors[name] = anchor
            base = path.resolve().as_uri()
            for key, ro in ((str(path),False),(base+"?mode=ro",True),(base+"?mode=rw",False)):
                aliases[key] = (uri,ro)
        with closing(original(ledger.resolve().as_uri()+"?mode=ro",uri=True)) as disk:
            disk.backup(anchors["ledger"])
        def connect(database, *args, **kwargs):
            mapping = aliases.get(os.fspath(database))
            if mapping is None:
                return original(database,*args,**kwargs)
            uri, readonly = mapping
            conn = original(uri,*args,**(kwargs|{"uri":True}))
            if readonly:
                conn.execute("PRAGMA query_only=ON")
            return conn
        sqlite3.connect = connect
        try:
            yield
        except BaseException:
            # Preserve the failed ledger and its exact production event history.
            # Credentials and private keys never enter a public result.
            with closing(original(error_dir/"failed-ledger.sqlite")) as copy:
                anchors["ledger"].backup(copy)
            raise
        finally:
            sqlite3.connect = original


def init_worker(root, manifest):
    global TEMPLATE
    root=Path(root)
    folder=root/"workers"/str(os.getpid())
    folder.mkdir(parents=True,exist_ok=False)
    ledger, creds=folder/"template.sqlite", folder/"credentials.sqlite"
    owner, alias = (root/"keys"/x for x in ("owner","observer"))
    engine=TimedEngine(ledger,owner)
    app=k.observer.create_app(ledger,creds,alias,Path(str(owner)+".pub"))
    direct=DirectClient(app)
    TEMPLATE=(root,manifest,folder,engine,creds,direct,k.observer.private_key(alias),k._load_key(root/"keys"/"fee"))


def execute_block(start,stop):
    root,spec,folder,engine,creds,direct,secret,fee = TEMPLATE
    work=folder/str(start)
    work.mkdir()
    deadline=spec["deadline_ns"]
    first_ns=time.perf_counter_ns()
    input_data=k.input_block(spec,start,stop)
    count=0
    records,raw=bytearray(),bytearray()
    latest_effect,latest_check=0,0
    current_report=None
    try:
        with ExitStack() as stack:
            if spec["station"] == "pooled":
                stack.enter_context(ram_databases(engine.db_path,creds,work))
                active_engine, client, auth_db=engine,direct,creds
            else:
                ledger,auth_db=work/"ledger.sqlite",work/"credentials.sqlite"
                owner,alias=(root/"keys"/x for x in ("owner","observer"))
                active_engine=TimedEngine(ledger,owner)
                client=stack.enter_context(TestClient(k.observer.create_app(ledger,auth_db,alias,Path(str(owner)+".pub"))))
            reader=stack.enter_context(closing(k.db_open(active_engine.db_path,read=True)))
            for i in range(start,stop):
                if time.perf_counter_ns() >= deadline or (root/"STOP").exists():
                    break
                current_report=k.run_case(i,active_engine,reader,client,auth_db,secret,fee,spec)
                latest_effect=active_engine.effect_ns
                record,_=k.check(current_report)
                line=k.canon(current_report)
                if hashlib.sha256(line).digest() != record[-32:]:
                    raise ValueError("archive differs from verified observation")
                raw.extend(line+b"\n")
                records.extend(record)
                count+=1
                current_report=None
                latest_check=time.perf_counter_ns()
        payload=zlib.compress(raw,1)
        if zlib.decompress(payload)!=raw:
            raise ValueError("failed report archive round-trip")
        # This material is preserved even if the coordinator dies in transit.
        k.persist(work/"reports.z",payload)
        return dict(start=start,stop=start+count,first_ns=first_ns,effect_ns=latest_effect,
                    checked_ns=latest_check,sha=k.sha(records),records=zlib.compress(records,1),
                    raw_sha=k.sha(raw),payload=payload,input_sha=k.sha(input_data[:13*count]),work=str(work))
    except BaseException as exc:
        k.persist(work/"exception.json",k.canon(dict(index=start+count,error=str(exc),report=current_report,
                                                      traceback=traceback.format_exc())))
        k.persist(work/"partial.z",zlib.compress(raw,1))
        raise


def walltime(value):
    stamp=datetime.fromisoformat(value.replace("Z","+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("expected aware UTC timestamp")
    return stamp.timestamp()


def initialize(root,args):
    clock=json.loads(args.clock.read_text(encoding="utf-8-sig"))
    end=clock.get("end_utc") or clock["deadline_utc"]
    begin=clock["start_utc"]
    seconds=walltime(end)-walltime(begin)
    if not 0 < seconds <= 3600.00001 or min(args.workers,args.batch_size,args.limit)<1 or args.offset<0:
        raise ValueError("invalid clock or workload")
    if args.offset+args.limit>k.DEFAULT_CASES:
        raise ValueError("requested input outside frozen corpus")
    base=Path(__file__).resolve().parents[1]
    sources=k.source_pins()
    if sources["transakcje/kampania_pelna.py"]!=REFERENCE_PIN:
        raise ValueError("incorrect full-reference implementation")
    for name in ("kampania_godzinna","obserwator_lokalny"):
        path=f"transakcje/{name}.py"
        sources[path]=k.sha((base/path).read_bytes())
    if k.sha((args.input_dir.parent/"SHA256SUMS.txt").read_bytes()) != INPUT_PIN:
        raise ValueError("incorrect input corpus")
    c0=time.perf_counter_ns()
    epoch=time.time_ns()
    c1=time.perf_counter_ns()
    offset=(c0+c1)//2-epoch
    spec=dict(schema="full-m7-hour/1", run_uuid=uuid.uuid4().hex, station=args.station, workers=args.workers,
              batch_size=args.batch_size, cases=args.limit, offset=args.offset, record_format=k.RECORD.format,
              clock=dict(start_utc=begin,deadline_utc=end,file_sha256=k.sha(args.clock.read_bytes())),
              start_ns=round(walltime(begin)*1e9)+offset, deadline_ns=round(walltime(end)*1e9)+offset,
              clock_calibration_width_ns=c1-c0,input_dir=str(args.input_dir.resolve()),input_manifest_sha256=INPUT_PIN,
              min_free_gib=12, source_pins=sources, report_codec=FULL_CODEC, hostname=platform.node(),
              environment={"python":platform.python_version(),"sqlite":sqlite3.sqlite_version,
                           "packages":{n:version(n) for n in ("fastapi","starlette","pydantic","cryptography","httpx")}},
              **k.pins(root))
    if time.perf_counter_ns()>=spec["deadline_ns"]:
        raise ValueError("the supplied window has already ended")
    k.persist(root/"manifest.json",k.canon(spec))
    return spec,k.sha(k.canon(spec))


def prepare_db(db):
    db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=FULL;
        CREATE TABLE done(start INTEGER PRIMARY KEY,stop,plan,sha,records,sample,input_sha);
        CREATE TABLE raw_reports(start INTEGER PRIMARY KEY,stop,sha,codec,data);
        CREATE TABLE timings(start INTEGER PRIMARY KEY,last_effect_ns INTEGER,postcheck_ns INTEGER,commit_ns INTEGER,first_ns INTEGER);
        CREATE TABLE dispatch(start INTEGER PRIMARY KEY,stop INTEGER,issued_utc TEXT,status TEXT);
        CREATE TABLE failures(start INTEGER PRIMARY KEY,message TEXT);
    """)


def commit(db,root,spec,plan,r):
    start,stop=r["start"],r["stop"]
    if stop==start:
        with db:
            db.execute("UPDATE dispatch SET status='empty' WHERE start=?",(start,))
        return
    pause=k.paused(root,spec["min_free_gib"],3*(len(r["records"])+len(r["payload"]))+16*(1<<20))
    if pause:
        with db:
            db.execute("UPDATE dispatch SET status=? WHERE start=?",("disk_floor" if pause==75 else "stopped",start))
        return
    with db:
        db.execute("INSERT INTO done VALUES(?,?,?,?,?,?,?)",(start,stop,plan,r["sha"],r["records"],zlib.compress(b"[]"),r["input_sha"]))
        db.execute("INSERT INTO raw_reports VALUES(?,?,?,?,?)",(start,stop,r["raw_sha"],FULL_CODEC,r["payload"]))
    committed=time.perf_counter_ns()
    state="accepted" if spec["start_ns"]<=r["first_ns"]<=r["effect_ns"]<=r["checked_ns"]<=committed<spec["deadline_ns"] else "late"
    with db:
        db.execute("INSERT INTO timings VALUES(?,?,?,?,?)",(start,r["effect_ns"],r["checked_ns"],committed,r["first_ns"]))
        db.execute("UPDATE dispatch SET status=? WHERE start=?",(state,start))
    shutil.rmtree(r["work"])


def summary(root):
    blob=(root/"manifest.json").read_bytes()
    spec=json.loads(blob)
    with closing(k.db_open(root/"journal.sqlite",read=True)) as db:
        db.execute("BEGIN")
        by_status=db.execute("SELECT d.status,count(*),sum(d.stop-d.start),sum(coalesce(x.stop-x.start,0)) "
                             "FROM dispatch d LEFT JOIN done x USING(start) GROUP BY d.status").fetchall()
        bounds=db.execute("SELECT min(t.commit_ns),max(t.commit_ns) FROM timings t JOIN dispatch d "
                          "USING(start) WHERE d.status='accepted'").fetchone()
    return dict(utc=k.now(),plan=k.sha(blob),clock=spec["clock"],station=spec["station"],workers=spec["workers"],
                counts={s:dict(blocks=n,assigned=assigned,materialized=actual) for s,n,assigned,actual in by_status},
                first_and_last_accepted_commit_ns=bounds,free_bytes=shutil.disk_usage(root).free)


def run(root,args):
    root.mkdir(parents=True,exist_ok=True)
    with k.lock_run(root):
        if (root/"manifest.json").exists() or (root/"journal.sqlite").exists():
            raise ValueError("hourly runs require a new, separate directory; previous evidence retained")
        spec,plan=initialize(root,args)
        if k.paused(root,12):
            return 75
        with closing(k.db_open(root/"journal.sqlite")) as db:
            prepare_db(db)
            while time.perf_counter_ns()<spec["start_ns"]:
                time.sleep(min(1,(spec["start_ns"]-time.perf_counter_ns())/1e9))
            pending={}
            next_id=args.offset
            limit=next_id+args.limit
            errors=False
            with ProcessPoolExecutor(max_workers=args.workers,initializer=init_worker,initargs=(root,spec)) as pool:
                while pending or next_id<limit:
                    active=(time.perf_counter_ns()<spec["deadline_ns"] and not k.paused(root,12,64<<20) and not errors)
                    while active and len(pending)<args.workers and next_id<limit:
                        start=next_id
                        next_id=min(limit,start+args.batch_size)
                        with db:
                            db.execute("INSERT INTO dispatch VALUES(?,?,?,'issued')",(start,next_id,k.now()))
                        pending[pool.submit(execute_block,start,next_id)]=start
                    if not pending:
                        break
                    ready,_=wait(pending,timeout=1,return_when=FIRST_COMPLETED)
                    for job in ready:
                        start=pending.pop(job)
                        try:
                            commit(db,root,spec,plan,job.result())
                        except BaseException as exc:
                            errors=True
                            if not (root/"STOP").exists():
                                k.persist(root/"STOP",b"worker failure\n")
                            with db:
                                db.execute("INSERT INTO failures VALUES(?,?)",(start,str(exc)))
                                db.execute("UPDATE dispatch SET status='failed' WHERE start=?",(start,))
            result=summary(root)
            k.persist(root/"finish.json",k.canon(result))
            print(json.dumps(result),flush=True)
            pause=k.paused(root,12,64<<20)
            if errors:
                return 1
            return pause if pause else (75 if "disk_floor" in result["counts"] else 0)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    modes=p.add_subparsers(dest="cmd",required=True)
    r=modes.add_parser("run")
    r.add_argument("directory",type=Path)
    r.add_argument("--clock",required=True,type=Path)
    r.add_argument("--station",choices=("reference","pooled"),default="pooled")
    r.add_argument("--input-dir",type=Path,required=True)
    r.add_argument("--workers",type=int,default=4)
    r.add_argument("--batch-size",type=int,default=32)
    r.add_argument("--offset",type=int,default=0)
    r.add_argument("--limit",type=int,default=k.DEFAULT_CASES)
    modes.add_parser("status").add_argument("directory",type=Path)
    args=p.parse_args()
    if args.cmd=="status":
        print(json.dumps(summary(args.directory.resolve())))
        return 0
    return run(args.directory.resolve(),args)


if __name__=="__main__":
    sys.exit(main())
