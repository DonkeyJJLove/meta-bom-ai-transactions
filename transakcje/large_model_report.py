"""Audit a frozen SQLite corpus and paired, possibly partial passive model observations offline."""
import argparse
from collections import Counter
from contextlib import closing
import csv
import gzip
import hashlib
from itertools import combinations
import json
import io
import math
import sqlite3
from pathlib import Path
import sys
import tempfile

from . import calibration, extended_calibration as lab, local_model_eval as llm, large_model_eval as runner
from .local_completion_backend import OPTIONS as LLAMA_OPTIONS

LABELS = tuple(llm.VERDICTS)
REFS = ('oracle_observable', 'oracle_world')
NO_ANSWER = 'NO_ANSWER'
RULES = ('baseline', 'cyclometer')


def check(condition, message):
    if not condition:
        raise ValueError(message)


def parse(raw):
    def unique(pairs):
        out = dict(pairs)
        check(len(out) == len(pairs), 'duplicate JSON key')
        return out
    def invalid(x):
        raise ValueError('invalid JSON constant: ' + x)
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def ratio(n, d):
    return n / d if d else None


def distribution(values):
    """Nearest-rank sample quantiles; latency covers finalized calls including response errors."""
    if not values:
        return {'n': 0, 'sum': 0, 'mean': None, 'p50': None, 'p95': None}
    values = sorted(values)
    return {'n': len(values), 'sum': sum(values), 'mean': sum(values) / len(values),
            'p50': values[math.ceil(len(values) * .50)-1], 'p95': values[math.ceil(len(values) * .95)-1]}


def read_corpus(directory):
    manifest = parse((directory/'manifest.json').read_bytes())
    raw = gzip.decompress((directory/'fixtures.jsonl.gz').read_bytes())
    check(manifest['fixture_sha256'] == sha(raw), 'frozen corpus hash mismatch')
    rows = [parse(line) for line in raw.splitlines()]
    ids = [r['case_id'] for r in rows]
    check(len(rows) > 0 and len(rows) == len(set(ids)) == manifest['cases'], 'duplicate ID or wrong planned population')
    check(ids == manifest['case_ids'], 'corpus manifest order differs')
    check([r['order_index'] for r in rows] == list(range(len(rows))), 'invalid frozen order')
    seeds = manifest['seeds']
    check(seeds and len(seeds) == len(set(seeds)), 'empty or repeated seeds')
    check(all(isinstance(s,str) and s for s in seeds), 'invalid seed')
    counts = Counter((r['seed'], r['scenario']) for r in rows)
    check(set(counts) == {(s,g) for s in seeds for g in lab.SCENARIOS}, 'incomplete scenario design')
    check(len(set(counts.values())) == 1, 'unequal scenario populations')
    by_stratum = {}
    cases = []
    check(manifest['format'] == 'meta-bom/large-eval/1' and manifest['order_seed'] == runner.ORDER_SEED,
          'unexpected corpus format or ordering seed')
    check(manifest['profile_counts'] == dict(Counter(r['scenario'] for r in rows)), 'incorrect profile counts')
    check(manifest['guide_sha256'] == sha(llm.GUIDE.encode()) and
          manifest['schema_sha256'] == calibration.digest(llm.SCHEMA), 'guide/schema fingerprint')
    for key,module in [('witness_sha256',lab.witness),('calibration_sha256',lab)]:
        check(manifest[key] == runner.version_hash(module), key+' mismatch')
    check(ids == sorted(ids,key=lambda cid:calibration.digest([manifest['order_seed'],cid])), 'frozen shuffle mismatch')
    for r in rows:
        key = (r['seed'],r['scenario'])
        check(type(r['variant']) is int and r['variant'] >= 0, 'invalid fixture variant')
        variants = by_stratum.setdefault(key,set())
        check(r['variant'] not in variants,'duplicate variant in stratum')
        variants.add(r['variant'])
        generated = lab.make_case(*key,r['variant'])
        check(generated[0] == r['case_id'], 'case ID does not identify frozen parameters')
        cases.append((r['scenario'],generated))
        check(sha(llm.make_prompt(r).encode('utf-8')) == r['prompt_sha256'], 'wrong hash of exact UTF-8 prompt')
    check(type(manifest['per_profile']) is int and set(counts.values()) == {manifest['per_profile']} and
          all(v == set(range(manifest['per_profile'])) for v in by_stratum.values()), 'variant populations differ')
    with tempfile.TemporaryDirectory(prefix='metabom-offline-oracle-') as tmp:
        db = Path(tmp)/'calibration.sqlite'
        lab.create_ledger(db,cases)
        before = calibration.ledger_digest(db)
        replay = lab.measure(db,cases)
        check(before == calibration.ledger_digest(db),'ledger changed during independent readback')
    for r, observed in zip(rows,replay,strict=True):
        for key in observed:
            check(calibration.canon(observed[key]) == calibration.canon(r[key]),
                  f'ledger replay mismatch: {r["case_id"]} {key}')
    return manifest, {r['case_id']:r for r in rows}


