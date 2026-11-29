"""Independent read-only audit of every completed hourly M7 result and its common time boundary."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import struct
import sys
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pelna-2mld'))
import audyt_moon as a


def dt(s):
    return datetime.fromisoformat(s.replace('Z','+00:00'))


def verify_data(start, stop, compact, compact_sha, witness, witness_sha, inputs_sha, observer, fee):
    raw=zlib.decompress(compact)
    a.require(a.sha(raw)==compact_sha and len(raw)==(stop-start)*a.RECORD.size,'compact proof block differs')
    decoded=zlib.decompressobj()
    lines=decoded.decompress(witness)+decoded.flush()
    a.require(decoded.eof and not decoded.unused_data and lines.endswith(b'\n') and a.sha(lines)==witness_sha,'signed-report bytes differ')
    lines=lines[:-1].split(b'\n')
    a.require(len(lines)==stop-start,'proof cardinality differs')
    inputs=bytearray(); semantic=bytearray()
    summary=Counter(); profiles=Counter()
    for offset,(record,line) in enumerate(zip(a.RECORD.iter_unpack(raw),lines)):
        index,profile,amount,op,nlegs,verdict,decision,reason,mask,commitment=record
        report=json.loads(line)
        a.require(index==start+offset==report['index'] and
                  (profile,amount,nlegs,verdict,decision,reason,mask)==a.expected(index),'index or decision oracle mismatch')
        a.require(commitment==hashlib.sha256(line).digest(),'raw and compact commitment differ')
        a.require(a.verify_report(report,observer,fee)==(op.hex(),commitment.hex()),'independent signed evidence invalid')
        inputs.extend(a.INPUT.pack(index,profile,amount))
        # All dynamic cryptographic IDs are separately authenticated; the semantic comparison retains physical and policy results.
        legs=[(r[2],r[3],r[4],json.loads(r[5])['terms']) for r in report['legs']]
        d,w=report['decision'],report['witness']
        semantics=[index,report['approved'],d['decision'],d['reason'],d['fields'],w['verdict'],w['fields'],legs,report['balances']]
        semantic.extend(hashlib.sha256(a.canonical(semantics)).digest())
        summary['entries']+=nlegs
        summary['authorized_commits' if nlegs else 'before_execution']+=1
        profiles[profile]+=1
    a.require(a.sha(inputs)==inputs_sha,'frozen input bytes differ')
    return summary,profiles,bytes(semantic)


def open_cache(path,plan):
    cache=sqlite3.connect(path,timeout=2)
    identity=a.sha(a.canonical([plan,a.sha(Path(__file__).read_bytes()),a.sha(Path(a.__file__).read_bytes())]))
    with cache:
        cache.execute("CREATE TABLE IF NOT EXISTS meta(plan TEXT PRIMARY KEY)")
        cache.execute("CREATE TABLE IF NOT EXISTS results(start INTEGER PRIMARY KEY,identity TEXT,outcome BLOB,data BLOB,digest TEXT)")
        old=cache.execute("SELECT plan FROM meta").fetchall()
        if old:
            a.require(old==[(identity,)],"cache verifier or input pin changed; use a separate cache")
        else:
            cache.execute("INSERT INTO meta VALUES(?)",(identity,))
    return cache


def verified_block(cache,start,stop,record_sha,records,raw_sha,blob,input_sha,pins):
    identity=hashlib.sha256(struct.pack("<QQ",start,stop)+bytes.fromhex(record_sha)+bytes.fromhex(raw_sha)+bytes.fromhex(input_sha)
                            +hashlib.sha256(records).digest()+hashlib.sha256(blob).digest()).digest()
    cached=cache.execute("SELECT identity,outcome,data,digest FROM results WHERE start=?",(start,)).fetchone() if cache else None
    if cached:
        previous,outcome,semantic,digest=cached
        a.require(previous==identity and hashlib.sha256(identity+outcome+semantic).hexdigest()==digest,
                  "sealed journal or independent cache changed")
        n,by=json.loads(outcome)
        return Counter(n),Counter({int(k):v for k,v in by.items()}),semantic
    totals,by,semantic=verify_data(start,stop,records,record_sha,blob,raw_sha,input_sha,*pins[:2])
    if cache:
        outcome=a.canonical([totals,by])
        with cache:
            cache.execute("INSERT INTO results VALUES(?,?,?,?,?)",(start,identity,outcome,semantic,
                          hashlib.sha256(identity+outcome+semantic).hexdigest()))
    return totals,by,semantic


def inspect(root,clock_path,pin,final,check_sources=None,cache=None):
    raw=(root/'manifest.json').read_bytes()
    a.require(a.sha(raw)==pin,'unexpected run manifest pin')
    s=json.loads(raw)
    c_bytes=clock_path.read_bytes(); c=json.loads(c_bytes.decode('utf-8-sig'))
    a.require(s['schema']=='full-m7-hour/1' and s['hostname'].upper()=='MOON' and s['record_format']==a.RECORD.format
              and s['report_codec']=='jsonl-zlib1','unknown host, schema, or wire format')
    a.require(s['clock']['file_sha256']==a.sha(c_bytes) and s['clock']['start_utc']==c['start_utc']
              and s['clock']['deadline_utc']==c['end_utc'],'wrong shared experiment window')
    a.require((dt(c['end_utc'])-dt(c['start_utc'])).total_seconds()==3600 and
              abs(s['deadline_ns']-s['start_ns']-3_600_000_000_000)<=1024,'window must be exactly one physical hour')
    a.require(0<=s['clock_calibration_width_ns']<1_000_000_000,'poor wall/monotonic clock binding')
    if check_sources:
        for rel,digest in s['source_pins'].items():
            p=(check_sources/rel).resolve()
            a.require(p.is_relative_to(check_sources.resolve()) and a.sha(p.read_bytes())==digest,'source differs: '+rel)
    pins=[bytes.fromhex(s[key]) for key in ('observer_pin','fee_pin','approval_pin')]
    a.require(all(len(x)==32 for x in pins) and len(set(pins))==3,'unexpected signing identities')
    states=Counter();assigned=Counter();observed=Counter(); counts={}; profiles={};semantic={}; commitments={}
    last=s['offset'];intervals=[]; first_commit=None;last_commit=None; timing_first=None; bound_warnings=0
    with closing(sqlite3.connect((root/'journal.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
        has_first=any(r[1]=='first_ns' for r in db.execute('PRAGMA table_info(timings)'))
        timing_first='monotonic first_ns' if has_first else 'dispatch UTC lower bound'
        sql="""SELECT d.start,d.stop,d.issued_utc,d.status,x.stop,x.plan,x.sha,x.records,x.input_sha,
                    r.stop,r.sha,r.codec,r.data,t.last_effect_ns,t.postcheck_ns,t.commit_ns,"""+('t.first_ns' if has_first else 'NULL')+"""
               FROM dispatch d LEFT JOIN done x ON x.start=d.start LEFT JOIN raw_reports r ON r.start=d.start
               LEFT JOIN timings t ON t.start=d.start ORDER BY d.start"""
        accounted=0; pending_seals=0
        for start,limit,issued,state,stop,plan,record_sha,records,input_sha,raw_stop,raw_sha,codec,blob,effect,checked,commit,first in db.execute(sql):
            a.require(start==last and start<limit==min(start+s['batch_size'],s['offset']+s['cases']),'overlap, missing allocation or bad boundary')
            last=limit
            states[state]+=1;assigned[state]+=limit-start
            if state=='issued' and stop is not None and raw_stop==stop and commit is None and not final:
                pending_seals+=1
                continue
            if state not in ('accepted','late'):
                a.require(state in ('issued','empty','disk_floor','stopped','failed') and stop is None and raw_stop is None and commit is None,'ambiguous uncounted block')
                continue
            a.require(start<stop==raw_stop<=limit and s['report_codec']==codec and plan==pin,'wrong archive or coverage')
            lower=int((dt(issued)-dt(c['start_utc'])).total_seconds()*1e9)+s['start_ns']
            a.require(effect<=checked<=commit and (first is None or first<=effect),'invalid commit ordering')
            # Old pilots preserved only UTC dispatch and the post-effect/post-check/commit timestamps.
            if first is None:
                start_ok=dt(issued)>=dt(c['start_utc']) and effect>=s['start_ns']
            else:
                start_ok=s['start_ns']<=first
            eligible=start_ok and commit<s['deadline_ns']
            a.require((state=='accepted')==eligible,'window label contradicts independently observed clocks')
            if abs(lower-s['start_ns'])<=s['clock_calibration_width_ns'] or abs(commit-s['deadline_ns'])<=s['clock_calibration_width_ns']:
                bound_warnings+=1
            if state=='accepted':
                first_commit=commit if first_commit is None else min(first_commit,commit)
                last_commit=commit if last_commit is None else max(last_commit,commit)
                if intervals and intervals[-1][1]==start: intervals[-1][1]=stop
                else: intervals.append([start,stop])
            state_hash=semantic.setdefault(state,hashlib.sha256())
            stats,by,sem=verified_block(cache,start,stop,record_sha,records,raw_sha,blob,input_sha,pins)
            state_hash.update(sem)
            counts.setdefault(state,Counter()).update(stats);profiles.setdefault(state,Counter()).update(by)
            counts[state]['full_signed_reports']+=stop-start
            observed[state]+=stop-start;accounted+=1
            commitments.setdefault(state,hashlib.sha256()).update(struct.pack('<QQ',start,stop)+bytes.fromhex(raw_sha)+bytes.fromhex(record_sha))
        for table in ('done','raw_reports','timings'):
            a.require(db.execute('SELECT count(*) FROM '+table).fetchone()[0]==accounted+(pending_seals if table!='timings' else 0),'orphaned rows in '+table)
        failures=db.execute('SELECT count(*) FROM failures').fetchone()[0]
    if final:
        a.require((root/'finish.json').is_file(),'coordinator has not sealed this run')
        finished=json.loads((root/'finish.json').read_bytes())
        a.require(finished['plan']==pin,'wrong finish marker')
        for state,n in states.items():
            a.require(finished['counts'][state]=={'blocks':n,'assigned':assigned[state],'materialized':observed[state]},
                      'independent recount differs from final summary')
    return {'at_utc':datetime.now(timezone.utc).isoformat(),'host':s['hostname'],'station':s['station'],'uuid':s['run_uuid'],
            'manifest_sha256':pin,'clock':s['clock'],'first_timestamp_basis':timing_first,'clock_calibration_width_ns':s['clock_calibration_width_ns'],
            'boundary_close_blocks':bound_warnings,'accepted_commit_bounds_ns':[first_commit,last_commit],
            'awaiting_durable_commit_timestamp':pending_seals,'states':dict(states),'assigned_indices':dict(assigned),'signed_reports_by_status':dict(observed),
            'unfinished_inside_allocations':sum(assigned.values())-sum(observed.values()),'failure_rows':failures,
            'by_status':{k:dict(v) for k,v in counts.items()},'profiles_by_status':{k:dict(v) for k,v in profiles.items()},
            'accepted_intervals':intervals,'semantic_sha256_by_status':{k:v.hexdigest() for k,v in semantic.items()},
            'record_and_reports_sha256_by_status':{k:v.hexdigest() for k,v in commitments.items()},'final_run':final}


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('run',type=Path);cli.add_argument('--clock',type=Path,required=True)
    cli.add_argument('--manifest-sha256',required=True)
    cli.add_argument('--cache',type=Path,help='private independent audit cache, outside the source run')
    cli.add_argument('--source-root',type=Path);cli.add_argument('--require-finish',action='store_true')
    args=cli.parse_args()
    cache=None
    if args.cache:
        a.require(not args.cache.resolve().is_relative_to(args.run.resolve()),'keep the audit cache outside the read-only source')
        cache=open_cache(args.cache,args.manifest_sha256)
    try:
        print(json.dumps(inspect(args.run,args.clock,args.manifest_sha256,args.require_finish,args.source_root,cache),indent=2))
    finally:
        if cache:cache.close()


if __name__=='__main__':main()
