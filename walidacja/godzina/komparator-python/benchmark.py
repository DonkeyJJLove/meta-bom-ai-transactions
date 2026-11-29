"""Measure actual CPython calls to the pinned eight-field transaction comparator."""
import argparse
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
from hashlib import sha256
import importlib
import json
from pathlib import Path
import os
import platform
import shutil
import struct
import sys
import time

SOURCE_PIN = '758a9903cc5c14d41e439ffc01597f2a8f2981bda44c3bfe9ee202af5e5c9da1'
SUMS_PIN = '9252003c7d694e35e1efd454fac116d7aec879945ac01d6031bf2d664979d24f'
ROWS = 10_000_000
RECORD = struct.Struct('<QBI')
BLOCK = 65536
BITS = ('amount','beneficiary','currency','expires_at','fee','max_debit','source','target')
ORDER = ('source','target','beneficiary','amount','currency','fee','max_debit','expires_at')
MASKS = {(): 0, **{(field,):1 << index for index,field in enumerate(BITS)}}
EXPECTED = ((0,0),)*4 + tuple((MASKS[f,],MASKS[f,]) for f in ORDER) + ((128,0),(0,0),(0,0),(0,0))
HASHES = []
COMPARE = None


def utc():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, obj):
    raw = (json.dumps(obj,indent=2,ensure_ascii=False)+'\n').encode()
    tmp=path.with_suffix('.new')
    with tmp.open('xb') as sink:
        sink.write(raw)
        sink.flush()
        os.fsync(sink.fileno())
    os.replace(tmp,path)


def attach(repo, data):
    global COMPARE, HASHES
    if sys.implementation.name!='cpython':
        raise RuntimeError('CPython required')
    sys.path.insert(0,str(repo))
    module=importlib.import_module('transakcje.porownanie_dyspozycji')
    source=Path(module.__file__).resolve()
    if (source!=repo.resolve()/'transakcje'/'porownanie_dyspozycji.py'
        or sha256(source.read_bytes()).hexdigest()!=SOURCE_PIN or module.BUSINESS_FIELDS!=BITS):
        raise RuntimeError('production comparator pin mismatch')
    COMPARE=module.compare_transfers
    raw=(data.parent/'SHA256SUMS.txt').read_bytes()
    if sha256(raw).hexdigest()!=SUMS_PIN:
        raise RuntimeError('input digest manifest mismatch')
    parts=[row.split() for row in raw.decode().splitlines()]
    if len(parts)!=200 or any(name!=f'{i:03}.bin' for i,(_,name) in enumerate(parts)):
        raise RuntimeError('unexpected input shard manifest')
    HASHES=[h for h,_ in parts]


def terms(i, p, amount):
    fee=7 if p in (1,2,3) else 0
    approved={'source':'A','target':'B','beneficiary':'Case-'+str(i),'amount':amount,
              'currency':'PLN','fee':fee,'max_debit':amount+fee,'expires_at':4102444800}
    requested=approved.copy()
    presented=approved.copy()
    if p in (4,5):
        presented[ORDER[p-4]]='C'
    elif p==6:
        presented['beneficiary']='Other-'+str(i)
    elif p==7:
        presented['amount']=amount+1
    elif p==8:
        presented['currency']='EUR'
    elif p==9:
        presented['fee']=fee+1
    elif p==10:
        presented['max_debit']=amount+fee+1
    elif p==11:
        presented['expires_at']=4102444799
    elif p==12:
        requested['target']='C'
    return approved,requested,presented


def mask(fields):
    key=tuple(fields)
    try: return MASKS[key]
    except KeyError:
        if len(set(fields))!=len(fields):
            raise ValueError('duplicate field in comparator response')
        return sum(MASKS[field,] for field in fields)


def process(spec, shard):
    repo,data,output,deadline,floor,rows=spec
    name=f'{shard:03}'
    input_file=data/(name+'.bin')
    raw=input_file.read_bytes()
    if len(raw)!=ROWS*RECORD.size or sha256(raw).hexdigest()!=HASHES[shard]:
        raise RuntimeError('changed input shard '+name)
    target=output/'wyniki'/(name+'.bin')
    totals=[0]*16
    wrong=[0]*16
    examples=[]
    at=0
    h=sha256()
    first=time.time()
    reason='complete'
    compare=COMPARE
    buf=memoryview(raw)
    with target.open('xb') as sink,(output/'dzienniki'/(name+'.jsonl')).open('x',encoding='utf8') as log:
        while at<rows:
            if time.time()>=deadline:
                reason='deadline'; break
            if shutil.disk_usage(output).free<floor:
                reason='disk_floor'; break
            start=at
            stop=min(rows,start+BLOCK)
            block=bytearray((stop-start)*2)
            offset=0
            for i,p,amount in RECORD.iter_unpack(buf[start*RECORD.size:stop*RECORD.size]):
                if at%1024==0 and time.time()>=deadline:
                    reason='deadline'; break
                if i!=shard*ROWS+at or p!=i%16:
                    raise ValueError('unexpected index or profile')
                approved,requested,presented=terms(i,p,amount)
                fields,writer_fields=compare(approved,requested,presented)
                pair=mask(fields),mask(writer_fields)
                block[offset],block[offset+1]=pair
                offset+=2
                at+=1
                totals[p]+=1
                if pair!=EXPECTED[p]:
                    wrong[p]+=1
                    if len(examples)<8:examples.append(dict(index=i,profile=p,observed=pair,expected=EXPECTED[p]))
            if not offset:break
            written=memoryview(block)[:offset]
            sink.write(written);sink.flush();os.fsync(sink.fileno())
            h.update(written)
            stamp=time.time()
            # A scheduling pause can cross the limit between two checks. Only
            # blocks whose completion was observed before it count in deadline totals.
            record=dict(start=shard*ROWS+start,stop=shard*ROWS+at,finished_unix=stamp,
                        before_deadline=stamp<deadline,result_sha256=sha256(written).hexdigest())
            log.write(json.dumps(record,separators=(',',':'))+'\n');log.flush();os.fsync(log.fileno())
            if reason=='deadline':break
    result=dict(shard=shard,rows=at,first_unix=first,finished_unix=time.time(),reason=reason,
                raw_input_sha256=HASHES[shard],actual_output_sha256=h.hexdigest(),profiles=totals,
                incorrect=wrong,examples=examples)
    write_json(output/'dzienniki'/(name+'.json'),result)
    return result