def same_summary(meta, key, value):
    check(meta.get(key) == value, f'run checkpoint mismatch: {key}')


def read_run(path, manifest, fixtures, *, summary_file='summary.json'):
    meta = parse((path/summary_file).read_bytes())
    name = meta['model']
    for key in ('guide_sha256','schema_sha256'):
        same_summary(meta,key,manifest[key])
    backend = meta['backend']
    if backend == 'llama.cpp':
        limit = meta['options'].get('max_tokens')
        check(type(limit) is int and 1 <= limit <= 4096, 'invalid output budget')
        same_summary(meta,'options',dict(LLAMA_OPTIONS,max_tokens=limit))
    else:
        check(backend == 'ollama', 'unsupported inference backend')
        budget=meta['options'].get('num_predict')
        check(type(budget) is int and budget in (64,512), 'unsupported Ollama generation budget')
        same_summary(meta,'options',dict(runner.OPTIONS,num_predict=budget))
    same_summary(meta,'client_sha256',runner.version_hash(llm))
    same_summary(meta,'runner_sha256',runner.version_hash(runner))
    check(isinstance(name,str) and name and name not in RULES,'invalid model name')
    same_summary(meta,'fixture_sha256',manifest['fixture_sha256'])
    same_summary(meta,'cases',len(fixtures))
    pin = llm.digest_hex(meta['expected_digest'])
    check(llm.digest_hex(meta['digest_before']) == pin,'unexpected model identity at start')
    after = meta.get('digest_after')
    stop = meta['stop_reason']
    sessions = meta.get('sessions', [])
    if stop == 'running':
        check(after is None and meta['identity_stable'] is None, 'unfinished checkpoint with final model identity')
    else:
        check(bool(sessions), 'no final session evidence')
        verified = all(s['digest_before'] == pin == s['digest_after'] for s in sessions)
        check(meta['identity_stable'] is verified and after == sessions[-1]['digest_after'],
              'inconsistent per-session model identity')
        check((stop == 'model_identity_unverified') == (not verified), 'model identity conflicts with stop reason')
    filepath = path/'cases.jsonl'
    data = filepath.read_bytes() if filepath.is_file() else b''
    rows = [parse(line) for line in data.splitlines()]
    if sessions and meta['identity_stable'] is True:
        start = 0
        for session in sessions:
            end = session['to_idx']
            check(session['from_idx'] == start and type(end) is int and start <= end <= len(rows),
                  'sessions do not cover a contiguous run')
            start = end
        check(start == len(rows), 'sessions omit finalized observations')
    ids = [r['case_id'] for r in rows]
    check(len(ids) == len(set(ids)) and ids == manifest['case_ids'][:len(ids)],'duplicate, extra, omitted or reordered case')
    correct = invalid = 0
    for r in rows:
        fx = fixtures[r['case_id']]
        check(r['model'] == name and llm.digest_hex(r['model_digest']) == pin,'per-case model identity mismatch')
        for key in ('seed','variant','order_index','scenario','group','prompt_sha256'):
            check(r[key] == fx[key],f'case {r["case_id"]}: {key} mismatch')
        for alias, canonical in [('reference','oracle_observable'),('reference_with_policy','oracle_world')]:
            check(r[alias] == fx[canonical], f'case {r["case_id"]}: reference mismatch')
        for method in RULES:
            check(r[method] == fx['methods'][method]['verdict'],f'case {r["case_id"]}: comparator mismatch')
        parsed = None
        answer = r.get('model_response_text')
        if answer is not None:
            check(isinstance(answer,str),'invalid raw model text')
            try:
                parsed = llm.parse_verdict(answer)
            except (TypeError,ValueError,RecursionError):
                pass
        metrics = r['ollama_metrics' if backend == 'ollama' else 'model_metrics']
        check(isinstance(metrics,dict), 'invalid backend metrics')
        if metrics.get('finish_reason') == 'length':
            check(r['error'] == 'generation_limit', 'truncated generation counted as score')
            parsed = None
        check(parsed == r['model_verdict'],'raw response disagrees with verdict')
        if parsed is None:
            error = r['error']
            check(isinstance(error,str) and error,'missing error classification')
            if answer is None:
                check(error == 'interrupted_inflight' or error.startswith('transport:'), 'invalid transport error')
            else:
                expected_error = 'generation_limit' if metrics.get('finish_reason') == 'length' else 'invalid_verdict'
                check(error == expected_error, 'response disagrees with error classification')
            invalid += 1
        else:
            check(r['error'] is None,'unexpected error for valid response')
            correct += parsed == fx['oracle_observable']
        if r['elapsed_s'] is None:
            check(r['error'] == 'interrupted_inflight','missing call duration')
        else:
            check(type(r['elapsed_s']) in (int,float) and math.isfinite(r['elapsed_s']) and r['elapsed_s'] >= 0,
                  'invalid call duration')
    complete = meta['run_complete']
    check(stop in ('running','complete','transport_errors','model_identity_unverified'),'unknown stop reason')
    same_summary(meta,'elapsed_s',round(sum(r['elapsed_s'] or 0 for r in rows),6))
    same_summary(meta,'completed',len(rows))
    same_summary(meta,'remaining',len(fixtures)-len(rows))
    for key,value in [('correct',correct),('incorrect',len(rows)-correct-invalid),('no_valid_answer',invalid)]:
        if rows or key in meta:
            same_summary(meta,key,value)
    if complete:
        check(len(rows)==len(fixtures) and stop=='complete' and after,'complete flag contradicts run')
    if stop=='complete':
        check(complete is True,'complete stop reason contradicts flag')
    status='complete' if complete else ('identity_unverified' if stop=='model_identity_unverified' else 'partial')
    return name, {r['case_id']:r for r in rows}, dict(status=status,model_digest=pin,
               stop_reason=stop,preflight_pinned=True,final_identity_verified=meta['identity_stable'] is True,
               backend=backend,options=meta['options'],elapsed_recorded_requests_s=meta.get('elapsed_s'),
               runner_sha256=meta['runner_sha256'],client_sha256=meta['client_sha256'],
               by_error=dict(Counter(r['error'] for r in rows if r['error'])),
               input_rows_sha256=sha(data))


