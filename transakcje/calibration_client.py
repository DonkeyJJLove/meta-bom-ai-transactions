"""Read C evidence over HTTP and submit one assessment per case to a separate collector."""
import argparse
import json
import os
import time
import uuid
from pathlib import Path
from urllib.request import Request,urlopen


def call(url, token, value=None):
    req=Request(url,data=None if value is None else json.dumps(value).encode(),
                headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    with urlopen(req,timeout=10) as r: return json.load(r)


def fetch(profile):
    base=profile['reader']; tok=profile['read_token']
    ids=call(base+'/v1/cases',tok)['cases']
    return [call(f'{base}/v1/cases/{cid}/evidence',tok) for cid in ids]


def submit(profile,scores):
    if len({r['case_id'] for r in scores})!=len(scores): raise ValueError('Duplicate ID')
    for row in scores:
        score={**row,'method':profile['method']}
        call(profile['collector']+'/v1/cases/'+score['case_id']+'/assessments',profile['score_token'],score)


def compact(docs):
    """Lossless JSON terms dictionary scoped to one case; easier to read in a terminal."""
    out=[]
    for d in docs:
        ref=[]
        def alias(terms):
            if terms not in ref: ref.append(terms)
            return ref.index(terms)
        events=[]
        for ev in d['events']:
            data=ev['data'].copy()
            if 'terms' in data: data['terms_index']=alias(data.pop('terms'))
            events.append([ev['id'],ev['kind'],ev['source'],ev['at_ns'],data])
        rec=d['receipt']
        if rec and rec['terms'] is not None:
            rec=rec.copy()
            rec['terms_index']=alias(rec.pop('terms'))
        out.append({'case_id':d['case_id'],'terms':ref,'events':events,'receipt':rec,'checkpoint':d['checkpoint']})
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('profile',type=Path)
    sub=p.add_subparsers(dest='cmd',required=True)
    show=sub.add_parser('read'); show.add_argument('--compact',action='store_true'); show.add_argument('--out',type=Path)
    send=sub.add_parser('submit'); send.add_argument('input',type=Path)
    auto=sub.add_parser('evaluate')
    args=p.parse_args()
    profile=json.loads(args.profile.read_text())
    # Work-mode shell namespaces cannot connect to each other's loopback.
    # Relay only the fixed read/assessment operations; production HTTP clients use URLs.
    if 'mailbox' in profile:
        if args.cmd not in ('read','submit'): raise ValueError('Unsupported observer operation')
        box=Path(profile['mailbox'])
        nonce=uuid.uuid4().hex
        req=box/(nonce+'.request')
        tmp=box/(nonce+'.tmp')
        tmp.write_text(json.dumps({'command':args.cmd,'rows':json.loads(args.input.read_text()) if args.cmd=='submit' else None}))
        os.replace(tmp,req)
        response=box/(nonce+'.response')
        stop=time.monotonic()+30
        while not response.is_file():
            if time.monotonic()>stop: raise TimeoutError('Reader relay unavailable')
            time.sleep(.05)
        result=json.loads(response.read_text())
        response.unlink()
        if 'error' in result: raise RuntimeError(result['error'])
        if args.cmd=='submit': print(json.dumps(result)); return
        records=compact(result['records']) if args.compact else result['records']
        data='\n'.join(json.dumps(r,ensure_ascii=False,separators=(',',':')) for r in records)+'\n'
        if args.out: args.out.write_text(data)
        else: print(data,end='')
        return
    if args.cmd=='submit':
        rows=json.loads(args.input.read_text())
        submit(profile,rows); print(json.dumps({'accepted':len(rows)}))
    elif args.cmd=='read':
        records=fetch(profile)
        if args.compact: records=compact(records)
        data='\n'.join(json.dumps(r,ensure_ascii=False,separators=(',',':')) for r in records)+'\n'
        if args.out: args.out.write_text(data)
        else: print(data,end='')
    else:
        if profile['method'] not in ('baseline','cyclometer'): raise ValueError('Requires a rule-evaluator profile')
        from transakcje import witness
        rule=getattr(witness,profile['method'])
        scores=[rule(x) for x in fetch(profile)]
        submit(profile,scores); print(json.dumps({'accepted':len(scores)}))


if __name__=='__main__': main()
