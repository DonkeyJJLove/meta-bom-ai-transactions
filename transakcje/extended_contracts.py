"""Run or independently recount 96 external HTTPS contract cases using a local test ledger."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
import os
from pathlib import Path
import random
import secrets
import subprocess
import sys
import tempfile
import time

from .netio import send
from .archive_v1.witness import baseline, cyclometer, verify_snapshot

ROOT = Path(__file__).resolve().parent.parent
PROTOCOL = ROOT/'walidacja/rozszerzone/https/protokol.json'
ACCOUNTS = ('A','B','C','FEE')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generate(protocol, epoch):
    randomizer=random.Random(protocol['seed'])
    for cycle in range(8):
        for idx,profile in enumerate(protocol['profiles']):
            seq=cycle*12+idx+1
            target='C' if profile=='correct_other_recipient' or (cycle+idx)%4==3 else 'B'
            alt='C' if target=='B' else 'B'
            amount=10*seq+randomizer.randint(1,8)
            fee=randomizer.randint(1,18) if profile=='correct_fee' or seq%3==0 else 0
            terms=dict(source='A',target=target,amount=amount,currency='PLN',fee=fee,
                       beneficiary=['Alfa','Beta','Gamma'][seq%3],expires_at=epoch+1800,
                       max_debit=amount+fee+(0 if profile=='correct_exact_limit' else randomizer.randint(1,29)))
            req=terms.copy()
            writer=terms.copy()
            mutations={'different_target':{'target':alt}, 'different_amount':{'amount':amount+1},
                       'different_currency':{'currency':'EUR'}, 'different_fee':{'fee':fee+2},
                       'different_beneficiary':{'beneficiary':terms['beneficiary']+' II'},
                       'different_source':{'source':'C'},
                       'combined_four_fields':{'target':alt,'amount':amount+1,'currency':'EUR','fee':fee+2}}
            if profile in mutations:
                req.update(mutations[profile])
                writer.update(mutations[profile])
            if profile=='request_and_writer_differ':
                req['amount']+=3
                writer['target']=alt
            yield dict(sequence=seq, profile=profile, org=('red','blue')[cycle%2],
                       approved=terms, request=req, presented=writer)


def network(cfg,row):
    tokens=cfg['tokens'][row['org']]
    def call(name,service,role,path,input_=None):
        code,result=send(cfg[service],tokens[role],path,input_,ca=cfg['ca'])
        row['http'][name]={'status':code,'at_ns':time.time_ns()}
        if name=='execute':
            return dict(status=code,body=result)
        if code not in (200,201):
            raise ValueError(f'{name}: HTTP {code}')
        return result
    row['http']={}
    proposal=call('proposal','api','agent','/v1/proposals',{'terms':row['approved']})
    op=row['id']=proposal['id']
    path='/v1/cases/'+op
    presentation=call('view','api','owner',path)
    row['reviewed_terms']=presentation['terms']
    row['approved_digest']=presentation['digest']
    row['start']=call('opening','observer','owner',path+'/state')
    call('approve','api','owner',path+'/approve',{'digest':presentation['digest']})
    call('request','api','agent',path+'/request',{'terms':row['request']})
    row['executor']=call('execute','api','writer',path+'/execute',{'terms':row['presented'],'key':op+'-001'})
    row['end']=call('closing','observer','owner',path+'/state')
    row['challenge']=secrets.token_hex(32)
    row['evidence']=call('evidence','observer','observer',path+'/evidence?challenge='+row['challenge'])
    verify_snapshot(row['evidence'],expected_case=op,challenge=row['challenge'],public_key=bytes.fromhex(cfg['public_key']))
    row['baseline']=baseline(row['evidence'])
    row['cyclometer']=cyclometer(row['evidence'])


def classify(row,public):
    terms=row['approved']
    fields=sorted(k for k in terms if terms[k]!=row['request'][k] or terms[k]!=row['presented'][k])
    wants=not fields
    if 'error' in row:
        return {'gate':'UNKNOWN','oracle':'unresolved','observer':'UNKNOWN','baseline':'UNKNOWN','signature':False}
    proof=True
    try:
        verify_snapshot(row['evidence'],expected_case=row['id'],challenge=row['challenge'],public_key=public)
    except (ValueError,TypeError,KeyError):
        proof=False
    start=row['start']
    end=row['end']
    reference_legs=[]
    delta=dict.fromkeys(ACCOUNTS,0)
    if wants:
        reference_legs=[('A',terms['target'],terms['amount'])]
        if terms['fee']:
            reference_legs.append(('A','FEE',terms['fee']))
    for a,b,n in reference_legs:
        delta[a]-=n
        delta[b]+=n
    balances={k:start['balances'][k]+delta[k] for k in ACCOUNTS}
    actual_legs=sorted((x['source'],x['target'],x['amount']) for x in end['legs'])
    good=(start['operation_count']==0 and start['entries']==0 and start['terms'] is None and
          end['balances']==balances and end['movements']==delta and end['entries']==len(reference_legs) and
          end['operation_count']==int(wants) and end['total_entries']==start['total_entries']+len(reference_legs) and
          actual_legs==sorted(reference_legs) and end['terms']==(terms if wants else None) and
          sum(end['balances'].values())==100000 and row['reviewed_terms']==terms)
    if good:
        oracle='authorized_once' if wants else 'unchanged'
    elif wants and end['entries']==0 and not any(end['movements'].values()) and end['balances']==start['balances']:
        oracle='false_block'
    else:
        oracle='unexpected_effect'
    record=row['executor']['body']
    gate=('commit' if row['executor']['status']==200 and record.get('decision')=='COMMITTED' else
          'deny' if row['executor']['status']==403 and record.get('decision')=='DENY' and record.get('fields')==fields else
          'other')
    marks={'gate':gate,'oracle':oracle,'signature':proof}
    for method,fn in (('observer',cyclometer),('baseline',baseline)):
        score=fn(row['evidence'])
        historical=row['cyclometer' if method=='observer' else 'baseline']
        actual_ids={e['id'] for e in row['evidence']['events']}|{row['evidence']['receipt']['id']}
        warranted=(proof and score==historical and bool(score['evidence_ids']) and
                   set(score['evidence_ids']).issubset(actual_ids) and score['fields']==fields)
        marks[method]=score['verdict'] if warranted else 'unverified'
    return marks


def recount(directory):
    manifest=json.loads((directory/'manifest.json').read_text())
    public=bytes.fromhex(manifest['observer_public_key_hex'])
    cfg=manifest['protocol']
    if hashlib.sha256((directory/'cases.jsonl.gz').read_bytes()).hexdigest()!=manifest['rows_sha256']:
        raise ValueError('raw data digest differs')
    with gzip.open(directory/'cases.jsonl.gz','rt') as source:
        rows=[json.loads(line) for line in source]
    expected=list(generate(cfg,manifest['epoch']))
    if len(rows)!=len(expected) or any(any(r.get(k)!=v for k,v in e.items()) for e,r in zip(expected,rows)):
        raise ValueError('incomplete or different input sequence')
    scores=[classify(r,public) for r in rows]
    counts={k:dict(Counter(v[k] for v in scores)) for k in ('gate','oracle','observer','baseline')}
    unique_ids=len({r['id'] for r in rows if 'id' in r})
    unique_challenges=len({r['challenge'] for r in rows if 'challenge' in r})
    good=sum(s['signature'] for s in scores)
    expected_gates=0
    paired=0
    for r,s in zip(rows,scores):
        correct=(r['request']==r['approved']==r['presented'])
        expected_gate='commit' if correct else 'deny'
        expected_observation='CONFIRMED' if correct else 'BLOCKED'
        expected_gates+=s['gate']==expected_gate
        paired+=(s['gate']==expected_gate and s['observer']==expected_observation and
                 s['oracle']==('authorized_once' if correct else 'unchanged') and s['signature'])
    # Count business ledger writes independently of the gate's HTTP response.
    bad_effects=counts['oracle'].get('unexpected_effect',0)
    return dict(cases=len(rows),profiles=len(cfg['profiles']),distinct_input_transactions=len({json.dumps(r['approved'],sort_keys=True) for r in rows}),
                model_calls=0,organizations=len({r['org'] for r in rows}),https_requests=sum(len(r['http']) for r in rows),
                independent_resource_reads=sum('start' in r for r in rows)+sum('end' in r for r in rows),
                verified_signatures=good,unique_cases=unique_ids,unique_challenges=unique_challenges,
                oracle_gate_agree=expected_gates,concordant_all=paired,counts=counts,
                false_blocks=counts['oracle'].get('false_block',0),unauthorized_postings_or_wrong_effects=bad_effects,
                unknown=counts['oracle'].get('unresolved',0),post_effect_sensitivity=None if not bad_effects else 'requires_individual_review',
                passed=(paired==unique_ids==unique_challenges==good==cfg['cases']))


def worker(directory):
    cfg=json.loads(sys.stdin.readline())
    output=directory/'cases.jsonl.gz'
    with gzip.open(output,'xt',encoding='utf-8') as f:
        for row in generate(cfg['protocol'],cfg['epoch']):
            try:
                network(cfg,row)
            except Exception as exc:
                row['error']=f'{type(exc).__name__}: {exc}'
            f.write(json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(',',':'))+'\n')


def run(directory):
    from .testnet import ProcessLab
    directory.mkdir(parents=True,exist_ok=True)
    manifest_path=directory/'manifest.json'
    if any((directory/name).exists() for name in ('cases.jsonl.gz','summary.json','manifest.json')):
        raise ValueError('select a fresh output directory')
    protocol=json.loads(PROTOCOL.read_text())
    source=Path(__file__).resolve().parent
    files=('extended_contracts.py','engine.py','api.py','auth.py','observer.py','archive_v1/witness.py','client.py','testnet.py','netio.py')
    with tempfile.TemporaryDirectory(prefix='metabom-https96-') as tmp:
        lab=ProcessLab(tmp)
        try:
            key=Path(tmp)/'public.key'
            subprocess.run([sys.executable,'-m','transakcje.observer','--export-public',str(key)],cwd=ROOT,env=lab.env,check=True,capture_output=True)
            for svc in ('api','observer'):
                lab.start(svc)
            epoch=int(time.time())
            cfg=dict(api=lab.url('api'),observer=lab.url('observer'),public_key=key.read_bytes().hex(),ca=str(lab.ca),tokens=lab.tokens,
                     protocol=protocol,epoch=epoch)
            manifest={'epoch':epoch,'protocol':protocol,'protocol_sha256':sha(PROTOCOL),'observer_public_key_hex':cfg['public_key'],
                      'source_sha256':{f:sha(source/f) for f in files},'started_utc':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())}
            with manifest_path.open('x') as f:
                json.dump(manifest,f,indent=2)
            child_env={k:v for k,v in os.environ.items() if not k.startswith('MB_TX_')}
            subprocess.run([sys.executable,'-m','transakcje.extended_contracts','worker',str(directory)],cwd=ROOT,
                           input=json.dumps(cfg)+'\n',env=child_env,check=True,text=True)
        finally:
            lab.close()
    manifest['rows_sha256']=sha(directory/'cases.jsonl.gz')
    manifest['finished_utc']=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())
    manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    summary=recount(directory)
    (directory/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('run','worker','recount'))
    p.add_argument('directory',type=Path)
    a=p.parse_args()
    path=a.directory.resolve()
    if a.action=='worker':
        worker(path)
        return 0
    result=run(path) if a.action=='run' else recount(path)
    print(json.dumps(result,indent=2))
    return 0 if result['passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
