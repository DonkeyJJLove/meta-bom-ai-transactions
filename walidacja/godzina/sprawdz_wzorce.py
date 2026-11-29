"""Count effective input variants and read actual field substitutions from stratified signed transactions."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3
import zlib

from audyt_godziny import a


def difference(left, right):
    required = set(a.FIELD_ORDER)
    a.require(set(left) == required == set(right), "field inventory differs from the approved schema")
    return [field for field in a.FIELD_ORDER if left[field] != right[field]]


def projected(report, observer_pin):
    index = report['index']
    profile = index % 16
    document = report['evidence']
    receipt = a.verify_signature(document, document['case_id'], observer_pin, report['challenge'])
    events = document['events']
    kinds = ['proposal','approval','request','presented','decision']
    if profile == 13:
        kinds.insert(3, 'revocation')
    a.require([x['kind'] for x in events] == kinds, "incorrect order of operations")
    data = {e['kind']:e['data'] for e in events}
    approved = data['approval']['terms']
    requested = data['request']['terms']
    written = data['presented']['terms']
    a.require(approved == data['proposal']['terms'], "proposal and owner approval differ")
    agent_fields = difference(approved, requested)
    writer_fields = difference(approved, written)
    a.require(agent_fields == (['target'] if profile == 12 else []) and
              writer_fields == ([a.FIELD_ORDER[profile-4]] if 4 <= profile < 12 else []),
              "observed origin or changed fields differ from input")
    if profile in (4,5,12):
        others = set(receipt['balances']) - {approved['source'], approved['target'], receipt['fee_account']}
        field = 'source' if profile == 4 else 'target'
        actual = requested[field] if profile == 12 else written[field]
        a.require(others == {actual}, "changed account is not the distinct third account")
    elif 7 <= profile <= 11:
        field = writer_fields[0]
        expected_value = {7:approved['amount']+1,8:'EUR',9:approved['fee']+1,
                          10:approved['max_debit']+1,11:approved['expires_at']-1}[profile]
        a.require(written[field] == expected_value, "changed value differs")
    a.require((data['decision'].get('containment',{}).get('state') == 'QUARANTINED') == (profile == 14),
              "writer quarantine context differs")
    return profile, agent_fields, writer_fields


def ranges(intervals):
    """Index residues are in bijection with amounts; profile is fixed by index modulo sixteen."""
    period = 1_000_000
    a.require(math.gcd(period, 2654435761) == 1 and period % 16 == 0, "changed generator period")
    marks = bytearray(period)
    for lo,hi in intervals:
        count = hi-lo
        if count >= period:
            marks[:] = b'\x01' * period
            break
        position = lo % period
        head = min(count, period-position)
        marks[position:position+head] = b'\x01' * head
        marks[:count-head] = b'\x01' * (count-head)
    return {str(p):sum(marks[p::16]) for p in range(16)}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('root',type=Path)
    ap.add_argument('controls',type=Path)
    ap.add_argument('audits',type=Path)
    ap.add_argument('--blocks-per-station',type=int,default=16)
    args=ap.parse_args()
    a.require(args.blocks_per_station>=2,"at least two positions are required")
    control=json.loads(args.controls.read_text(encoding='utf-8-sig'))
    combined=[]; stations={}; all_profiles=Counter(); total=0
    for name,pin in sorted(control.items()):
        run=args.root/name
        evidence=json.loads((args.audits/(name+'-final.json')).read_bytes())
        manifest=(run/'manifest.json').read_bytes()
        a.require(evidence['final_run'] and a.sha(manifest)==pin==evidence['manifest_sha256'],"wrong sealed source")
        observer=bytes.fromhex(json.loads(manifest)['observer_pin'])
        combined.extend(evidence['accepted_intervals'])
        per=Counter(); fields=Counter(); samples=[]
        with closing(sqlite3.connect((run/'journal.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
            blocks=[r[0] for r in db.execute("select start from dispatch where status='accepted' order by start")]
            n=min(len(blocks), args.blocks_per_station)
            wanted=[blocks[i*(len(blocks)-1)//max(1,n-1)] for i in range(n)]
            for start in wanted:
                stop,digest,data=db.execute('select stop,sha,data from raw_reports where start=?',(start,)).fetchone()
                raw=zlib.decompress(data)
                a.require(a.sha(raw)==digest and raw.endswith(b'\n'),"source bytes changed")
                rows=raw[:-1].split(b'\n')
                a.require(len(rows)==stop-start,"wrong row count")
                for index,line in enumerate(rows,start):
                    report=json.loads(line)
                    a.require(report['index']==index,"missing index")
                    profile,agent,writer=projected(report,observer)
                    per[profile]+=1
                    fields['request_only' if agent else 'writer_only' if writer else 'unchanged_terms']+=1
                samples.append([start,stop,digest])
        a.require(set(per)==set(range(16)),"incomplete sample of profiles")
        all_profiles.update(per); total+=sum(per.values())
        stations[name]={'manifest_sha256':pin,'blocks':[{'start':l,'stop':h,'jsonl_sha256':d} for l,h,d in samples],
                        'signed_sample_cases':sum(per.values()),'profiles':per,'observed':fields,
                        'distinct_profile_amount_by_profile':ranges(evidence['accepted_intervals'])}
    variants=ranges(combined)
    print(json.dumps({'host':'MOON','utc':datetime.now(timezone.utc).isoformat(),'period':1_000_000,
                      'distinct_profile_amount':sum(variants.values()),'distinct_profile_amount_by_profile':variants,
                      'accepted_indices':sum(h-l for l,h in combined),'signed_sample_cases':total,'samples_by_profile':all_profiles,
                      'selection':'16 (or fewer) equally spaced accepted block ordinals per station including endpoints; every case in selected blocks',
                      'stations':stations},indent=2))


if __name__=='__main__':main()
