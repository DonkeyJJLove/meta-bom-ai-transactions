"""Measure Ed25519 sign+verify pairs with unique messages and a common clock on Moon."""
import argparse
import ctypes
from datetime import datetime, timezone
from hashlib import sha256
import json
import multiprocessing as mp
from pathlib import Path
import platform
import time

from cryptography import __version__ as crypto_version
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.backends.openssl.backend import backend


def worker(number,ready,gate,timing,out,length):
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetCurrentProcess.restype=ctypes.c_void_p
    kernel.SetPriorityClass.argtypes=[ctypes.c_void_p,ctypes.c_uint32]
    kernel.GetPriorityClass.argtypes=[ctypes.c_void_p]
    handle=kernel.GetCurrentProcess()
    if not kernel.SetPriorityClass(handle,0x4000) or kernel.GetPriorityClass(handle)!=0x4000:
        raise ctypes.WinError(ctypes.get_last_error())
    key=Ed25519PrivateKey.generate()
    public=key.public_key()
    prefix=f'pilot-worker-{number}:'.encode().ljust(length-8,b'M')
    public.verify(key.sign(prefix),prefix)
    ready.put(number)
    gate.wait()
    start,end=timing[:]
    while time.perf_counter_ns()<start:
        time.sleep(0.0002)
    count=0
    cpu=time.process_time_ns()
    while time.perf_counter_ns()<end:
        msg=prefix+count.to_bytes(8,'big')
        public.verify(key.sign(msg),msg)
        if time.perf_counter_ns()<end:
            count+=1
    out.put((number,count,(time.process_time_ns()-cpu)/1e9))


def measure(workers,duration,length):
    ctx=mp.get_context('spawn')
    ready,out,gate,timing=ctx.Queue(),ctx.Queue(),ctx.Event(),ctx.Array('q',2)
    jobs=[ctx.Process(target=worker,args=(i,ready,gate,timing,out,length)) for i in range(workers)]
    for p in jobs:p.start()
    for _ in jobs:ready.get(timeout=30)
    start=time.perf_counter_ns()+100_000_000
    timing[:]=[start,start+duration*1_000_000_000]
    utc=datetime.now(timezone.utc).isoformat()
    gate.set()
    metrics=sorted(out.get(timeout=duration+30) for _ in jobs)
    for p in jobs:
        p.join()
        if p.exitcode:
            raise RuntimeError('worker failed')
    n=sum(x[1] for x in metrics)
    return dict(workers=workers,clock_seconds=duration,measured_pairs=n,pairs_per_second=n/duration,
                monotonic_start_ns=start,utc_armed=utc,workers_count_and_cpu_s=metrics)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--window',type=Path,required=True)
    ap.add_argument('--pilot',type=Path,required=True)
    ap.add_argument('--seconds',type=int,default=5,choices=range(3,11))
    args=ap.parse_args()
    if platform.system()!='Windows' or platform.node().upper()!='MOON':raise SystemExit('run on native Moon')
    from contextlib import closing
    import sqlite3,zlib,statistics
    pilot_manifest=(args.pilot/'manifest.json').read_bytes()
    if sha256(pilot_manifest).hexdigest()!='72078fb29d44395d759e1be296f3b52ca0eec56be636232def5d1ea08d6911f0':
        raise ValueError('unexpected signed-message calibration pilot manifest')
    with closing(sqlite3.connect((args.pilot/'journal.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
        samples=json.loads(zlib.decompress(db.execute('SELECT sample FROM done WHERE start=0').fetchone()[0]))
    canon=lambda x:json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
    sizes=[]
    for report in samples:
        doc=report['evidence']
        msg={'format':'meta-bom/observer-snapshot/1','case_id':doc['case_id'],'checkpoint':doc['checkpoint'],
             'receipt_sha256':sha256(canon(doc['receipt'])).hexdigest(),'challenge':report['challenge']}
        sizes.append(len(canon(msg)))
    length=int(statistics.median(sizes))
    result=dict(window=json.loads(args.window.read_text(encoding='utf-8-sig')),host=platform.node(),
                cpu='AMD Ryzen 9 9950X3D (16 physical cores, 32 logical)',python=platform.python_version(),
                cryptography=crypto_version,openssl=backend.openssl_version_text(),clock='Windows perf_counter_ns',
                priority='BELOW_NORMAL_PRIORITY_CLASS',measured_signed_message_bytes=length,
                pilot_calibration_lengths=sizes,source_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                start_utc=datetime.now(timezone.utc).isoformat())
    result['measurements']=[measure(n,args.seconds,length) for n in (1,2,4)]
    result['finish_utc']=datetime.now(timezone.utc).isoformat()
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
