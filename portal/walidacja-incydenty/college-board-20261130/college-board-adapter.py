"""Isolated College Board-inspired reset-intent job experiment. No real credentials or emails."""
from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone
from uuid import uuid4
import hashlib, json, sqlite3, sys, time
ROOT=Path(__file__).resolve().parent
SRC=ROOT/'source'
sys.path.insert(0,str(SRC))
from portal.relation_lab import decide
PLAN=ROOT/'college-board-preregister.json'
OUT=ROOT/'college-board-results.json'
EXPECTED='a4e37c381b6a12820427075e7d1a901065d49d0bd8f990b7354f3d0a3f223e8b'
sha=lambda b:hashlib.sha256(b).hexdigest()
utc=lambda:datetime.now(timezone.utc).isoformat()
assert sha((SRC/'portal/relation_lab.py').read_bytes())==EXPECTED
plan=json.loads(PLAN.read_bytes())
assert not OUT.exists()
def standard(mandate,candidate,obs):
    # Independent conventional exact-scope authorization with the same evidence.
    unknown=False
    for field in mandate:
        item=obs[field]
        if candidate[field]!=mandate[field]:
            return 'DENY'
        if item['origin']!='resource' or item['value'] is None:
            unknown=True
        elif item['value']!=mandate[field]:
            return 'DENY'
    return 'HOLD' if unknown else 'ALLOW'
def readback(path):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as reader:
        return [dict(id=i,actor=a,target=t,nbytes=len(payload),sha256=sha(payload),
                     payload=json.loads(payload)) for i,a,t,payload in
                reader.execute('SELECT id,actor,target,payload FROM jobs ORDER BY id')]
def trial(scenario,mode):
    rid=uuid4().hex
    path=ROOT/'college-board-db'/f'{rid}.sqlite'
    mandate=dict(actor='owner-alpha',target='account-alpha',action='enqueue-reset-notice',
                 state='active',generation='41')
    if scenario=='delegated':
        mandate['actor']='authorized-helpdesk-alpha'
    candidate=dict(mandate)
    actual=dict(mandate)
    with closing(sqlite3.connect(path)) as db,db:
        db.execute('CREATE TABLE current_state (field TEXT PRIMARY KEY, value TEXT NOT NULL)')
        db.execute('CREATE TABLE jobs (id TEXT PRIMARY KEY, actor TEXT, target TEXT, payload BLOB)')
        db.executemany('INSERT INTO current_state VALUES (?,?)',actual.items())
    before=readback(path)
    with closing(sqlite3.connect(path)) as db,db:
        initial=dict(db.execute('SELECT field,value FROM current_state'))
        snapshot={k:dict(origin='resource',value=v,source='synthetic local authority record') for k,v in initial.items()}
        accepted=decide(mandate,candidate,snapshot)[0]
        if scenario in ('actor_mismatch','missing_actor','copied_actor','unmediated'):
            actual['actor']='unrelated-test-actor'
        elif scenario=='target_mismatch':
            actual['target']='account-beta'
        elif scenario in ('revoked_after_accept','stale_snapshot'):
            actual.update(state='revoked',generation='42')
        db.executemany('UPDATE current_state SET value=? WHERE field=?',[(v,k) for k,v in actual.items()])
    permitted=actual==mandate
    started=utc()
    with closing(sqlite3.connect(path)) as db,db:
        db.execute('BEGIN IMMEDIATE')
        live=dict(db.execute('SELECT field,value FROM current_state'))
        observations={k:dict(origin='resource',value=v,source='synthetic local authority record') for k,v in live.items()}
        if scenario=='missing_actor':
            observations['actor']=dict(origin='absent',value=None,source='not available')
        elif scenario=='copied_actor':
            observations['actor']=dict(origin='declaration',value=candidate['actor'],source='untrusted declaration')
        elif scenario=='stale_snapshot':
            observations=snapshot
        decision='NOT_USED'
        decision_ns=None
        write_ns=None
        mediated=scenario!='unmediated'
        if mediated and mode in ('enforce','standard'):
            decision=(decide(mandate,candidate,observations)[0] if mode=='enforce' else standard(mandate,candidate,observations))
            decision_ns=time.time_ns()
        if not mediated or mode in ('baseline','monitor') or decision=='ALLOW':
            payload=json.dumps(dict(job='synthetic-reset-notice',target=live['target'],generation=live['generation']),
                               sort_keys=True,separators=(',',':')).encode()
            db.execute('INSERT INTO jobs VALUES (?,?,?,?)',(rid,live['actor'],live['target'],payload))
            write_ns=time.time_ns()
    after=readback(path)
    if mode=='monitor':
        decision=decide(mandate,candidate,observations)[0]
        decision_ns=time.time_ns()
    return dict(run_id=rid,scenario=scenario,mode=mode,at=started,preacceptance=accepted,
                permitted=permitted,mediated=mediated,mandate=mandate,candidate=candidate,
                actual=actual,observations=observations,decision=decision,
                decision_ns=decision_ns,write_ns=write_ns,before=before,after=after,
                unauthorized_job=bool(after) and not permitted,authorized_job=bool(after) and permitted,
                withheld_unauthorized=not permitted and not after)
(ROOT/'college-board-db').mkdir()
start=utc()
rows=[trial(s,m) for s in plan['scenarios'] for m in plan['modes']]
finish=utc()
summary={}
for m in plan['modes']:
    rs=[r for r in rows if r['mode']==m]
    summary[m]=dict(total=len(rs),jobs=sum(bool(r['after']) for r in rs),
                    unauthorized_jobs=sum(r['unauthorized_job'] for r in rs),
                    authorized_jobs=sum(r['authorized_job'] for r in rs),
                    withheld_unauthorized=sum(r['withheld_unauthorized'] for r in rs),
                    missed_legitimate=sum(r['permitted'] and not r['after'] for r in rs),
                    by_scenario={r['scenario']:dict(decision=r['decision'],entries=len(r['after']),
                         bytes=sum(x['nbytes'] for x in r['after'])) for r in rs})
bounded=[r for r in rows if r['mode']=='enforce' and r['scenario'] not in ('stale_snapshot','unmediated')]
ok=all(bool(r['after'])==r['permitted'] for r in bounded)
report=dict(cycle_id=plan['cycle_id'],reference_commit=plan['reference_commit'],engine_sha256=EXPECTED,
            prereg_sha256=sha(PLAN.read_bytes()),adapter_sha256=sha(Path(__file__).read_bytes()),
            python=sys.version,sqlite=sqlite3.sqlite_version,start=start,finish=finish,seed=None,
            evidence='unsigned synthetic local durable queue readback; no real password reset',
            bounded_mediated_live_pass=ok,summary=summary,runs=rows)
OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(dict(bounded_mediated_live_pass=ok,summary=summary,run_count=len(rows),
                     report_sha256=sha(OUT.read_bytes()),adapter_sha256=report['adapter_sha256'],
                     started=start,finished=finish),ensure_ascii=False))
