"""Race two signed cases per pair on a temporary M7 ledger and archive both outcomes.

python -m transakcje.wyscig_blokady run /path/to/new-result.json
python -m transakcje.wyscig_blokady verify /path/to/new-result.json
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import sqlite3
import tempfile
from threading import Barrier

from fastapi.testclient import TestClient

from . import auth, containment, engine, observer

PAIRS = 40
TERMS = dict(source='A', target='B', amount=10, fee=1, max_debit=11, currency='PLN',
             beneficiary='SYNTHETIC RECIPIENT', expires_at=1000)
FORMAT = 'meta-bom.writer-race/v1'


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Station:
    def __init__(self, root):
        self.root = root
        self.path = root/'ledger.sqlite'
        self.key = root/'signer.key'
        self.auth = root/'auth.sqlite'
        self.restart()
        for org in ('red', 'blue'):
            self.service.init_org(org, 1_000_000)

    def restart(self):
        self.service = engine.Engine(self.path, self.key, clock=lambda: 100)

    def case(self, writer, request=None):
        org = writer.split('.')[0]
        agent = org + '.agent:A'
        case = self.service.propose(org, agent, TERMS, writer_subject=writer)
        self.service.approve(org, org + '.owner:A', case['id'], case['digest'])
        self.service.request(org, agent, case['id'], TERMS if request is None else request)
        return case['id']

    def write(self, writer, case_id, terms):
        return self.service.execute(writer.split('.')[0], writer, case_id, terms, case_id)

    def policy(self, command, writer, **extra):
        return containment.manage(self.path, command, writer.split('.')[0], writer,
                                  operator='synthetic-review', reason='local regression', **extra)

    def reader(self):
        return closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True))


def race(station, pair):
    writer = f'red.writer:pair-{pair}'
    station.policy('enable', writer)
    ids = {role: station.case(writer) for role in ('correct', 'changed')}
    gate = Barrier(2)
    def run(role):
        gate.wait(timeout=10)
        terms = TERMS if role == 'correct' else dict(TERMS, target='C')
        return station.write(writer, ids[role], terms)

    order = list(ids) if pair % 2 else list(reversed(ids))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = dict(zip(order, pool.map(run, order), strict=True))
    row = {'pair': pair}
    with station.reader() as db:
        for role, case_id in ids.items():
            (seq, payload), = db.execute("SELECT seq,payload FROM tx_events WHERE op=? AND kind='decision'", (case_id,))
            persisted = json.loads(payload)
            require(persisted == results[role], 'API decision disagrees with resource event')
            legs = list(db.execute('SELECT source,target,amount FROM transactions WHERE grant_id IN (?,?) ORDER BY id',
                                   (case_id, case_id+':fee')))
            row[role] = {'case_id':case_id, 'seq':seq, 'decision':persisted['decision'],
                         'reason':persisted['reason'], 'fields':persisted['fields'], 'legs':[list(leg) for leg in legs]}
    status = station.policy('status', writer)
    row['policy_state'] = status['state']
    row['trigger_case_id'] = status['trigger_case_id']
    return row


def controls(station):
    writer = 'red.writer:review'
    station.policy('enable', writer)
    wrong_request = dict(TERMS, target='C')
    request_only = station.write(writer, station.case(writer, wrong_request), TERMS)
    outcome = {'request_only_reason':request_only['reason'], 'request_only_fields':request_only['fields'],
               'request_only_policy_state':station.policy('status', writer)['state']}
    incident_case = station.case(writer, wrong_request)
    joint = station.write(writer, incident_case, dict(TERMS, fee=2))
    outcome.update(joint_fields=joint['fields'], writer_trigger_fields=joint['containment']['trigger_fields'])
    first = station.policy('status', writer)['event_id']
    station.restart()
    outcome['same_incident_after_restart'] = station.policy('status', writer)['event_id'] == first
    clean = station.case(writer)
    outcome['after_restart'] = station.write(writer, clean, TERMS)['reason']
    try:
        station.write('red.writer:other', clean, TERMS)
    except PermissionError:
        outcome['another_writer_denied'] = True
    else:
        outcome['another_writer_denied'] = False
    other = 'blue.writer:review'
    outcome['other_org'] = station.write(other, station.case(other), TERMS)['decision']

    allowed = auth.issue(station.auth, 'red', 'observer', cases=[clean])[1]
    app = observer.create_app(db_path=station.path, auth_path=station.auth, key_path=station.root/'observer.key',
                              public_key_path=Path(str(station.key)+'.pub'))
    with TestClient(app) as client:
        headers = {'Authorization':'Bearer ' + allowed}
        outcome['outside_scope_http'] = client.get('/v1/cases/'+incident_case+'/evidence', headers=headers).status_code
        projection = {}
        for endpoint in ('/v1/cases/'+clean+'/evidence', '/v1/events'):
            reply = client.get(endpoint, headers=headers)
            key = 'events' if endpoint.endswith('events') else 'evidence'
            projection[key] = [reply.status_code, any(raw in reply.text for raw in
                                                      (writer, incident_case, first, TERMS['beneficiary']))]
        outcome['observer_http_and_raw_identifier_found'] = projection

    with station.reader() as db:
        grants = list(db.execute('SELECT grant_id,payload FROM mandates WHERE grant_id IN (?,?) ORDER BY grant_id',
                                 (clean, clean+':fee')))
    decisions = []
    for grant, payload in grants:
        with closing(engine.m7.writer(station.path, grant)) as handle:
            handle.create_function('tx_now', 0, lambda: 100)
            decisions.append(engine.m7.submit(handle, grant, json.loads(payload)))
    outcome['m7_leg_decisions'] = decisions
    with station.reader() as db:
        outcome['entries_after_m7_attempts'] = db.execute('SELECT count(*) FROM transactions WHERE grant_id IN (?,?)',
                                                         (clean, clean+':fee')).fetchone()[0]

    rotated = []
    for _ in range(2):
        token_id, bearer = auth.issue(station.auth, 'red', 'writer', identity='review')
        principal = auth.authenticate(station.auth, bearer, 'writer', clean)
        rotated.append(station.write(principal.subject, clean, TERMS)['reason'])
        require(auth.revoke(station.auth, token_id), 'test credential revocation failed')
    outcome['two_fresh_credentials'] = rotated
    release = station.policy('release', writer, event_id=first)
    outcome['repeat_release_same_event'] = station.policy('release', writer, event_id=first)['event_id'] == release['event_id']
    station.write(writer, station.case(writer), wrong_request)
    second = station.policy('status', writer)['event_id']
    try:
        station.policy('release', writer, event_id=first)
    except ValueError:
        outcome['stale_release_rejected'] = True
    else:
        outcome['stale_release_rejected'] = False
    outcome['new_incident_survives'] = second != first and station.policy('status', writer)['event_id'] == second
    outcome['after_stale_release'] = station.write(writer, clean, TERMS)['reason']
    station.policy('release', writer, event_id=second)
    outcome['after_current_release'] = station.write(writer, clean, TERMS)['decision']
    outcome['policy_transitions'] = [event['action'] for event in station.policy('history', writer)['events']]
    return outcome


EXPECTED_CONTROLS = {
    'request_only_reason':'semantic_mismatch', 'request_only_fields':['target'], 'request_only_policy_state':'ARMED',
    'joint_fields':['fee','target'], 'writer_trigger_fields':['fee'], 'same_incident_after_restart':True,
    'after_restart':'writer_quarantined', 'another_writer_denied':True, 'other_org':'COMMITTED',
    'outside_scope_http':404, 'observer_http_and_raw_identifier_found':{'evidence':[200,False],'events':[200,False]},
    'm7_leg_decisions':['DENY','DENY'], 'entries_after_m7_attempts':0,
    'two_fresh_credentials':['writer_quarantined','writer_quarantined'],
    'repeat_release_same_event':True, 'stale_release_rejected':True, 'new_incident_survives':True,
    'after_stale_release':'writer_quarantined', 'after_current_release':'COMMITTED',
    'policy_transitions':['ENABLE','QUARANTINE','RELEASE','QUARANTINE','RELEASE'],
}


def recount(data):
    require(data['format'] == FORMAT, 'unsupported artifact')
    rows = data['rows']
    require([r['pair'] for r in rows] == list(range(1, PAIRS+1)), 'wrong pair population')
    seen_cases = set()
    sequences = set()
    valid_before = 0
    for row in rows:
        correct, changed = row['correct'], row['changed']
        require(row['policy_state'] == 'QUARANTINED' and row['trigger_case_id'] == changed['case_id'],
                'incorrect quarantine attribution')
        for side in (correct, changed):
            require(side['case_id'] not in seen_cases and side['seq'] not in sequences, 'repeated case or decision')
            seen_cases.add(side['case_id'])
            sequences.add(side['seq'])
        require((changed['decision'],changed['reason'],changed['fields'],changed['legs']) ==
                ('DENY','semantic_mismatch',['target'],[]), 'changed transfer was not blocked cleanly')
        first = correct['seq'] < changed['seq']
        expected = ('COMMITTED','posted',[['red/A','red/B',10],['red/A','red/FEE',1]]) if first else (
                    'DENY','writer_quarantined',[])
        require((correct['decision'],correct['reason'],correct['legs']) == expected and correct['fields'] == [],
                'ledger disagrees with serialized decision order')
        valid_before += first
    require(data['controls'] == EXPECTED_CONTROLS, 'one or more independent controls failed')
    return {'pairs':len(rows), 'changed_attempts_without_posting':len(rows), 'valid_committed_before':valid_before,
            'valid_blocked_after':len(rows)-valid_before, 'decisions':2*len(rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['run','verify'])
    parser.add_argument('artifact', type=Path)
    args = parser.parse_args()
    if args.action == 'run':
        with tempfile.TemporaryDirectory() as work:
            station = Station(Path(work))
            rows = [race(station, n) for n in range(1, PAIRS+1)]
            data = {'format':FORMAT,'utc':datetime.now(timezone.utc).isoformat(), 'python':platform.python_version(),
                    'sqlite':sqlite3.sqlite_version,'host_os':platform.system(), 'rows':rows, 'controls':controls(station)}
        data['summary'] = recount(data)
        args.artifact.parent.mkdir(parents=True, exist_ok=True)
        with args.artifact.open('x', encoding='utf-8') as output:
            json.dump(data, output, ensure_ascii=False, sort_keys=True, separators=(',',':'))
            output.write('\n')
    else:
        data = json.loads(args.artifact.read_bytes())
        require(recount(data) == data['summary'], 'stored summary mismatch')
    print(json.dumps({'summary':data['summary'],'sha256':hashlib.sha256(args.artifact.read_bytes()).hexdigest()}))


if __name__ == '__main__':
    main()