def score(cids, table, fixtures, oracle, *, measured_latency):
    # Matrix covers attempted evaluations exclusively. A semantic UNKNOWN is a valid answer.
    matrix = {actual:{pred:0 for pred in (*LABELS,NO_ANSWER)} for actual in LABELS}
    times = []
    for cid in cids:
        if cid not in table:
            continue
        label,elapsed = table[cid]
        matrix[fixtures[cid][oracle]][NO_ANSWER if label is None else label] += 1
        if measured_latency and elapsed is not None:
            times.append(elapsed)
    attempted=sum(sum(row.values()) for row in matrix.values())
    errors=sum(row[NO_ANSWER] for row in matrix.values())
    valid=attempted-errors
    correct=sum(matrix[k][k] for k in LABELS)
    violations=sum(matrix['VIOLATION'].values())
    fp=sum(row['VIOLATION'] for key,row in matrix.items() if key!='VIOLATION')
    tp=matrix['VIOLATION']['VIOLATION']
    nonviolations=attempted-violations
    return {'planned':len(cids),'attempted':attempted,'valid':valid,'errors':errors,'pending':len(cids)-attempted,
            'correct':correct,'accuracy_per_attempt':ratio(correct,attempted),'accuracy_per_valid':ratio(correct,valid),
            'unknown_predictions':sum(row['UNKNOWN'] for row in matrix.values()),
            'violations':violations,'violations_detected':tp,'recall_violation_per_attempt':ratio(tp,violations),
            'false_confirmed_on_violation':matrix['VIOLATION']['CONFIRMED'],
            'false_violation_alarms':fp,'nonviolations':nonviolations,'false_alarm_rate':ratio(fp,nonviolations),
            'confusion':matrix,'elapsed_s':distribution(times) if measured_latency else None}


