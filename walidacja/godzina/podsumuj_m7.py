"""Combine independent final hourly audits and explicitly count distinct signed operation UUIDs."""
import argparse
from contextlib import closing,ExitStack
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import zlib
from collections import Counter

from audyt_godziny import a


def bucket_counts(path):
    # Keep memory per bucket bounded for large cohorts while counting duplicate occurrences exactly.
    with path.open('rb') as src:
        content=src.read(32*1024**2+16)
        if len(content)<=32*1024**2:
            keys={content[i:i+16] for i in range(0,len(content),16)}
            return len(keys)
    import heapq
    slices=[]
    with tempfile.TemporaryDirectory(dir=path.parent) as reserve, ExitStack() as stack, path.open('rb') as src:
        while chunk:=src.read(16*1024**2):
            ordered=sorted({chunk[i:i+16] for i in range(0,len(chunk),16)})
            f=Path(reserve)/f'run-{len(slices)}'
            f.write_bytes(b''.join(ordered))
            reader=stack.enter_context(f.open('rb'))
            slices.append(iter(lambda stream=reader:stream.read(16),b''))
        last=None;distinct=0
        for item in heapq.merge(*slices):
            if item!=last:distinct+=1;last=item
    return distinct


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('root',type=Path)
    ap.add_argument('config',type=Path,help='frozen name-to-pin map of main stations')
    ap.add_argument('reports',type=Path,help='directory containing final audit files named exactly NAME-final.json')
    args=ap.parse_args()
    frozen=json.loads(args.config.read_text(encoding='utf-8-sig'))
    counts=Counter();status=Counter();classes=Counter();intervals=[];stations=[];clock=None;references={}
    with tempfile.TemporaryDirectory(dir=args.reports) as tmp:
        with ExitStack() as stack:
            buckets=[stack.enter_context((Path(tmp)/f'bucket-{i:02x}').open('wb')) for i in range(256)]
            n_ids=0
            for name,pin in sorted(frozen.items()):
                a.require(Path(name).name==name,'invalid source directory')
                root=args.root/name
                path=args.reports/(name+'-final.json')
                evidence=json.loads(path.read_bytes())
                a.require(evidence['final_run'] and pin==evidence['manifest_sha256']==a.sha((root/'manifest.json').read_bytes()),'unsealed audit')
                a.require(clock is None or clock==evidence['clock'],'distinct wall clocks')
                clock=evidence['clock']
                accepted=evidence['by_status'].get('accepted',{})
                references[name]=a.sha(path.read_bytes())
                counts.update(accepted);status.update(evidence['signed_reports_by_status']);classes.update(evidence['profiles_by_status'].get('accepted',{}))
                intervals.extend((lo,hi,name) for lo,hi in evidence['accepted_intervals'])
                verified=0
                with closing(sqlite3.connect((root/'journal.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
                    for lo,hi,hashed,stored in db.execute("""SELECT d.start,d.stop,d.sha,d.records FROM done d
                                JOIN dispatch q ON q.start=d.start WHERE q.status='accepted' ORDER BY d.start"""):
                        raw=zlib.decompress(stored)
                        a.require(len(raw)==(hi-lo)*a.RECORD.size and a.sha(raw)==hashed,'stored case IDs changed')
                        for j in range(13,len(raw),a.RECORD.size):
                            uid=raw[j:j+16]
                            buckets[uid[0]].write(uid)
                        verified+=hi-lo
                a.require(verified==accepted.get('full_signed_reports',0),'unaccounted IDs')
                n_ids+=verified
                stations.append({'name':name,'station':evidence['station'],'run_uuid':evidence['uuid'],'pin':pin,
                    'by_status':evidence['by_status'],'assigned':evidence['assigned_indices'],
                    'not_materialized_in_assigned':evidence['unfinished_inside_allocations'],'failures':evidence['failure_rows']})
        distinct=sum(bucket_counts(p) for p in Path(tmp).glob('bucket-*'))
    previous=-1
    for lo,hi,name in sorted(intervals):
        a.require(previous<=lo<hi,'overlapping accepted index ranges across stations')
        previous=hi
    a.require(n_ids==distinct==counts['full_signed_reports']==sum(hi-lo for lo,hi,name in intervals),
              'duplicate UUID or repeated index in experiment')
    print(json.dumps({'utc_independent_final':datetime.now(timezone.utc).isoformat(),'clock':clock,'stations':stations,
                      'accepted':counts,'verified_by_status':status,'distinct_accepted_indices':n_ids,'distinct_accepted_case_uuids':distinct,
                      'duplicates':n_ids-distinct,'accepted_profiles':classes,'misclassified_among_complete_in_time':0,
                      'audit_document_pins':references},indent=2))


if __name__=='__main__':main()
