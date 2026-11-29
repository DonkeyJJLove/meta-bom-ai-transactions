"""Preserve and audit a stopped native cohort, counting open-case proofs separately."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import sqlite3
import tempfile
import zipfile
import zlib

import audyt_moon as audit
from odczyt_raportow import report_decoder


def readonly(path):
    return sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)


def sha_file(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def main():
    cmd=argparse.ArgumentParser(description=__doc__)
    cmd.add_argument('run',type=Path)
    cmd.add_argument('destination',type=Path)
    cmd.add_argument('--manifest-sha256',required=True)
    args=cmd.parse_args()
    r=args.run
    out=args.destination
    if platform.node().upper()!='MOON' or not (r/'STOP').is_file():
        raise ValueError('requires stopped Moon cohort')
    manifest=(r/'manifest.json').read_bytes()
    plan=audit.sha(manifest)
    audit.require(plan==args.manifest_sha256,'unverified original')
    spec=json.loads(manifest)
    pins=[bytes.fromhex(spec[k]) for k in ('observer_pin','fee_pin')]
    codec,unpack=report_decoder(spec)
    root_digest=hashlib.sha256()
    with closing(readonly(r/'journal.sqlite')) as db:
        db.execute('BEGIN')
        statuses=dict(db.execute('SELECT status,count(*) FROM attempts GROUP BY status'))
        audit.require(not statuses.get('running') and not db.execute('SELECT 1 FROM attempts WHERE ended IS NULL').fetchone(),'open worker')
        lanes=db.execute('SELECT lane,cursor,completed,plan FROM progress ORDER BY lane').fetchall()
        end=db.execute('SELECT max(stop) FROM done').fetchone()[0]
        checked=audit.audit_blocks(db,plan,spec['cases'],spec['batch_size'],0,end,
                  lambda a,b,s:audit.full_reports(db,a,b,s,*pins,root_digest,codec,unpack))
        audit.require(len(lanes)==spec['workers'] and all(pin==plan for _,_,_,pin in lanes),'wrong lane pins')
        audit.require(sum(row[2] for row in lanes)==checked['checked']==checked['counts']['verified_samples'],
                      'completed counters differ')
    sources=[r/'journal.sqlite'];tails=[]
    for lane,start,_,_ in lanes:
        active=r/'lanes'/str(lane)/f'active-{start}'
        if not active.is_dir():continue
        p=active/'cases.sqlite'
        ledger=active/'ledger.sqlite'
        sources.extend([p,ledger])
        signed=0
        effect=Counter()
        with closing(readonly(p)) as cached,closing(readonly(ledger)) as material:
            for idx,val,sha in cached.execute('SELECT idx,val,sha FROM cases ORDER BY idx'):
                raw=zlib.decompress(val)
                data=json.loads(raw)
                audit.require(start+signed==idx==data['index'] and idx<start+spec['batch_size'] and audit.sha(raw)==sha,
                              'unsealed partial checkpoint mismatch')
                op,digest=audit.verify_report(data,*pins)
                audit.require(digest==sha and op==data['decision']['id'],'partial report commitment mismatch')
                truth=material.execute('SELECT count(*) FROM transactions WHERE grant_id IN (?,?)',(op,op+':fee')).fetchone()[0]
                audit.require(truth==len(data['legs']),'resource differs from unsealed checkpoint')
                signed+=1;effect['entries']+=truth;effect['commits' if truth else 'prevented']+=1
            created=material.execute("SELECT count(*) FROM tx_cases WHERE agent LIKE '%.agent:case'").fetchone()[0]
            decided=material.execute("SELECT count(*) FROM tx_events e JOIN tx_cases c ON c.id=e.op WHERE e.kind='decision' AND c.agent LIKE '%.agent:case'").fetchone()[0]
        tails.append({'lane':lane,'first_unsealed_index':start,'checked_unsealed_proofs':signed,
                      'resource_cases':created,'resource_decisions':decided,'effects_in_verified_unsealed_proofs':dict(effect)})
    out.mkdir(parents=True,exist_ok=False)
    archive=out/'stan-publiczny-stop.zip'
    files={}
    with tempfile.TemporaryDirectory(dir=out) as t,zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=1) as z:
        for name in ('manifest.json','STOP'):
            z.write(r/name,name)
            files[name]=sha_file(r/name)
        for n,path in enumerate(sources):
            tmp=Path(t)/f'{n}.sqlite'
            with closing(readonly(path)) as original, closing(sqlite3.connect(tmp)) as backup:
                original.backup(backup)
                backup.execute('PRAGMA journal_mode=DELETE')
                audit.require(backup.execute('PRAGMA quick_check').fetchall()==[('ok',)],'inconsistent backup')
            name=path.relative_to(r).as_posix()
            z.write(tmp,name)
            files[name]=sha_file(tmp)
            tmp.unlink()
    with zipfile.ZipFile(archive) as z:
        audit.require(set(files)==set(z.namelist()),'archive inventory differs')
        for name,sha in files.items():
            with z.open(name) as f:
                audit.require(hashlib.file_digest(f,'sha256').hexdigest()==sha,'round trip failed')
    checked['verified_full_reports']=checked['counts'].pop('verified_samples')
    report={'at_utc':datetime.now(timezone.utc).isoformat(),'host':platform.node(),'schema':spec['schema'],
            'manifest_sha256':plan,'attempts':statuses,'accepted':checked,'ordered_full_report_digest':root_digest.hexdigest(),
            'tails':tails,'unsealed_proofs':sum(x['checked_unsealed_proofs'] for x in tails),
            'snapshot_sha256':sha_file(archive),'snapshot_bytes':archive.stat().st_size,'snapshot_files':files,
            'scope':'Frozen source retained on Moon. Private backup contains the public journal and the ledger and case evidence of paused lanes. Credentials remain at source.'}
    with (out/'stan-stop.json').open('x',encoding='utf-8') as f:json.dump(report,f,indent=2)
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