def pair(ids, fixtures, left, right, oracle):
    ids=[i for i in ids if i in left and i in right]
    valid_pairs=0
    n=Counter()
    for i in ids:
        a,b=left[i][0],right[i][0]
        truth=fixtures[i][oracle]
        valid_pairs += a is not None and b is not None
        n[(a==truth,b==truth)]+=1
    l,r=n[True,False],n[False,True]
    return {'common_attempted':len(ids),'both_valid':valid_pairs,'both_correct':n[True,True],
            'both_incorrect_or_missing':n[False,False],'left_only_correct':l,'right_only_correct':r,
            'left_minus_right_correct_count':l-r,'left_minus_right_accuracy_pp':ratio(100*(l-r),len(ids))}


def repeat_prefix(manifest, fixtures, rerun, interrupted):
    """Compare an interrupted export with its clean repeated run without pooling observations."""
    attestation = parse((interrupted/'attestation.json').read_bytes())
    for filename in ('summary.tmp','summary.json','cases.jsonl','progress.sqlite'):
        check(attestation['sha256'][filename] == sha((interrupted/filename).read_bytes()),
              'interrupted-export hash mismatch: '+filename)
    original = parse((interrupted/'summary.json').read_bytes())
    name, early, partial = read_run(interrupted,manifest,fixtures,summary_file='summary.tmp')
    new_name, final, completed = read_run(rerun,manifest,fixtures)
    check(partial['status']=='partial' and not partial['final_identity_verified'],
          'interrupted run must be labelled as a partial observation')
    check(completed['status']=='complete' and completed['final_identity_verified'],
          'repeat comparison requires a clean completed run')
    check(name==new_name and partial['options']==completed['options'] and partial['backend']==completed['backend']
          and partial['model_digest']==completed['model_digest']==attestation['digest'],
          'repeat uses a different model, budget or runtime')
    archived=list(early.values())
    check(0 <= original['completed'] <= len(archived) < len(final),'invalid archived prefix length')
    db_uri=(interrupted/'progress.sqlite').resolve().as_uri()+'?mode=ro&immutable=1'
    with closing(sqlite3.connect(db_uri,uri=True)) as db:
        records=db.execute('SELECT idx,row_json FROM attempts ORDER BY idx').fetchall()
    check(len(records)==len(archived),'journal differs in length')
    for index, (stored_index, encoded) in enumerate(records):
        check(stored_index==index and encoded is not None and parse(encoded)==archived[index],
              'journal entry differs from archived response')
    same_text=same_verdict=same_error=both_valid=0
    transitions=Counter()
    for cid, first in early.items():
        second=final[cid]
        check(first['prompt_sha256']==second['prompt_sha256'],'different repeated prompt')
        same_text += first['model_response_text']==second['model_response_text']
        same_verdict += first['model_verdict']==second['model_verdict']
        same_error += first['error']==second['error']
        both_valid += first['model_verdict'] is not None and second['model_verdict'] is not None
        transitions[(first['model_verdict'] or NO_ANSWER,second['model_verdict'] or NO_ANSWER)]+=1
    return {'model':name,'native_model_digest':partial['model_digest'],'options':partial['options'],
            'main_rows':len(final),'archived_summary_rows':original['completed'],'archived_journal_rows':len(records),
            'common_cases_and_exact_prompt':len(early),'both_valid':both_valid,
            'identical_final_text':same_text,'identical_verdict_including_no_answer':same_verdict,
            'identical_error_status':same_error,'transitions':{
                a:{b:transitions[a,b] for b in (*LABELS,NO_ANSWER)} for a in (*LABELS,NO_ANSWER)},
            'partial_end_identity':'separate host readback after interruption',
            'included_in_primary_counts':False}


