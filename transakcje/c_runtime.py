"""Run isolated reader and score collector as separate HTTP processes on one loopback network."""
import argparse
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
from urllib.request import urlopen
from urllib.error import HTTPError, URLError

from .archive_v1 import witness as historical
from .calibration import activate, initialize, put, read, ro
from .calibration_client import fetch, submit


def ready(port):
    for _ in range(100):
        try: urlopen(f'http://127.0.0.1:{port}/v1/cases',timeout=.2)
        except HTTPError as e:
            if e.code==403: return
        except URLError: pass
        time.sleep(.05)
    raise TimeoutError('HTTP server did not listen')


def run(root, public, seed, mode):
    initialize(root,seed)
    read_port,score_port=18951,18952
    with ExitStack() as stack:
        for role,port in [('reader',read_port),('collector',score_port)]:
            proc=subprocess.Popen([sys.executable,'-m','transakcje.calibration','serve',root,role,'--port',str(port)])
            stack.callback(proc.wait,4)
            stack.callback(proc.terminate)
            ready(port)
        activate(root,root/'profiles',f'http://127.0.0.1:{read_port}',f'http://127.0.0.1:{score_port}')
        ai=read(root/'profiles/ai/access.json')
        # Capture an actual early read, then the finalized identical documents given to each method.
        early=fetch(ai)
        time.sleep(1.02)
        final=fetch(ai)
        put(root/'delivery.json',{'early_present_receipt':sum(d['receipt'] is not None for d in early),
                                 'final_present_receipt':sum(d['receipt'] is not None for d in final),
                                 'ids_with_later_receipt':[d['case_id'] for first,d in zip(early,final,strict=True)
                                                         if first['receipt'] is None and d['receipt'] is not None]})
        put(root/'observations.json',final)
        for method in ('baseline','cyclometer'):
            profile = read(root/'profiles'/method/'access.json')
            rule = getattr(historical,method)
            submit(profile,[rule(doc) for doc in fetch(profile)])
        if mode=='development': return
        public.mkdir(parents=True,exist_ok=True,mode=0o700)
        mailbox=public/'mailbox'
        mailbox.mkdir(mode=0o700)
        shutil.copy(Path(__file__).with_name('calibration_client.py'),public/'client.py')
        marker=public/'access.tmp'
        put(marker,{'mailbox':str(mailbox)})
        os.replace(marker,public/'access.json')
        while True:
            for request in mailbox.glob('*.request'):
                job=read(request)
                try:
                    if job['command']=='read': result={'records':fetch(ai)}
                    elif job['command']=='submit':
                        submit(ai,job['rows'])
                        result={'accepted':len(job['rows'])}
                    else: raise ValueError('Forbidden operation')
                except Exception as exc:
                    result={'error':str(exc)}
                tmp=request.with_suffix('.response.tmp'); put(tmp,result); os.replace(tmp,request.with_suffix('.response'))
                request.unlink()
            with closing(ro(root/'scores.sqlite')) as db:
                if db.execute("SELECT count(*) FROM scores WHERE method='ai'").fetchone()[0]==12: return
            if (root/'close').exists(): return
            time.sleep(.1)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path); p.add_argument('public',type=Path)
    p.add_argument('--seed',required=True,choices=('C-DEV-481','C-FINAL-617'))
    p.add_argument('--mode',required=True,choices=('development','final'))
    a=p.parse_args()
    run(a.root,a.public,a.seed,a.mode)
