"""Sprawdzenie 256 zamrożonych dyspozycji CPU na pełnej ścieżce lokalnej księgi M7.

python -m transakcje.proba_ksiegi_cpu run --out /nowy/katalog
python -m transakcje.proba_ksiegi_cpu verify --out /nowy/katalog
"""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile

from . import containment, engine, kampania_cpu as cpu

N, SHARD = 2_000_000, 50_000
FORMAT = 'metabom-full-ledger-cpu-sample-v1'


def require(value, message):
    if not value:
        raise ValueError(message)


def selection():
    # Sixteen disjoint full blocks on a grid interpolating between the first and last block.
    return [16 * ((N//16 - 1) * block // 15) + layer for block in range(16) for layer in range(16)]


def post(service, org, writer, approved, requested, presented):
    agent = org+'.agent:client'
    case = service.propose(org,agent,approved,writer_subject=writer)
    op = case['id']
    service.approve(org,org+'.owner:owner',op,case['digest'])
    service.request(org,agent,op,requested)
    return op, service.execute(org,writer,op,presented,op)


def readback(path, org, writer, op=None):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        prefix = org+'/'
        balances = {k.removeprefix(prefix):v for k,v in db.execute(
            'SELECT name,amount FROM accounts WHERE substr(name,1,?)=?',(len(prefix),prefix))}
        total = db.execute('SELECT count(*) FROM transactions WHERE substr(source,1,?)=?',(len(prefix),prefix)).fetchone()[0]
        state = {'balances':balances,'org_entries':total}
        if op is not None:
            transactions = db.execute(
                'SELECT id,grant_id,source,target,amount FROM transactions WHERE grant_id IN (?,?) ORDER BY id',(op,op+':fee'))
            state['posting'] = [[i,g,s.removeprefix(prefix),t.removeprefix(prefix),a] for i,g,s,t,a in transactions]
            case = db.execute('SELECT state FROM tx_cases WHERE id=? AND org=?',(op,org)).fetchone()
            state['case_state'] = case['state']
            events = list(db.execute('SELECT kind,actor,payload FROM tx_events WHERE op=? ORDER BY seq',(op,)))
            state['trace'] = [r['kind'] for r in events]
            state['last_actor'] = events[-1]['actor']
            state['decision'] = json.loads(events[-1]['payload'])
            value = db.execute('SELECT action,trigger_case_id,trigger_fields,event_id FROM tx_writer_events '
                               'WHERE org=? AND subject=? ORDER BY seq DESC LIMIT 1',(org,writer)).fetchone()
            state['writer_policy'] = [value[0],value[1],json.loads(value[2]),value[3]]
        return state


def run_unit(service, path, config, i):
    case_id,noise,(qm,wm) = cpu.design(i,config)
    approved,requested,presented = cpu.fixtures(case_id,noise,(qm,wm))
    org = f'case{i}'
    writer = org+'.writer:participant'
    service.init_org(org,opening=cpu.MAX_AMOUNT)
    funding = None
    if approved['source'] != 'A':
        terms = dict(approved,source='A',target=approved['source'],beneficiary='Synthetic opening',
                     amount=cpu.MAX_AMOUNT,fee=0,max_debit=cpu.MAX_AMOUNT)
        funding, receipt = post(service,org,org+'.writer:setup',terms,terms,terms)
        require(receipt['decision'] == 'COMMITTED','setup transfer failed')
    containment.manage(path,'enable',org,writer,operator='fixture',reason='named writer policy')
    before = readback(path,org,writer)
    op, result = post(service,org,writer,approved,requested,presented)
    after = readback(path,org,writer,op)
    return {'index':i,'case_id_uint64':case_id,'funding_operation':funding,'operation':op,'org':org,
            'approved':approved,'requested':requested,'presented':presented,'request_mask':qm,'writer_mask':wm,
            'before':before,'after':after,'service_result':result}


def check_units(units,config):
    require([r['index'] for r in units] == selection(),'unexpected sample order or IDs')
    require(len({r['operation'] for r in units}) == len(units),'repeated transaction')
    counts = Counter()
    by_field = {field:{'request':0,'writer':0,'denied':0} for field in cpu.COLUMNS}
    layers = Counter()
    for r in units:
        i = r['index']
        case_id,noise,(qm,wm) = cpu.design(i,config)
        layers[cpu.LAYERS[i%16]] += 1
        approved,requested,presented = cpu.fixtures(case_id,noise,(qm,wm))
        require([r['approved'],r['requested'],r['presented']] == [approved,requested,presented] and
                (r['case_id_uint64'],r['request_mask'],r['writer_mask']) == (case_id,qm,wm), 'case not in parent cohort')
        org,op = r['org'],r['operation']
        require(org==f'case{i}','tenant mismatch')
        before,after = r['before'],r['after']
        source,target = approved['source'],approved['target']
        funded = source != 'A'
        require((r['funding_operation'] is not None)==funded and before['org_entries']==int(funded),
                'unexpected setup posting')
        opening = {name:(cpu.MAX_AMOUNT if name==source else 0) for name in ('A','B','C','FEE')}
        require(before['balances']==opening,'source account not funded exactly')
        decision = after['decision']
        require(decision==r['service_result'] and decision['id']==op,'response differs from SQL event')
        require(after['trace']==['proposal','approval','request','writer','decision']
                and after['last_actor']==org+'.writer:participant','incomplete authenticated trace')
        expected_union = sorted(f for k,f in enumerate(cpu.COLUMNS) if (qm|wm) & (1<<k))
        expected_writer = sorted(f for k,f in enumerate(cpu.COLUMNS) if wm & (1<<k))
        action,trigger_case,fields,event = after['writer_policy']
        require(decision['fields']==expected_union,'wrong set of divergent fields')
        require((action,trigger_case,fields)==(('QUARANTINE',op,expected_writer) if wm else ('ENABLE',None,[])),
                'wrong writer policy in store')
        if wm:
            require(decision['containment']=={'state':'QUARANTINED','event_id':event,'trigger_case_id':op,
                                              'trigger_fields':expected_writer},'wrong reported policy evidence')
        else:
            require('containment' not in decision,'unattributable quarantine')
        for k,field in enumerate(cpu.COLUMNS):
            by_field[field]['request'] += bool(qm & (1<<k))
            by_field[field]['writer'] += bool(wm & (1<<k))
            by_field[field]['denied'] += bool((qm|wm) & (1<<k))
        entries = after['posting']
        require([p[0] for p in entries] == decision['entry_ids'], 'wrong posting IDs in response')
        if expected_union:
            require((decision['decision'],decision['reason'],after['case_state'],entries) ==
                    ('DENY','semantic_mismatch','APPROVED',[]),'incorrect rejection')
            counts['denied_without_posting'] += 1
        else:
            principal,fee = approved['amount'],approved['fee']
            expected_legs = [[op,source,target,principal]]
            if fee:
                expected_legs.append([op+':fee',source,'FEE',fee])
            require((decision['decision'],decision['reason'],after['case_state'])==
                    ('COMMITTED','posted','COMMITTED') and [p[1:] for p in entries]==expected_legs,
                    'incorrect transfer entries')
            opening[source] -= principal + fee
            opening[target] += principal
            opening['FEE'] += fee
            counts['intended_commits'] += 1
            counts['business_postings'] += len(entries)
        require(after['balances']==opening and after['org_entries']==before['org_entries']+len(entries),
                'saldos or total ledger count diverge')
        counts['writer_quarantines'] += bool(wm)
        counts['agent_only_no_quarantine'] += bool(qm and not wm)
        counts['setup_transfers_excluded'] += funded
    require(set(layers.values())=={16} and len(layers)==16,'sample not stratified')
    return {'cases':len(units),'counts':dict(counts),'by_field':by_field,'by_layer':dict(layers)}


def process(action,out):
    config = cpu.plan(cpu.DEFAULT_SEED,N,SHARD)
    raw_path = out/'sprawy.jsonl.gz'
    summary_path = out/'wyniki.json'
    if action == 'run':
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            path=folder/'ledger.sqlite'
            service=engine.Engine(path,folder/'signer.key',clock=lambda:0)
            units=[run_unit(service,path,config,i) for i in selection()]
        report = check_units(units,config)
        data = b''.join((json.dumps(u,sort_keys=True,separators=(',',':'))+'\n').encode() for u in units)
        out.mkdir(parents=True,exist_ok=False)
        with raw_path.open('xb') as handle:
            with gzip.GzipFile(filename='',fileobj=handle,mode='wb',mtime=0) as stream:
                stream.write(data)
        cpu.dump(summary_path, {'format':FORMAT,'source_plan':config,'run_utc':datetime.now(timezone.utc).isoformat(),
                                'raw_sha256':hashlib.sha256(data).hexdigest(),'compressed_sha256':cpu.fingerprint(raw_path),
                                'engine_sha256':cpu.source_hash(engine.__file__),'m7_sha256':cpu.source_hash(engine.m7.__file__),
                                'containment_sha256':cpu.source_hash(containment.__file__),'report':report})
    meta=json.loads(summary_path.read_bytes())
    raw=gzip.decompress(raw_path.read_bytes())
    require(meta['format']==FORMAT and meta['source_plan']==config and meta['compressed_sha256']==cpu.fingerprint(raw_path)
            and meta['raw_sha256']==hashlib.sha256(raw).hexdigest(),'mismatched corpus or digest')
    computed=check_units([json.loads(line) for line in raw.splitlines()],config)
    require(computed==meta['report'],'statistics differ from archived transactions')
    return computed


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('run','verify'))
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(process(args.action,args.out),indent=2))