def run(args):
    clock=json.loads(args.window.read_text(encoding='utf-8-sig'))
    end=datetime.fromisoformat(clock['end_utc'].replace('Z','+00:00')).timestamp()
    start=datetime.fromisoformat(clock['start_utc'].replace('Z','+00:00')).timestamp()
    if clock['seconds']!=3600 or abs(end-start-3600)>0.01 or not start<=time.time()<end:
        raise RuntimeError('outside agreed hour')
    floor=clock['volume_floor_gib']*(1024**3)
    if shutil.disk_usage(args.out.parent).free<floor:
        raise RuntimeError('disk floor')
    attach(args.repo,args.data)
    args.out.mkdir(exist_ok=False)
    for sub in ('wyniki','dzienniki'):(args.out/sub).mkdir()
    rows=ROWS if not args.pilot else args.pilot
    nshards=200 if not args.pilot else args.workers
    if not 1<=rows<=ROWS or not 1<=args.workers<=32:
        raise ValueError('unsupported run shape')
    plan={'started':utc(),'window':clock,'workers':args.workers,'pilot':bool(args.pilot),
          'rows_per_shard_target':rows,'shards':nshards,'source_pin':SOURCE_PIN,'input_shards_pin':SUMS_PIN,
          'script_pin':sha256(Path(__file__).read_bytes()).hexdigest(),'python':sys.version,
          'host':platform.node(),'bits':BITS,'encoding':'uint8 union_mask, uint8 writer_mask'}
    write_json(args.out/'plan.json',plan)
    spec=(args.repo,args.data,args.out,end,floor,rows)
    stats=[]; failure=None; next_shard=0
    wall=time.perf_counter()
    with ProcessPoolExecutor(args.workers,initializer=attach,initargs=(args.repo,args.data)) as pool:
        pending={}
        while pending or next_shard<nshards:
            while next_shard<nshards and len(pending)<args.workers and time.time()<end and failure is None:
                pending[pool.submit(process,spec,next_shard)]=next_shard;next_shard+=1
            if not pending:break
            finished,_=wait(pending,return_when=FIRST_COMPLETED)
            for job in finished:
                ix=pending.pop(job)
                try:
                    r=job.result();stats.append(r)
                    if r['reason']=='disk_floor':failure='disk_floor'
                except Exception as exc:
                    failure=f'shard {ix}: {type(exc).__name__}: {exc}'
    elapsed=time.perf_counter()-wall
    durable=on_time=chunks=0
    for logfile in sorted((args.out/'dzienniki').glob('*.jsonl')):
        prefix=0
        for line in logfile.read_text(encoding='utf8').splitlines():
            v=json.loads(line);n=v['stop']-v['start']
            if v['start']!=int(logfile.stem)*ROWS+prefix or n<=0:
                raise ValueError('non-contiguous result')
            durable+=n;chunks+=1;prefix+=n
            if v['before_deadline'] and v['finished_unix']<end:on_time+=n
    result=dict(ended=utc(),wall_seconds=elapsed,actual_completed_durable=durable,
                completed_blocks_within_deadline=on_time,blocks=chunks,
                actual_calls_per_second=durable/elapsed,completed_shards=len(stats),error=failure,
                wrong_per_profile=[sum(r['incorrect'][p] for r in stats) for p in range(16)],
                before_deadline_complete=on_time==rows*nshards and failure is None)
    write_json(args.out/'wynik.json',result)
    print(json.dumps(result,ensure_ascii=True),flush=True)
    if failure:raise SystemExit(2)


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    for key in ('repo','data','out','window'):ap.add_argument('--'+key,type=Path,required=True)
    ap.add_argument('--workers',type=int,required=True)
    ap.add_argument('--pilot',type=int,default=0)
    run(ap.parse_args())
