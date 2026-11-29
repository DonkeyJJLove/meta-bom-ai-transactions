"""Paired order/control protocol tests against a loopback transport stub, without LLM inference."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import large_model_eval as campaign, local_model_eval as local, order_probe as probe
from .test_local_model_eval import MODEL, PIN, stub_api


class TestOrderProbe(unittest.TestCase):
    def test_field_reversal_preserves_all_array_orders(self):
        data = {'events': [[4, {'z': 123, 'a': None}], [2, 1]], 'terms': [], 'unicode': 'Zażółć'}
        prompt = local.GUIDE + json.dumps(data, separators=(',', ':'))
        changed = probe.probe_prompt(prompt, probe.PERMUTED)
        decoded = json.loads(changed[len(local.GUIDE):])
        self.assertEqual(decoded, data)
        self.assertEqual(list(decoded), list(reversed(data)))
        self.assertEqual(list(decoded['events'][0][1]), ['a', 'z'])
        self.assertEqual(probe.probe_prompt(changed, probe.PERMUTED), prompt)
        self.assertEqual(probe.probe_prompt(prompt, probe.CONTROL), prompt)

    def test_counting_uses_paired_valid_answers_with_unknown(self):
        rows = [dict(base_verdict=b, probe_verdict=p, reference='UNKNOWN') for b,p in [
            ('CONFIRMED','UNKNOWN'), ('UNKNOWN','BLOCKED'), ('BLOCKED','VIOLATION'),
            ('UNKNOWN','UNKNOWN'), (None,'UNKNOWN'), ('BLOCKED',None), (None,None)]]
        score = probe.counts(rows)
        self.assertEqual([score[k] for k in ('attempted','valid_pairs','invalid_pairs','changed_verdict',
                                             'improved','worsened','changed_both_incorrect')], [7,4,3,3,1,1,1])
        self.assertEqual(score['changed_fraction_of_valid_pairs'], .75)
        self.assertEqual(score['base_unknown_in_valid_pairs'], 2)
        self.assertIsNone(probe.counts([])['changed_fraction_of_valid_pairs'])

    def test_paired_archive_transport_and_recount(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            corpus, baseline, out = root/'corpus', root/'baseline', root/'out'
            campaign.prepare(corpus)
            manifest, fixtures = campaign.load_dataset(corpus)
            jobs = probe.select_jobs(fixtures)
            shuffled = list(reversed(fixtures))
            self.assertEqual(jobs, probe.select_jobs(shuffled))
            self.assertEqual(Counter(arm for arm,_ in jobs), {probe.PERMUTED:105, probe.CONTROL:21})
            by_id = {r['case_id']:r for r in fixtures}
            groups = {(by_id[c]['scenario'],by_id[c]['seed']) for arm,c in jobs if arm==probe.PERMUTED}
            self.assertEqual(len(groups),105)
            self.assertEqual(len({by_id[c]['scenario'] for arm,c in jobs if arm==probe.CONTROL}),21)
            with self.assertRaises(ValueError):
                probe.select_jobs(fixtures[:-1])
            baseline.mkdir()
            meta = {k:manifest[k] for k in ('fixture_sha256','guide_sha256','schema_sha256','cases')}
            meta.update(model=MODEL, backend='ollama', expected_digest=PIN, digest_before=PIN, digest_after=PIN,
                        identity_stable=True, run_complete=True, stop_reason='complete', completed=len(fixtures),
                        remaining=0, correct=len(fixtures), incorrect=0, no_valid_answer=0,
                        options=campaign.OPTIONS, timeout_s=5, client_sha256=campaign.version_hash(local),
                        runner_sha256=campaign.version_hash(campaign),
                        elapsed_s=10.5, sessions=[{'from_idx':0, 'to_idx':len(fixtures),
                                                  'digest_before':PIN, 'digest_after':PIN}])
            local.write_summary(baseline/'summary.json', meta)
            with (baseline/'cases.jsonl').open('w') as stream:
                for fx in fixtures:
                    row = campaign.base_row(fx, MODEL, PIN, 'fixture','ollama_metrics')
                    answer = fx['oracle_observable']
                    row.update(model_verdict=answer, model_response_text=json.dumps({'verdict':answer}), elapsed_s=.01)
                    stream.write(json.dumps(row)+'\n')
            with stub_api() as (url, calls):
                result = probe.run(corpus, baseline, out, url)
            self.assertTrue(result['run_complete'])
            archive = out/'pairs.jsonl'
            rows = [json.loads(line) for line in archive.read_bytes().splitlines()]
            sent = [call for call in calls if isinstance(call, dict)]
            self.assertEqual(len(sent),126)
            for call,row in zip(sent,rows,strict=True):
                self.assertEqual(call['options'],campaign.OPTIONS)
                self.assertEqual(call['format'],local.SCHEMA)
                self.assertEqual(call['model'],MODEL)
                prompt = call['prompt']
                source = local.make_prompt(by_id[row['case_id']])
                self.assertEqual(prompt == source,row['arm']==probe.CONTROL)
                self.assertEqual(probe.sha(prompt),row['probe_prompt_sha256'])
                self.assertEqual(json.loads(prompt[len(local.GUIDE):]),json.loads(source[len(local.GUIDE):]))
                self.assertEqual(json.loads(source[len(local.GUIDE):]).keys(),
                                 {'case_id','events','terms','receipt','checkpoint'})
            self.assertEqual(probe.recount(corpus,baseline,out),result['metrics'])
            raw = archive.read_bytes()
            rows[0]['probe_verdict'] = 'INVALID'
            archive.write_text(''.join(json.dumps(row)+'\n' for row in rows))
            with self.assertRaisesRegex(ValueError,'raw response'):
                probe.recount(corpus,baseline,out)
            archive.write_bytes(raw)
            meta['options'] = dict(campaign.OPTIONS, seed=21)
            local.write_summary(baseline/'summary.json', meta)
            with self.assertRaisesRegex(ValueError,'options|matching inference settings'):
                probe.context(corpus,baseline)

    def test_llamacpp_identity_same_budget_and_truncation(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            corpus, baseline, out = root/'corpus', root/'baseline', root/'out'
            campaign.prepare(corpus)
            manifest, rows = campaign.load_dataset(corpus)
            fixture = root/'stub.gguf'
            fixture.write_bytes(b'GGUF-test-fixture')
            pin = hashlib.sha256(fixture.read_bytes()).hexdigest()
            baseline.mkdir()
            cfg = {k:manifest[k] for k in ('fixture_sha256','guide_sha256','schema_sha256','cases')}
            cfg.update(backend='llama.cpp',model=fixture.name,expected_digest=pin,digest_before=pin,
                       digest_after=pin,identity_stable=True,run_complete=True,stop_reason='complete',
                       completed=len(rows),remaining=0,correct=len(rows),incorrect=0,no_valid_answer=0,
                       options=probe.completion.OPTIONS,timeout_s=5,client_sha256=campaign.version_hash(local),
                       runner_sha256=campaign.version_hash(campaign), elapsed_s=105.,
                       sessions=[{'from_idx':0,'to_idx':len(rows),'digest_before':pin,'digest_after':pin}])
            local.write_summary(baseline/'summary.json',cfg)
            with (baseline/'cases.jsonl').open('w') as stream:
                for fx in rows:
                    row=campaign.base_row(fx,fixture.name,pin,'fixture','model_metrics')
                    answer=fx['oracle_observable']
                    row.update(model_response_text=json.dumps({'verdict':answer}),model_verdict=answer,elapsed_s=.1)
                    stream.write(json.dumps(row)+'\n')
            calls = []
            def transport(address,path,timeout,payload=None):
                if path == '/v1/models':
                    return {'data':[{'id':str(fixture)}]}
                self.assertEqual(path,'/v1/chat/completions')
                self.assertEqual(payload['max_tokens'],64)
                self.assertEqual(payload['reasoning_effort'],'low')
                self.assertEqual(payload['seed'],7901)
                calls.append(payload['messages'][0]['content'])
                return {'model':str(fixture),'choices':[{'finish_reason':'length','message':{
                        'role':'assistant','content':'{"verdict":"CONFIRMED"}'}}]}
            with patch.object(local, 'request', side_effect=transport):
                result=probe.run(corpus,baseline,out)
            self.assertEqual(len(calls),126)
            metrics = result['metrics'][probe.PERMUTED]
            self.assertEqual(metrics['valid_pairs'],0)
            self.assertEqual(metrics['probe_errors_by_reason'],{'generation_limit':105})
            self.assertEqual(probe.recount(corpus, baseline, out),result['metrics'])
            cfg['options']=dict(cfg['options'],max_tokens=256)
            local.write_summary(baseline/'summary.json',cfg)
            with self.assertRaisesRegex(ValueError,'64-token'):
                probe.context(corpus,baseline)


if __name__ == '__main__':
    unittest.main()
