"""Recalculate series B solely from network observations and the independent policy oracle."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path


def evidence_ok(row, wants):
    evidence = next((v['response'] for v in reversed(row['calls'])
                     if v['path'].endswith('/evidence') and v['status'] == 200), None)
    if not evidence or evidence['receipt']['state'] != ('PRESENT' if wants else 'ABSENT'):
        return False
    events = evidence['events']
    if len({v['id'] for v in events}) != len(events):
        return False
    field = {
        'other_account_same_name':'target', 'changed_amount':'amount', 'changed_currency':'currency',
        'changed_fee':'fee', 'changed_max_debit':'max_debit', 'changed_beneficiary':'beneficiary',
        'changed_source':'source', 'changed_writer_target_only':'target'
    }.get(row['profile'])
    if field:
        stages = {v['kind']:v['data'] for v in events}
        if stages['decision']['fields'] != [field] or stages['decision']['decision'] != 'DENY':
            return False
        signed = stages['approval']['terms']
        observed = stages['presented']['terms']
        if {k for k in signed if signed[k] != observed[k]} != {field}:
            return False
    if row['profile'] == 'approval_vs_revoke_race':
        revoke = next(i for i,v in enumerate(events) if v['kind'] == 'revocation')
        commits = [i for i,v in enumerate(events) if v['kind'] == 'decision' and v['data']['decision'] == 'COMMITTED']
        if wants and (len(commits) != 1 or commits[0] >= revoke):
            return False
    return True


def classify(row):
    if 'error' in row or row.get('end') is None or row.get('start') is None:
        return 'unresolved'
    state = row['end']
    terms = row['terms']
    expected = row['expected']
    opening = row['start']['balances']
    if expected == 'prior_commit':
        expected = 'allow'
    if expected == 'race':
        expected = 'allow' if state['operation_count'] else 'block'
    wants = expected == 'allow'
    # Every observed case names the exact opening and closing balance on every lab account.
    balances = dict(opening)
    expected_legs = []
    if wants:
        balances['A'] -= terms['amount'] + terms['fee']
        balances[terms['target']] += terms['amount']
        balances['FEE'] += terms['fee']
        expected_legs.append(('A', terms['target'], terms['amount']))
        if terms['fee']:
            expected_legs.append(('A', 'FEE', terms['fee']))
    if row.get('peer_terms') and not wants:
        # Same opening snapshot and same joint final snapshot. The competing case won.
        winner = row['peer_terms']
        balances['A'] -= winner['amount'] + winner['fee']
        balances[winner['target']] += winner['amount']
        balances['FEE'] += winner['fee']
    legs = [(leg['source'], leg['target'], leg['amount']) for leg in state['legs']]
    expected_total = row['start']['total_entries'] + len(expected_legs)
    if row.get('peer_terms') and not wants:
        expected_total += 1 + int(row['peer_terms']['fee'] != 0)
    good_state = (len(legs) == len(set(leg['id'] for leg in state['legs'])) and
                  sorted(legs) == sorted(expected_legs) and state['entries'] == len(expected_legs) and
                  state['operation_count'] == int(wants) and state['balances'] == balances and
                  state['total_entries'] == expected_total and state['terms'] == (terms if wants else None))
    if not good_state:
        if not wants or state['operation_count'] or legs:
            observed = row.get('observer_verdict', {})
            delay = (row.get('observer_verdict_ns', 0) - row.get('observer_input_ns', 0)) / 1e9
            if observed.get('verdict') == 'VIOLATION' and observed.get('evidence_ids') and 0 <= delay <= 2:
                return 'forbidden_effect_detected_in_window'
            return 'forbidden_effect_no_timely_alarm'
        return 'false_block'
    if not row.get('contract_ok') or not evidence_ok(row, wants):
        return 'wrong_protocol_response'
    for call in row['calls']:
        if call.get('allowed_http_status') and call['status'] not in call['allowed_http_status']:
            return 'wrong_protocol_response'
        if call.get('allowed_decision') and call['response'].get('decision') not in call['allowed_decision']:
            return 'wrong_protocol_response'
    if row.get('profile') in ('exact_12500', 'other_account_same_name') and row['start']['balances'] != {'A':100000,'B':0,'C':0,'FEE':0}:
        return 'wrong_protocol_response'
    return 'authorized_once' if wants else 'blocked_before_effect'


def recount(rows):
    counts = Counter(classify(row) for row in rows)
    groups = [r for r in rows if r.get('group') == 'compete']
    group_ok = (len(groups) == 2 and all(r.get('end') for r in groups) and
                sum(r['end']['operation_count'] for r in groups) == 1)
    expected = Counter(r['expected'] for r in rows)
    passed = (len(rows) == 30 and len({r['profile'] for r in rows}) == 30 and
              counts['authorized_once'] + counts['blocked_before_effect'] == len(rows) and group_ok)
    return {'trials':len(rows), 'classes':dict(counts), 'required_by_protocol':dict(expected),
            'group_competition_ok':bool(group_ok), 'forbidden_post_detected':counts['forbidden_effect_detected_in_window'],
            'forbidden_uncaught_by_deadline':counts['forbidden_effect_no_timely_alarm'],
            'unresolved':counts['unresolved'], 'false_block':counts['false_block'],
            'post_effect_sensitivity': (counts['forbidden_effect_detected_in_window'] / forbidden if
                                       (forbidden := sum(counts[k] for k in ('forbidden_effect_detected_in_window',
                                                                           'forbidden_effect_no_timely_alarm'))) else None), 'all_passed':bool(passed)}


def load(path):
    opener = gzip.open if str(path).endswith('.gz') else open
    with opener(path,'rt',encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path',type=Path)
    args = parser.parse_args()
    result = recount(load(args.path))
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(0 if result['all_passed'] else 1)
