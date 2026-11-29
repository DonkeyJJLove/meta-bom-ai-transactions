"""Test the exclusive deadline, evidence binding, and overlapping IDs on frozen Moon pilot copies."""
import argparse
from contextlib import closing
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zlib

from cryptography.exceptions import InvalidSignature
import audyt_godziny as av


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('root',type=Path);ap.add_argument('reports',type=Path)
    args=ap.parse_args()
    r,w=args.root,args.reports
    name='kontrola-final-reference';other='kontrola-final-pooled'
    run=r/name; clock=r/'okno.json'
    pin='5ed1085b61da6bf5497975b5bb3f2c2355a0a7a8ee1b0f88e8a3d9fc3e40fa2e'
    spec=json.loads((run/'manifest.json').read_bytes())
    start,middle=spec['offset'],spec['offset']+spec['batch_size']
    base=av.inspect(run,clock,pin,True)
    findings={}
    with tempfile.TemporaryDirectory(dir=w) as directory:
        tmp=Path(directory)
        def copy_run(label):
            target=tmp/label;target.mkdir()
            shutil.copyfile(run/'manifest.json',target/'manifest.json')
            with closing(sqlite3.connect((run/'journal.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as original,closing(sqlite3.connect(target/'journal.sqlite')) as clone:
                original.backup(clone)
            return target
        trial=copy_run('edge')
        with closing(sqlite3.connect(trial/'journal.sqlite')) as db,db:
            av.a.require(db.execute('UPDATE timings SET commit_ns=? WHERE start=?',(spec['deadline_ns'],start)).rowcount==1,'wrong edge fixture')
        try:av.inspect(trial,clock,pin,False)
        except ValueError as e:
            av.a.require('window label' in str(e),'unexpected error')
            findings['accepted_commit_exactly_at_deadline']=str(e)
        else:raise AssertionError('deadline equality passed')
        with closing(sqlite3.connect(trial/'journal.sqlite')) as db,db:
            db.execute("UPDATE dispatch SET status='late' WHERE start=?",(start,))
        shifted=av.inspect(trial,clock,pin,False)
        av.a.require(shifted['signed_reports_by_status']=={'late':32,'accepted':32},'wrong edge counts')
        findings['equal_to_deadline_classified_as_late']=shifted['signed_reports_by_status']
        trial=copy_run('signature')
        with closing(sqlite3.connect(trial/'journal.sqlite')) as db,db:
            body=zlib.decompress(db.execute('SELECT data FROM raw_reports WHERE start=?',(middle,)).fetchone()[0]).splitlines()
            changed=json.loads(body[-1]);changed['evidence']['receipt']['entries']+=1;body[-1]=av.a.canonical(changed)
            raw=b'\n'.join(body)+b'\n'
            db.execute('UPDATE raw_reports SET sha=?,data=? WHERE start=?',(av.a.sha(raw),zlib.compress(raw),middle))
            records=bytearray(zlib.decompress(db.execute('SELECT records FROM done WHERE start=?',(middle,)).fetchone()[0]))
            pos=(len(body)-1)*av.a.RECORD.size
            rec=list(av.a.RECORD.unpack_from(records,pos));rec[-1]=hashlib.sha256(body[-1]).digest()
            av.a.RECORD.pack_into(records,pos,*rec)
            db.execute('UPDATE done SET sha=?,records=? WHERE start=?',(av.a.sha(records),zlib.compress(records),middle))
        try:av.inspect(trial,clock,pin,False)
        except InvalidSignature:findings['rehashed_unsigned_effect']='InvalidSignature'
        else:raise AssertionError('invalid signature accepted')
        res=tmp/'evidence';res.mkdir()
        for station in (name,other):
            shutil.copyfile(w/(station+'.json'),res/(station+'-final.json'))
        reg=tmp/'sources.json'
        cfg={name:pin}
        reg.write_text(json.dumps(cfg))
        cmd=[sys.executable,'-B',str(Path(__file__).with_name('podsumuj_m7.py')),str(r),str(reg),str(res)]
        one=json.loads(subprocess.run(cmd,capture_output=True,text=True,check=True).stdout)
        findings['verified_distinct_ids_single_control']=one['distinct_accepted_case_uuids']
        cfg[other]=av.a.sha((r/other/'manifest.json').read_bytes());reg.write_text(json.dumps(cfg))
        overlap=subprocess.run(cmd,capture_output=True,text=True)
        av.a.require(overlap.returncode and 'overlapping accepted index ranges' in overlap.stderr,'duplicate input ranges accepted')
        findings['two_controls_with_overlapping_indices']='overlap rejected'
    print(json.dumps({'utc':datetime.now(timezone.utc).isoformat(),'controls':findings,'pilot_manifest_sha256':pin,
       'source_unchanged':av.inspect(run,clock,pin,True)['record_and_reports_sha256_by_status']==base['record_and_reports_sha256_by_status']},indent=2))


if __name__=='__main__':main()