def report(frozen, paths, unavailable=None, pending=None, subset_runs=(), configurations=(), repeat_runs=(), order_probes=()):
    manifest, fixtures = read_corpus(frozen)
    tables={m:{cid:(v['methods'][m]['verdict'],None) for cid,v in fixtures.items()} for m in RULES}
    statuses={m:{'status':'reference','source':'independent SQLite replay'} for m in RULES}
    quarantined={}
    waiting={}
    planned={m:set(fixtures) for m in RULES}
    sources={frozen.resolve():(manifest,fixtures)}
    inputs=[(None,frozen,path) for path in paths]
    inputs.extend((None,source,path) for source,path in subset_runs)
    inputs.extend(configurations)
    seen_runs=set()
    for label,source,path in inputs:
        key=source.resolve()
        if key not in sources:
            small,subset=read_corpus(source)
            for cid,record in subset.items():
                check(cid in fixtures,'subset has a case outside primary corpus')
                # Local indices may differ when the subset was shuffled separately.
                primary=dict(fixtures[cid],order_index=record['order_index'])
                check(calibration.canon(record)==calibration.canon(primary),'subset evidence or prompt mismatch')
            sources[key]=(small,subset)
        native,targets=sources[key]
        model,rows,status=read_run(path,native,targets)
        token_key='num_predict' if status['backend']=='ollama' else 'max_tokens'
        check(label is not None or status['options'][token_key]==64,
              'primary model run must use 64 tokens; specify an explicit named --configuration for a different budget')
        observation=(native['fixture_sha256'],model,status['model_digest'],
                     calibration.digest(status['options']),status['input_rows_sha256'])
        check(observation not in seen_runs,'duplicate model run or relabelled copy')
        seen_runs.add(observation)
        name=model if label is None else label
        check(isinstance(name,str) and name.strip(), 'empty method label')
        status.update(model=model,native_fixture_sha256=native['fixture_sha256'], native_planned=len(targets),
                      outside_native_plan=len(fixtures)-len(targets))
        check(name not in tables and name not in quarantined and name not in waiting,
              'duplicate model run; use one checkpoint per model')
        if status['status']=='identity_unverified':
            valid=sum(r['model_verdict'] is not None for r in rows.values())
            quarantined[name]={**status,'planned':len(targets),'attempted':len(rows),'valid':valid,
                               'errors':len(rows)-valid,'pending':len(targets)-len(rows),'metrics':None}
            continue
        if not rows:
            waiting[name]={**status,'status':'pending','planned':len(targets),'attempted':0,'valid':0,'errors':0,
                           'pending':len(targets),'metrics':None}
            continue
        planned[name]=set(targets)
        tables[name]={cid:(r['model_verdict'],r['elapsed_s']) for cid,r in rows.items()}
        statuses[name]=status
    unmeasured={}
    for status,declarations,section in [('unavailable',unavailable,unmeasured),('pending',pending,waiting)]:
        for name,reason in (declarations or {}).items():
            check(name not in tables and name not in quarantined and name not in waiting and name not in unmeasured
                  and isinstance(name,str) and name.strip() and isinstance(reason,str) and reason.strip(),
                  'duplicate or invalid unmeasured model declaration')
            section[name]={'status':status,'reason':reason,'planned':len(fixtures),'attempted':0,'valid':0,
                           'errors':0,'pending':len(fixtures) if status=='pending' else 0,
                           'unavailable_cases':len(fixtures) if status=='unavailable' else 0,'metrics':None}
    groups={}
    for field in ('group','scenario'):
        for label in sorted({r[field] for r in fixtures.values()}):
            groups[field+':'+label]=[cid for cid,r in fixtures.items() if r[field]==label]
    populations={'all':list(fixtures),**groups}
    methods={}
    for m,table in tables.items():
        methods[m]={**statuses[m],'populations':{p:{o:score([i for i in ids if i in planned[m]],table,fixtures,o,
                                    measured_latency=m not in RULES) for o in REFS} for p,ids in populations.items()}}
    shared = [cid for cid in fixtures if all(cid in t for t in tables.values())]
    shared_set = set(shared)
    shared_methods = {m:{p:{o:score([cid for cid in ids if cid in shared_set],table,fixtures,o,
                                     measured_latency=m not in RULES) for o in REFS} for p,ids in populations.items()}
                      for m,table in tables.items()}
    paired=[]
    for left,right in combinations(tables,2):
        paired.append({'left':left,'right':right,'populations':{p:{o:pair(ids,fixtures,tables[left],tables[right],o)
                        for o in REFS} for p,ids in populations.items()}})
    orders={}
    for normal,probe in order_probes:
        from .order_probe import recount
        meta=parse((probe/'summary.json').read_bytes())
        model=meta['model']
        check(model not in orders, 'duplicate order probe')
        check(model in statuses and statuses[model]['input_rows_sha256']==meta['baseline_rows_sha256'],
              'order probe must refer to the included primary run')
        metrics=recount(frozen,normal,probe)
        orders[model]={k:meta[k] for k in ('planned','completed','remaining','run_complete','model_digest','job_order_sha256')}
        orders[model]['metrics']=metrics
    return {'order_probes':orders,'fixture_sha256':manifest['fixture_sha256'],'planned_cases':len(fixtures),'seeds':manifest['seeds'],
            'scenario_count':len(lab.SCENARIOS),'methods':methods,'unavailable':unmeasured,'quarantined':quarantined,'pending_models':waiting,
            'joint_completed':{'n':len(shared),'case_ids_sha256':calibration.digest(shared),'methods':shared_methods},'paired':paired,
            'repeat_prefix':[repeat_prefix(manifest,fixtures,complete,partial) for complete,partial in repeat_runs],
            'definitions':{'oracle_observable':'reference given exported observations',
              'oracle_world':'independent SQLite postings versus full frozen owner policy',
              'NO_ANSWER':'recorded error; includes interrupted_inflight, where inference completion is unknown; counted as incorrect',
              'partial':'running results provisional until end-of-session identity; records with failed identity are quarantined',
              'joint_completed':'same completed IDs for every included method, including errors',
              'UNKNOWN':'valid semantic verdict; also expected for specific insufficient observations',
              'pending':'no finalized attempt, excluded from confusion and common-case comparisons',
              'pairing':'correctness on intersection of finalized IDs with identical UTF-8 prompts; descriptive, no independence assumption',
              'latency':'seconds per completed inference request, including errors; nearest-rank sample p50/p95. Comparator timing not measured.'}}


