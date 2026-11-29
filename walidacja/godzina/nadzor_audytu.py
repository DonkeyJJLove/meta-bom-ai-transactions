"""Verify sealed hourly M7 blocks continuously without holding read locks while verifying signatures."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from contextlib import closing
import ctypes
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import struct
import time

import audyt_godziny as av


def low_priority():
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetCurrentProcess.restype=ctypes.c_void_p
    kernel.SetPriorityClass.argtypes=[ctypes.c_void_p,ctypes.c_uint32]
    kernel.GetPriorityClass.argtypes=[ctypes.c_void_p]
    handle=kernel.GetCurrentProcess()
    if not kernel.SetPriorityClass(handle,0x4000) or kernel.GetPriorityClass(handle)!=0x4000:
        raise ctypes.WinError(ctypes.get_last_error())


def one(run, start, pin, pins):
    # Fetch all evidence bytes in one short SQLite statement. Nuanced cryptographic work follows close().
    with closing(sqlite3.connect((run/'journal.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
        row=db.execute("""SELECT d.stop,d.plan,d.records,d.sha,d.input_sha,r.data,r.sha,r.codec,r.stop,q.status
                        FROM done d JOIN raw_reports r ON r.start=d.start JOIN dispatch q ON q.start=d.start
                        WHERE d.start=?""",(start,)).fetchone()
    if row is None:
        raise ValueError('missing allocated evidence')
    stop,plan,records,rec_sha,input_sha,blob,raw_sha,codec,raw_stop,state=row
    if not (stop>start and plan==pin and stop==raw_stop and codec=='jsonl-zlib1' and state in ('accepted','late')):
        raise ValueError('unsealed or inconsistent evidence')
    n,by,sem=av.verify_data(start,stop,records,rec_sha,blob,raw_sha,input_sha,*pins)
    identity=hashlib.sha256(struct.pack('<QQ',start,stop)+bytes.fromhex(rec_sha)+bytes.fromhex(raw_sha)+bytes.fromhex(input_sha)
                            +hashlib.sha256(records).digest()+hashlib.sha256(blob).digest()).digest()
    outcome=av.a.canonical([n,by])
    return stop,identity,outcome,sem,hashlib.sha256(identity+outcome+sem).hexdigest()


def utc():
    return datetime.now(timezone.utc).isoformat()


def event(out, **data):
    with (out/'przebieg.jsonl').open('a',encoding='utf-8') as f:
        f.write(json.dumps({'utc':utc(),**data})+'\n')


def run(root,control,workers):
    out=control.parent
    sources={};pending={}
    low_priority()
    def discover():
        for name,pin in json.loads(control.read_text(encoding='utf-8-sig')).items():
            if name in sources:
                if sources[name]['pin']!=pin: raise ValueError('immutable audit source changed')
                continue
            if Path(name).name!=name:raise ValueError('invalid source name')
            folder=root/name; raw=(folder/'manifest.json').read_bytes()
            spec=json.loads(raw)
            if av.a.sha(raw)!=pin or spec['schema']!='full-m7-hour/1' or spec['hostname'].upper()!='MOON':
                raise ValueError('incorrect source identity')
            cache=av.open_cache(out/(name+'.sqlite'),pin)
            db=sqlite3.connect((folder/'journal.sqlite').resolve().as_uri()+'?mode=ro',uri=True)
            db.execute('PRAGMA query_only=ON')
            known={r[0] for r in cache.execute('SELECT start FROM results')}
            prior=cache.execute('SELECT coalesce(sum(length(data)/32),0) FROM results').fetchone()[0]
            sources[name]={'pin':pin,'folder':folder,'cache':cache,'db':db,'next':spec['offset'],'known':known,
                    'pins':[bytes.fromhex(spec[k]) for k in ('observer_pin','fee_pin')],'count':prior,'exhausted':False}
            event(out,source=name,status='opened',cached=prior,pin=pin)
    checkout=0
    with ProcessPoolExecutor(max_workers=workers,initializer=low_priority) as pool:
        while True:
            if time.monotonic()>=checkout:
                discover()
                event(out,status='verification_progress',by_source={n:s['count'] for n,s in sources.items()})
                checkout=time.monotonic()+15
            for name,s in sources.items():
                if len(pending)>=workers*8:break
                limit=max(1,(workers*8-len(pending))//max(1,len(sources)))
                rows=s['db'].execute('SELECT start,stop,status FROM dispatch WHERE start>=? ORDER BY start LIMIT ?', (s['next'],limit)).fetchall()
                s['exhausted']=not rows and (s['folder']/'finish.json').is_file()
                for start,stop,state in rows:
                    if state=='issued' and not (s['folder']/'finish.json').is_file():break
                    if state in ('accepted','late') and start not in s['known']:
                        fut=pool.submit(one,s['folder'],start,s['pin'],s['pins'])
                        pending[fut]=(name,start)
                    s['next']=stop
                if len(pending)>=workers*8:break
            if pending:
                ready,_=wait(pending,timeout=.25,return_when=FIRST_COMPLETED)
                for future in ready:
                    name,start=pending.pop(future)
                    s=sources[name]
                    stop,identity,outcome,sem,digest=future.result()
                    with s['cache']:
                        s['cache'].execute('INSERT INTO results VALUES(?,?,?,?,?)',(start,identity,outcome,sem,digest))
                    s['count']+=stop-start;s['known'].add(start)
            elif sources and all(s['exhausted'] for s in sources.values()):
                discover()
                if all(s['exhausted'] for s in sources.values()):break
            else:
                time.sleep(.35)
    for s in sources.values():s['cache'].close();s['db'].close()
    event(out,status='all_sealed_sources_verified',by_source={n:s['count'] for n,s in sources.items()})


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('root',type=Path);cli.add_argument('control',type=Path)
    cli.add_argument('--workers',type=int,default=4)
    args=cli.parse_args()
    if not 1<=args.workers<=16:cli.error('unsupported verifier count')
    try:
        run(args.root,args.control,args.workers)
    except Exception as exc:
        event(args.control.parent,status='audit_failure',error=repr(exc))
        raise
