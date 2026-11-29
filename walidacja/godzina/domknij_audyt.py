"""After the common physical deadline, seal independent reports and recheck every accepted UUID."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

from nadzor_audytu import low_priority
from audyt_godziny import a


def write(path,obj):
    data=json.dumps(obj,indent=2).encode()
    temp=path.with_suffix('.writing')
    with temp.open('xb') as f:
        f.write(data);f.flush()
    if path.exists():raise FileExistsError(path)
    temp.rename(path)


def launch(argv):
    result=subprocess.run([sys.executable,'-B',*map(str,argv)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=False)
    if result.returncode:raise RuntimeError(result.stderr.decode(errors='replace')[-5000:])
    return json.loads(result.stdout)


def last_event(path):
    if not path.is_file():return {}
    with path.open('rb') as f:
        f.seek(max(0,path.stat().st_size-16384))
        for line in reversed(f.read().splitlines()):
            try:return json.loads(line)
            except ValueError:continue
    return {}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('root',type=Path);ap.add_argument('control',type=Path)
    args=ap.parse_args()
    low_priority()
    root=args.root;out=args.control.parent
    clockfile=root/'okno.json';clock=json.loads(clockfile.read_text(encoding='utf-8-sig'))
    end=datetime.fromisoformat(clock['end_utc'].replace('Z','+00:00')).timestamp()
    while time.time()<end:time.sleep(max(0,min(10,end-time.time())))
    while True:
        config=json.loads(args.control.read_text(encoding='utf-8-sig'))
        state=last_event(out/'przebieg.jsonl')
        if state.get('status')=='audit_failure':raise RuntimeError(state)
        if (state.get('status')=='all_sealed_sources_verified' and
                set(state['by_source'])==set(config) and all((root/n/'finish.json').is_file() for n in config)):
            break
        time.sleep(3)
    if shutil.disk_usage(out).free < 12*(1<<30)+sum(state['by_source'].values())*24:
        raise OSError('insufficient reserve for checking distinct UUIDs')
    captured=datetime.now(timezone.utc).isoformat()
    tools=Path(__file__).resolve().parent
    def one(item):
        name,pin=item
        path=out/(name+'-final.json')
        if path.exists():
            result=json.loads(path.read_bytes())
            a.require(result['manifest_sha256']==pin and result['final_run'],'stale partial final report')
        else:
            result=launch([tools/'audyt_godziny.py',root/name,'--clock',clockfile,'--manifest-sha256',pin,
                           '--require-finish','--cache',out/(name+'.sqlite')])
            write(path,result)
        a.require(sum(result['signed_reports_by_status'].values())==state['by_source'][name],'live audit and final recount differ')
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(one,config.items()))
    final=launch([tools/'podsumuj_m7.py',root,args.control,out])
    final['postdeadline_recount_started_utc']=captured
    final['independent_live_verifier_finished_utc']=state['utc']
    final['controls_sha256']=hashlib.sha256(args.control.read_bytes()).hexdigest()
    write(out/'licznik-koncowy.json',final)


if __name__=='__main__':main()
