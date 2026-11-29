"""Verify a small exported SQLite snapshot from the three-model campaign, offline."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from transakcje import calibration, extended_calibration as lab, local_model_eval as local, million_pin_guard

PLANS = {
    (1, 'moon-paired-million-pilot-2026-v1'): 'ff77c531e8b71cc5ecb301aea033cd50db07ea70feb7aee424375e6538cd5b74',
    (1000000, 'moon-paired-million-2026-v1'): '3ed01b0332e6975ec7cdde0d3329a01b1ba2026ec55d93618765a2d8fd9572df',
    (1000000, 'moon-paired-million-2026-v2'): 'b5a4214d40dcd9fb4db53c1fb7330df29b3dc2aecb3a6b6a63a62195d59674d7',
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(path.read_bytes())


def replay(directory):
    evidence=read_json(directory/'evidence.json')
    require({'checks.json','status.json','plan.json','progress.sqlite'} <= evidence['files'].keys(),
            'incomplete snapshot manifest')
    for file,expected in evidence['files'].items():
        filename=(directory/file).resolve()
        require(filename.is_relative_to(directory.resolve()),'invalid export member')
        require(sha(filename.read_bytes())==expected,'file differs from host manifest: '+file)
    plan=read_json(directory/'plan.json')
    source=directory/'progress.sqlite'
    with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        db.row_factory=sqlite3.Row
        recorded=db.execute('SELECT json,hash FROM plan').fetchone()
        require(dict(json.loads(recorded['json']))==plan and recorded['hash']==calibration.digest(plan),'plan mismatch')
        require(PLANS.get((plan['cases'],plan['seed']))==recorded['hash'],'unrecognized plan')
        require(plan['planned_pairs']==plan['cases']*3 and plan['ollama_options']['num_predict']==
                plan['gguf_options']['max_tokens']==512 and len(plan['models'])==3,'model plan mismatch')
        pinned=(('qwen7','dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364'),
                ('qwen32','b92d6a0bd47ee79114298de0177bf920c05a706d12633950b3936778492bef41'),
                ('gptoss','27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901'))
        require(plan['source']=='local_inference' and [(m['key'],m['digest']) for m in plan['models']]==list(pinned),
                'model configuration differs from the pinned three-model design')
        checks=[list(row) for row in db.execute('SELECT block,model,stage,fingerprint,utc FROM checks ORDER BY seq')]
        require(checks==read_json(directory/'checks.json'),'exported identity checks differ from journal')
        require({row[1] for row in checks if row[2]=='session_full'}=={0,1,2},'missing preflight')
        identity=million_pin_guard.assess(db,[(key,None,digest) for key,digest in pinned])
        require(not identity['historical_pin_errors'],'invalid historical model identity checks')
        status=read_json(directory/'status.json')
        state=db.execute('SELECT state FROM run_state WHERE id=1').fetchone()[0]
        require(status['state']==state,'exported session state differs from journal')
        if 'identity' in status or plan['seed']=='moon-paired-million-2026-v2':
            require(status.get('identity')==identity,'exported identity accounting differs from journal')
        frozen={}
        for block,start,n,digest in db.execute('SELECT block,start,count,digest FROM blocks ORDER BY block'):
            require(f'blocks/{block:06}.jsonl.gz' in evidence['files'],'unlisted block archive')
            raw=gzip.decompress((directory/'blocks'/f'{block:06}.jsonl.gz').read_bytes())
            require(sha(raw)==digest,'frozen block differs from journal')
            rows=list(map(json.loads,raw.splitlines()))
            require(len(rows)==n,'invalid block size')
            cases=[]
            for index,row in enumerate(rows,start):
                cycle,pos=divmod(index,21)
                expected=sorted(lab.SCENARIOS,key=lambda key:calibration.digest([plan['seed'],'scenario-order',cycle,key]))[pos]
                require(index==row['idx'] and row['scenario']==expected,'case order mismatch')
                cases.append((expected,lab.make_case(plan['seed'],expected,cycle)))
            with tempfile.TemporaryDirectory() as tmp:
                path=Path(tmp)/'oracle.sqlite'
                lab.create_ledger(path,cases)
                replayed=lab.measure(path,cases)
                for row,fx in zip(rows,replayed,strict=True):
                    prompt=local.make_prompt(json.loads(calibration.canon(fx)))
                    require((row['id'],row['ref'],row['world'],row['prompt'],row['hash'])==
                            (fx['case_id'],fx['oracle_observable'],fx['oracle_world'],prompt,sha(prompt.encode())),
                            'prompt or SQLite oracle mismatch')
                    require(row['idx'] not in frozen,'duplicate case')
                    frozen[row['idx']]=row
        require({(i,bytes.fromhex(f['id'])) for i,f in frozen.items()}==
                set(tuple(x) for x in db.execute('SELECT idx,case_id FROM cases')),'case index mismatch')
        totals=Counter()
        by_case=defaultdict(dict)
        final_rows=0
        in_flight=0
        first=[]
        absolute=Counter()
        errors=Counter()
        for r in db.execute('SELECT * FROM attempts ORDER BY idx,model'):
            idx,model=r['idx'],r['model']
            require(idx in frozen and model in (0,1,2),'unknown attempt')
            if r['ended'] is None:
                in_flight+=1
                continue
            f=frozen[idx]
            raw=r['raw']
            metrics=json.loads(r['metrics'])
            if raw is None:
                require(r['outcome'] in ('transport','interrupted') and r['error'] and r['verdict'] is None,
                        'missing response counted as a verdict')
                outcome=r['outcome']
                verdict=None
            else:
                try:
                    obj=json.loads(raw)
                    require(isinstance(obj,dict) and list(obj)==['verdict'] and obj['verdict'] in local.VERDICTS,
                            'invalid verdict')
                    require(metrics.get('finish_reason')!='length','limited generation')
                    verdict=obj['verdict']
                except (TypeError,ValueError,RecursionError):
                    verdict=None
                outcome='invalid' if verdict is None else ('correct' if verdict==f['ref'] else 'incorrect')
            require(outcome==r['outcome'] and verdict==r['verdict'],'stored verdict differs from raw answer')
            totals[model,outcome]+=1
            final_rows+=1
            by_case[idx][model]=outcome
            if verdict is not None:
                absolute['correct' if verdict==f['world'] else 'incorrect']+=1
            if r['error']:
                errors[r['error']]+=1
            if idx==0:
                first.append({'model':plan['models'][model]['key'],'verdict':verdict,'scenario':f['scenario'],
                              'observable':f['ref'],'full_policy':f['world'],'prompt_sha256':f['hash']})
        require(totals==Counter({(m,o):n for m,o,n in db.execute('SELECT model,outcome,n FROM totals')}),
                'journal aggregates differ from raw responses')
        require(identity['attempts_recorded']==final_rows+in_flight and
                0<=identity['responses_in_verified_sessions']<=identity['responses_with_block_pins']<=
                sum(n for (m,o),n in totals.items() if o in ('correct','incorrect','invalid')),
                'invalid session response denominators')
        triples=[tuple(v.values()) for v in by_case.values() if len(v)==3]
        expected=(len(triples),sum(all(z in ('correct','incorrect') for z in x) for x in triples),
                  sum(all(z in ('correct','incorrect','invalid') for z in x) for x in triples))
        require(expected==tuple(db.execute('SELECT finalized,valid,confirmed FROM triples').fetchone()),
                'derived triple counts differ')
    return {'snapshot_utc':evidence['captured_utc'],'source_sha256':sha(source.read_bytes()),
            'plan_sha256':recorded['hash'],'seed':plan['seed'],'state':state,'identity':identity,
            'target_cases':plan['cases'],'target_calls':plan['planned_pairs'],
            'frozen':len(frozen),'finalized':final_rows,'inflight':in_flight,'pending_unstarted':plan['planned_pairs']-final_rows-in_flight,
            'triples_finalized':expected[0],'triples_valid':expected[1],'triples_with_received_responses':expected[2],
            'observable_by_model':{m['key']:{o:n for (k,o),n in totals.items() if k==i} for i,m in enumerate(plan['models'])},
            'full_policy_valid_only':absolute,'errors':errors,'first_case':first}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot',type=Path)
    args=parser.parse_args()
    print(json.dumps(replay(args.snapshot),indent=2,sort_keys=True))