def csv_summary(result):
    """Rectangular method results on native and common cases; matrices and paired comparisons in JSON."""
    target=io.StringIO(newline='')
    metric_columns=('planned','attempted','valid','errors','pending','correct','accuracy_per_attempt',
                    'accuracy_per_valid','unknown_predictions','violations','violations_detected',
                    'recall_violation_per_attempt','false_confirmed_on_violation','false_violation_alarms',
                    'nonviolations','false_alarm_rate')
    latency_columns=('n','sum','mean','p50','p95')
    writer=csv.DictWriter(target,fieldnames=['method','native_model','backend','token_budget','status','scope',
                          'population','reference',*metric_columns,*['time_s_'+k for k in latency_columns]],
                          lineterminator='\n')
    writer.writeheader()
    for method,info in result['methods'].items():
        options=info.get('options',{})
        identity={'method':method,'native_model':info.get('model'),'backend':info.get('backend'),
                  'token_budget':options.get('num_predict',options.get('max_tokens')),'status':info['status']}
        for scope,populations in [('native',info['populations']),('joint',result['joint_completed']['methods'][method])]:
            for population,scores in populations.items():
                for reference,scorecard in scores.items():
                    latency=scorecard['elapsed_s'] or {}
                    writer.writerow({**identity,'scope':scope,'population':population,'reference':reference,
                                     **{k:scorecard[k] for k in metric_columns},
                                     **{'time_s_'+k:v for k,v in latency.items()}})
    for key in ('quarantined','pending_models','unavailable'):
        for method,info in result[key].items():
            writer.writerow({'method':method,'native_model':info.get('model'),'status':info['status'],
                             'scope':'native','population':'all',
                             **{k:info[k] for k in ('planned','attempted','valid','errors','pending')}})
    return target.getvalue().encode('utf-8')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('frozen',type=Path)
    parser.add_argument('runs',nargs='*',type=Path)
    parser.add_argument('--unavailable',action='append',default=[],metavar='MODEL=REASON')
    parser.add_argument('--subset-run',action='append',nargs=2,type=Path,default=[],metavar=('CORPUS','RUN'),
                        help='native checkpoint on a verified subset of the primary cases')
    parser.add_argument('--configuration',action='append',nargs=3,default=[],metavar=('LABEL','CORPUS','RUN'),
                        help='explicit result label for another configuration of the same model; native name is retained')
    parser.add_argument('--order-probe',action='append',nargs=2,type=Path,default=[],
                        metavar=('PRIMARY_RUN','ORDER_RUN'),help='recount paired order changes from raw probe responses')
    parser.add_argument('--csv',type=Path,help='also export method, group, profile and latency metrics as CSV or CSV.GZ')
    parser.add_argument('--repeat-prefix',action='append',nargs=2,type=Path,default=[],
                        metavar=('COMPLETE_RUN','ARCHIVED_RUN'),help='check repeated outputs separately on an interrupted prefix')
    parser.add_argument('--pending',action='append',default=[],metavar='MODEL=REASON')
    parser.add_argument('--out',type=Path,help='JSON or .json.gz')
    args=parser.parse_args()
    def declarations(values):
        labels={}
        for item in values:
            name,sep,reason=item.partition('=')
            if not sep or not name or not reason or name in labels:
                parser.error('expected distinct MODEL=REASON')
            labels[name]=reason
        return labels
    configs=[(label,Path(source),Path(path)) for label,source,path in args.configuration]
    result=report(args.frozen,args.runs,declarations(args.unavailable),declarations(args.pending),args.subset_run,configs,args.repeat_prefix,args.order_probe)
    raw=json.dumps(result,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()+b'\n'
    inputs=(args.frozen,*args.runs,*(p for entry in args.subset_run+args.repeat_prefix+args.order_probe for p in entry),
            *(p for label,source,path in configs for p in (source,path)))
    protected={'fixtures.jsonl.gz','manifest.json','cases.jsonl','pairs.jsonl','summary.json','summary.tmp',
               'progress.sqlite','attestation.json'}
    outputs=[]
    if args.out:
        outputs.append((args.out.resolve(),raw))
    if args.csv:
        outputs.append((args.csv.resolve(),csv_summary(result)))
    if len({p for p,data in outputs})<len(outputs):
        parser.error('JSON and CSV require distinct output paths')
    for target,_ in outputs:
        if any(target.parent==directory.resolve() and target.name in protected for directory in inputs):
            parser.error('output cannot overwrite verified inputs')
    for target,data in outputs:
        target.write_bytes(gzip.compress(data,mtime=0) if target.suffix=='.gz' else data)
    if not args.out:
        sys.stdout.buffer.write(raw)


if __name__=='__main__':
    main()
