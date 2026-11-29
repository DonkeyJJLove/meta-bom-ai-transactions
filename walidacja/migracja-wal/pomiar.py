"""Measure simultaneous Engine constructors on independent legacy SQLite databases."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
from pathlib import Path
from shutil import copyfile
import sqlite3
import sys
import tempfile
from threading import Barrier
import time
import traceback

from transakcje import engine


def measure(count, workers):
    success = 0
    failures = Counter()
    examples = []
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=workers) as pool:
        root = Path(tmp)
        key = root/'key'
        template = root/'legacy'
        engine.Engine(root/'init',key)
        with closing(sqlite3.connect(template)) as db, db:
            db.executescript(engine.m7.SCHEMA+engine.SCHEMA)
            db.execute('INSERT INTO policy VALUES(1,1)')
            db.execute("INSERT INTO tx_orgs VALUES ('prior',17)")
        for index in range(count):
            path = root/f'old{index}'
            copyfile(template,path)
            barrier = Barrier(workers)

            def construct(_):
                barrier.wait(timeout=10)
                try:
                    engine.Engine(path,key)
                except Exception as exc:
                    frame = traceback.extract_tb(exc.__traceback__)[-1]
                    return type(exc).__name__,getattr(exc,'sqlite_errorname',None),str(exc),frame.line

            for error in pool.map(construct,range(workers)):
                if error:
                    failures[str(error)]+=1
                    if len(examples)<3:
                        examples.append([index,error])
                else:
                    success+=1
            with closing(sqlite3.connect(path)) as db:
                if (db.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]
                        or db.execute("SELECT epoch FROM tx_orgs WHERE org='prior'").fetchall()!=[(17,)]
                        or db.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='tx_writer_quarantine'").fetchone()[0]!=1
                        or db.execute('PRAGMA journal_mode').fetchone()[0]!='wal'):
                    raise ValueError('schema, historical data, integrity or WAL validation failed')
    return dict(databases=count,constructors=count*workers,workers=workers,success=success,failed=sum(failures.values()),
                errors=failures,sample=examples,seconds=round(time.monotonic()-started,3),sqlite=sqlite3.sqlite_version,
                python=sys.version.split()[0],integrity_and_epoch_and_trigger_and_wal=count,
                engine_sha256=hashlib.sha256(Path(engine.__file__).read_bytes()).hexdigest())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--databases',type=int,default=160)
    parser.add_argument('--workers',type=int,default=2)
    args=parser.parse_args()
    if args.databases<1 or args.workers<2:
        parser.error('choose at least one database and two workers')
    result=measure(args.databases,args.workers)
    print(json.dumps(result,indent=2))
    raise SystemExit(1 if result['failed'] else 0)
