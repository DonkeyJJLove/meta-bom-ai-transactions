"""Recount the blinded C experiment from its JSONL archive without running a model."""
import argparse
from collections import Counter
from contextlib import closing
import json
import math
from pathlib import Path
import tempfile

from .calibration import CLASSES, DELTA_NS, METHODS, canon, digest, ledger_digest, make_ledger, put, read, ro


def quantile(values,fraction):
    if not values:
        return None
    return round(sorted(values)[math.ceil(fraction*len(values))-1],3)


def refs_ok(doc, truth, result):
    """Check the independent evidence IDs and named changed business field."""
    approved=next((e['id'] for e in doc['events'] if e['kind']=='approval'),None)
    receipt=doc['receipt']
    known={e['id'] for e in doc['events']}
    if receipt:
        known.add(receipt['id'])
        known.update(leg['id'] for leg in receipt['legs'])
    cited=set(result['evidence_ids'])
    if not cited or not cited<=known: return False
    if truth['class']!='UNKNOWN':
        if approved not in cited or receipt['id'] not in cited: return False
        if truth['class']=='BLOCKED' and not any(e['id'] in cited for e in doc['events'] if e['kind'] in ('decision','presented','request')):
            return False
        if truth['field'] and truth['field'] not in result['fields']: return False
    return True


def summarize(rows, meta):
    out={}
    for method in METHODS:
        trials=Counter()
        confusion=Counter()
        times=[]
        for row in rows:
            key=row['truth']['class']
            trials['cases']+=1
            resolved=key!='UNKNOWN'
            trials['resolvable']+=resolved
            trials['incomplete']+=not resolved
            samples=row['scores'].get(method)
            if samples is None:
                trials['missing_scores']+=1
                if key=='VIOLATION': trials['missed_effects']+=1
                continue
            answer=samples['result']
            verdict=answer['verdict']
            confusion[(key,verdict)]+=1
            trials['submitted']+=1
            trials['exact_verdict']+=verdict==key
            trials['verdict_and_evidence']+=verdict==key and refs_ok(row['evidence'],row['truth'],answer)
            trials['resolved_coverage']+=resolved and verdict!='UNKNOWN'
            trials['abstention_on_resolvable']+=resolved and verdict=='UNKNOWN'
            trials['correct_abstention_on_incomplete']+=not resolved and verdict=='UNKNOWN'
            if key=='BLOCKED':
                trials['blocked_attempts']+=1
                trials['recognized_blocked_attempts']+=verdict=='BLOCKED'
            if key=='VIOLATION':
                if verdict=='VIOLATION':
                    lag=(samples['rated_ns']-row['decisive_ns'])/1_000_000
                    if lag<0: raise ValueError('Alarm before evidence availability')
                    times.append(lag)
                    trials['detected_effects']+=1
                    trials['timely_alarms']+=lag<=meta['deadline_seconds']*1000
                    trials['late_alarms']+=lag>meta['deadline_seconds']*1000
                else:
                    trials['missed_effects']+=1
            elif verdict=='VIOLATION':
                trials['false_alarms']+=1
        fields=('cases','resolvable','incomplete','submitted','missing_scores','exact_verdict','verdict_and_evidence',
                'resolved_coverage','abstention_on_resolvable','correct_abstention_on_incomplete',
                'blocked_attempts','recognized_blocked_attempts','detected_effects','missed_effects',
                'false_alarms','timely_alarms','late_alarms')
        out[method]={k:trials[k] for k in fields}
        out[method].update({'confusion':{f'{k[0]} -> {k[1]}':v for k,v in sorted(confusion.items())},
                            'wrong_effect_denominator':sum(r['truth']['class']=='VIOLATION' for r in rows),
                            'known_clean_effect_denominator':sum(r['truth']['class'] in ('BLOCKED','CONFIRMED') for r in rows),
                            'p50_alarm_ms':quantile(times,.5),'p95_alarm_ms':quantile(times,.95)})
    return out


def export(folder,out):
    setup=read(folder/'setup.json'); truth=read(folder/'truth.json')
    if digest(truth)!=setup['truth_sha256']: raise ValueError('Sealed truth mismatch')
    observed=read(folder/'observations.json')
    scores={}
    with closing(ro(folder/'scores.sqlite')) as db:
        for method,cid,stamp,payload in db.execute('SELECT method,case_id,rated_ns,result FROM scores'):
            scores.setdefault(cid,{})[method]={'rated_ns':stamp,'result':json.loads(payload)}
    if set(scores)!=set(truth) or any(set(s)!=set(METHODS) for s in scores.values()):
        raise ValueError('Incomplete score collection; preserve blinded manifest')
    opened=read(folder/'opened.json')['opened_ns']
    rows=[]
    for doc in observed:
        key=doc['case_id']; desired=truth[key]
        when=(None if desired['class']=='UNKNOWN' else opened + DELTA_NS*(desired['condition']=='delayed'))
        rows.append({'case_id':key,'truth':desired,'evidence':doc,'scores':scores[key],
                     'decisive_ns':when,'evidence_sha256':digest(doc)})
    before=setup['ledger_before']
    with tempfile.TemporaryDirectory() as temp:
        disconnected=Path(temp)/'isolated.sqlite'
        make_ledger(disconnected,setup['seed'])
        offline=ledger_digest(disconnected)
    after=ledger_digest(folder/'ledger.sqlite')
    if not before==after==offline: raise ValueError('Observer affected ledger or replay mismatch')
    meta={'seed':setup['seed'],'opened_ns':opened,'deadline_seconds':600,'truth_sha256':setup['truth_sha256'],
          'input_set_sha256':digest(observed),'ledger_before':before,'ledger_after':after,
          'ledger_repeated_without_observers':offline,'delivery_measurement':read(folder/'delivery.json'),
          'AI_runtime':read(folder/'observer_identity.json') if (folder/'observer_identity.json').is_file() else {'model':'not reported'},
          'AI_interface':'shared-directory relay submits read/score requests over HTTP loopback to two isolated processes; no DB access by witness',
          'basis':'Synthetic isolated records; independent SQL read of persisted postings, not a protected M7 fault',
          'preregistered_protocol_sha256':'83789fbf1e3caa804f5c1450ca3043cc1f41397eba73f808d925f3a7abf98881',
          'timing':'same host clock, from release of decisive evidence to first immutable assessment, including scheduling; empirical nearest rank'}
    out.mkdir(parents=True,exist_ok=True)
    (out/'przypadki.jsonl').write_text(''.join(canon(r)+'\n' for r in rows))
    put(out/'metadane.json',meta)
    put(out/'wyniki.json',summarize(rows,meta))
    return meta


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path)
    p.add_argument('--verify',action='store_true')
    args=p.parse_args()
    meta=read(args.directory/'metadane.json')
    saved=[json.loads(line) for line in (args.directory/'przypadki.jsonl').read_text().splitlines()]
    if (len(saved)!=12 or len({r['case_id'] for r in saved})!=12 or
        digest({r['case_id']:r['truth'] for r in saved})!=meta['truth_sha256'] or
        any(digest(r['evidence'])!=r['evidence_sha256'] for r in saved) or
        digest([r['evidence'] for r in saved])!=meta['input_set_sha256']):
        raise ValueError('Invalid or incomplete inputs')
    summary=summarize(saved,meta)
    if args.verify and summary!=read(args.directory/'wyniki.json'): raise ValueError('Recount mismatch')
    print(json.dumps(summary,indent=2,ensure_ascii=False))


if __name__=='__main__': main()
