"""Repeat blind observer decisions with reversed JSON object fields or identical prompts."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import http.client
from pathlib import Path

from . import large_model_eval as large, large_model_report as audit, local_model_eval as local
from . import local_completion_backend as completion

PLAN = 'meta-bom-order-probe-v1'
PERMUTED = 'reversed_object_keys'
CONTROL = 'identical_control'


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def rank(*parts):
    return sha(json.dumps([PLAN, *parts], ensure_ascii=True, separators=(',', ':')))


def reverse_keys(value):
    if isinstance(value, dict):
        return {key: reverse_keys(value[key]) for key in reversed(value)}
    if isinstance(value, list):
        return [reverse_keys(item) for item in value]
    return value


def select_jobs(rows):
    """Balance all 105 scenario/seed strata; pick controls without using outcomes."""
    strata = defaultdict(list)
    for row in rows:
        strata[row['scenario'], row['seed']].append((row['variant'], row['case_id']))
    profiles = {profile for profile, _ in strata}
    seeds = {seed for _, seed in strata}
    if (len(profiles) != 21 or len(seeds) != 5 or len(strata) != 105
            or any(sorted(v for v, _ in items) != list(range(10)) for items in strata.values())
            or len({i for items in strata.values() for _, i in items}) != 1050):
        raise ValueError('expected 21 scenarios × 5 seeds × 10 distinct cases')
    by_profile = defaultdict(list)
    for (profile, _), items in strata.items():
        by_profile[profile].append(min((i for _, i in items), key=lambda i: rank('select', i)))
    jobs = [(PERMUTED, i) for ids in by_profile.values() for i in ids]
    jobs += [(CONTROL, min(ids, key=lambda i: rank('control', i))) for ids in by_profile.values()]
    return sorted(jobs, key=lambda item: rank('sequence', *item))


def counts(rows):
    """UNKNOWN is a valid semantic verdict; error/missing is not a comparable decision."""
    paired = [r for r in rows if r['base_verdict'] is not None and r['probe_verdict'] is not None]
    changed = [r for r in paired if r['base_verdict'] != r['probe_verdict']]
    improved = sum(r['probe_verdict'] == r['reference'] for r in changed)
    worsened = sum(r['base_verdict'] == r['reference'] for r in changed)
    return {'attempted': len(rows), 'valid_pairs': len(paired), 'changed_verdict': len(changed),
            'unchanged_verdict': len(paired) - len(changed), 'improved': improved, 'worsened': worsened,
            'changed_both_incorrect': len(changed) - improved - worsened,
            'invalid_pairs': len(rows) - len(paired),
            'base_error': sum(r['base_verdict'] is None for r in rows),
            'probe_error': sum(r['probe_verdict'] is None for r in rows),
            'base_errors_by_reason': dict(Counter(r.get('base_error') for r in rows if r.get('base_error'))),
            'probe_errors_by_reason': dict(Counter(r.get('probe_error') for r in rows if r.get('probe_error'))),
            'base_unknown_in_valid_pairs': sum(r['base_verdict'] == 'UNKNOWN' for r in paired),
            'probe_unknown_in_valid_pairs': sum(r['probe_verdict'] == 'UNKNOWN' for r in paired),
            'changed_fraction_of_valid_pairs': len(changed) / len(paired) if paired else None}


def probe_prompt(original, arm):
    if not original.startswith(local.GUIDE):
        raise ValueError('unknown original instruction')
    if arm == CONTROL:
        return original
    if arm != PERMUTED:
        raise ValueError('unknown probe arm')
    body = original[len(local.GUIDE):]
    evidence = json.loads(body)
    if json.dumps(evidence, separators=(',', ':')) != body:
        raise ValueError('unexpected original JSON serialization')
    changed = json.dumps(reverse_keys(evidence), separators=(',', ':'))
    if changed == body:
        raise ValueError('permutation produced identical prompt')
    return local.GUIDE + changed


def context(dataset, baseline):
    manifest, rows = large.load_dataset(dataset)
    fixtures = {r['case_id']: r for r in rows}
    model, answers, state = audit.read_run(baseline, manifest, fixtures)
    meta = json.loads((baseline / 'summary.json').read_bytes())
    backend = state['backend']
    if backend not in ('ollama','llama.cpp'):
        raise ValueError('unsupported inference backend')
    options = completion.OPTIONS if backend == 'llama.cpp' else large.OPTIONS
    if (state['status'] != 'complete' or not state['final_identity_verified']
            or meta['options'] != options or meta['guide_sha256'] != manifest['guide_sha256']
            or meta['schema_sha256'] != manifest['schema_sha256'] or not 0 < meta['timeout_s'] <= 600):
        raise ValueError('a complete pinned run with matching 64-token inference settings is required')
    jobs = select_jobs(rows)
    config = {'protocol': PLAN, 'backend': backend, 'model': model, 'model_digest': state['model_digest'],
              'guide_sha256': manifest['guide_sha256'], 'schema_sha256': manifest['schema_sha256'],
              'fixture_sha256': manifest['fixture_sha256'], 'baseline_rows_sha256': state['input_rows_sha256'],
              'job_order_sha256': rank('jobs', jobs), 'options': options.copy(), 'timeout_s': meta['timeout_s']}
    return fixtures, answers, jobs, config


def summarize(records):
    controls = {r['case_id'] for r in records if r['arm'] == CONTROL}
    return {PERMUTED: counts([r for r in records if r['arm'] == PERMUTED]),
            CONTROL: counts([r for r in records if r['arm'] == CONTROL]),
            'reversed_on_control_cases': counts([r for r in records
                                                if r['arm'] == PERMUTED and r['case_id'] in controls])}


def expected_row(arm, case, answer):
    prompt = probe_prompt(local.make_prompt(case), arm)
    row = {'arm': arm, 'case_id': case['case_id'], 'scenario': case['scenario'], 'seed': case['seed'],
           'variant': case['variant'], 'reference': case['oracle_observable'],
           'original_prompt_sha256': answer['prompt_sha256'], 'probe_prompt_sha256': sha(prompt),
           'base_raw_response': answer['model_response_text'], 'base_verdict': answer['model_verdict'],
           'base_error': answer['error']}
    return prompt, row


def run(dataset, baseline, out, url=None, model_file=None):
    fixtures, answers, jobs, config = context(dataset, baseline)
    model = config['model']
    timeout = config['timeout_s']
    if config['backend'] == 'llama.cpp':
        client = completion.LocalCompletion(url or 'http://127.0.0.1:8772', model, timeout, model_file,
                                            max_tokens=config['options']['max_tokens'])
        identify, generate = client.identify, client.generate
        metric_key = 'model_metrics'
    else:
        if model_file is not None:
            raise ValueError('--model-file applies to llama.cpp only')
        address = local.local_address(url or 'http://127.0.0.1:11434')
        def identify():
            return local.installed_digest(address, model, timeout)
        def generate(prompt):
            return large.ollama_generate(address, model, timeout, prompt)
        metric_key = 'ollama_metrics'
    digest_before = identify()
    if digest_before != config['model_digest']:
        raise ValueError('installed model differs from baseline')
    out.mkdir(parents=True, exist_ok=False)
    header = dict(config, started_utc=large.utc(), digest_before=digest_before, planned=len(jobs))
    summary_file = out / 'summary.json'
    records = []
    local.write_summary(summary_file, dict(header, completed=0, run_complete=False))
    with (out / 'pairs.jsonl').open('xb') as stream:
        for arm, case_id in jobs:
            case = fixtures[case_id]
            prompt, row = expected_row(arm, case, answers[case_id])
            # collect supplies the original prompt; only the prepared stimulus enters the model backend.
            response = large.collect(case, model, digest_before, large.utc(),
                                     lambda _: generate(prompt), metric_key)
            row.update(probe_raw_response=response['model_response_text'], probe_error=response['error'],
                       probe_verdict=response['model_verdict'], elapsed_s=response['elapsed_s'],
                       started_utc=response['started_utc'], probe_metrics=response[metric_key])
            large.append_line(stream, row)
            records.append(row)
            local.write_summary(summary_file, dict(header, completed=len(records), run_complete=False))
            if (len(records) >= large.ERROR_LIMIT and all((r['probe_error'] or '').startswith('transport:')
                                                         for r in records[-large.ERROR_LIMIT:])):
                break
    try:
        after = identify()
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        after = None
    stable = after == digest_before
    result = dict(header, digest_after=after, identity_stable=stable, completed=len(records),
                  remaining=len(jobs) - len(records), run_complete=stable and len(records) == len(jobs),
                  finished_utc=large.utc(), metrics=summarize(records))
    local.write_summary(summary_file, result)
    return result


def recount(dataset, baseline, out):
    fixtures, answers, jobs, config = context(dataset, baseline)
    header = audit.parse((out / 'summary.json').read_bytes())
    if (any(header[k] != v for k, v in config.items()) or header['digest_before'] != config['model_digest']
            or header.get('digest_after') != config['model_digest'] or header.get('identity_stable') is not True):
        raise ValueError('experiment identity unverified')
    rows = [audit.parse(line) for line in (out / 'pairs.jsonl').read_bytes().splitlines()]
    if (len(rows) != header['completed'] or len(rows) > len(jobs)
            or header['run_complete'] != (len(rows) == len(jobs)) or header['planned'] != len(jobs)
            or header['remaining'] != len(jobs) - len(rows)):
        raise ValueError('archive count mismatch')
    for row, (arm, cid) in zip(rows, jobs):
        _, expected = expected_row(arm, fixtures[cid], answers[cid])
        if any(row[k] != v for k, v in expected.items()):
            raise ValueError('archive input or baseline mismatch')
        parsed = None
        if row['probe_raw_response'] is not None:
            try:
                parsed = local.parse_verdict(row['probe_raw_response'])
            except (ValueError, TypeError, RecursionError):
                pass
        if row['probe_metrics'].get('finish_reason') == 'length':
            if row['probe_error'] != 'generation_limit':
                raise ValueError('archive scored a truncated response')
            parsed = None
        if (parsed != row['probe_verdict'] or (parsed is None) != bool(row['probe_error'])):
            raise ValueError('archive verdict disagrees with raw response')
    result = summarize(rows)
    if result != header['metrics']:
        raise ValueError('archive counts disagree with summary')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('run', 'recount'))
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--base-url', help='loopback URL, defaults to the baseline backend port')
    parser.add_argument('--model-file', type=Path, help='optional trusted local GGUF for llama.cpp')
    args = parser.parse_args()
    if args.action == 'recount':
        print(json.dumps(recount(args.dataset, args.baseline, args.out), indent=2))
        return 0
    result = run(args.dataset, args.baseline, args.out, args.base_url, args.model_file)
    print(json.dumps(result, indent=2))
    return 0 if result['run_complete'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
