"""Explicit, ephemeral test observations for the offline recount; no inference service."""
import csv
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest

from . import large_model_eval as runner
from . import large_model_report as audit

PIN = '42'*32


class ReportTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.frozen = self.root/'corpus'
        self.manifest = runner.prepare(self.frozen,['offline-unit'],1)
        _, self.fixtures = audit.read_corpus(self.frozen)

    def run_stub(self,name, generate=None, identify=None, backend='ollama', options=None):
        path = self.root/name
        runner.run_campaign(self.frozen,path,name,PIN,2,False,backend,identify or (lambda: PIN),
                            generate or (lambda _: ('{"verdict":"CONFIRMED"}',{})),options)
        return path

    @staticmethod
    def read(path):
        meta=json.loads((path/'summary.json').read_text())
        rows=list(map(json.loads,(path/'cases.jsonl').read_bytes().splitlines()))
        return meta, rows

    @staticmethod
    def save(path,meta,rows):
        (path/'summary.json').write_text(json.dumps(meta))
        (path/'cases.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))

    def test_matrices_pairing_and_unavailable(self):
        n=len(self.fixtures)
        first=self.run_stub('A')
        # Three genuine I/O failures retire this unit stub at the fifth attempt.
        sequence=iter(['{"verdict":"UNKNOWN"}','bad',None,None,None])
        def generate(_):
            value=next(sequence)
            if value is None:
                raise OSError('unit error')
            return value,{}
        second=self.run_stub('B',generate)
        result=audit.report(self.frozen,[first,second],{'uninstalled':'model unavailable locally'}, {'queued':'awaiting inference'})
        self.assertEqual((result['scenario_count'],len([p for p in result['methods']['A']['populations'] if p.startswith('scenario:')])),(21,21))
        truth='oracle_observable'
        rec=result['methods']['B']['populations']['all'][truth]
        self.assertEqual([rec[k] for k in ('planned','attempted','valid','errors','pending','unknown_predictions')],[n,5,1,4,n-5,1])
        self.assertEqual([len(rec['confusion']),len(rec['confusion']['VIOLATION'])],[4,5])
        self.assertEqual(sum(row['NO_ANSWER'] for row in rec['confusion'].values()),4)
        self.assertEqual(rec['elapsed_s']['n'],5)
        all_a=result['methods']['A']['populations']['all'][truth]
        v=sum(f[truth]=='VIOLATION' for f in self.fixtures.values())
        self.assertEqual((all_a['false_confirmed_on_violation'],all_a['violations_detected'],all_a['false_violation_alarms']), (v,0,0))
        self.assertIsNone(result['methods']['baseline']['populations']['all'][truth]['elapsed_s'])
        self.assertEqual(result['joint_completed']['n'],5)
        self.assertEqual(result['joint_completed']['methods']['A']['all'][truth]['attempted'],5)
        actual_pair=next(p for p in result['paired'] if p['left']=='A' and p['right']=='B')['populations']['all'][truth]
        eligible=list(self.fixtures.values())[:5]
        left_only=sum(r[truth]=='CONFIRMED' for r in eligible)
        right_only=int(eligible[0][truth]=='UNKNOWN')
        self.assertEqual([actual_pair[k] for k in ('common_attempted','both_valid','left_only_correct','right_only_correct','left_minus_right_accuracy_pp')],
                         [5,1,left_only,right_only,20*(left_only-right_only)])
        self.assertIsNone(result['unavailable']['uninstalled']['metrics'])
        self.assertEqual(result['unavailable']['uninstalled']['pending'],0)
        self.assertEqual(result['pending_models']['queued']['pending'],n)
        self.assertNotIn('queued',result['methods'])
        csvrows=list(csv.DictReader(io.StringIO(audit.csv_summary(result).decode())))
        single=next(r for r in csvrows if (r['method'],r['scope'],r['population'],r['reference'])==
                    ('A','joint','all','oracle_observable'))
        self.assertEqual((single['planned'],single['attempted'],single['token_budget']),('5','5','64'))
        self.assertEqual(next(r['status'] for r in csvrows if r['method']=='uninstalled'),'unavailable')
        with self.assertRaisesRegex(ValueError,'duplicate model run'):
            audit.report(self.frozen,[first,first])

    def test_partial_interrupted_without_duration(self):
        p=self.run_stub('A')
        m,rows=self.read(p)
        r=rows[0]
        r.update(error='interrupted_inflight',model_verdict=None,model_response_text=None,elapsed_s=None)
        m.update(remaining=len(rows)-1,completed=1,correct=0,incorrect=0,no_valid_answer=1,elapsed_s=0,
                 stop_reason='running',run_complete=False,digest_after=None,identity_stable=None)
        m.pop('sessions')
        self.save(p,m,[r])
        result=audit.report(self.frozen,[p])
        a=result['methods']['A']
        self.assertEqual(a['status'],'partial')
        self.assertFalse(a['final_identity_verified'])
        stats=a['populations']['all']['oracle_world']
        self.assertEqual((stats['errors'],stats['pending'],stats['elapsed_s']['n']),(1,20,0))
        self.assertIsNone(stats['accuracy_per_valid'])

    def test_failed_end_identity_quarantines_all_scores(self):
        ids=iter([PIN,'3f'*32])
        p=self.run_stub('A',identify=lambda:next(ids))
        result=audit.report(self.frozen,[p])
        q=result['quarantined']['A']
        self.assertEqual((q['attempted'],q['valid'],q['metrics']),(21,21,None))
        self.assertNotIn('A',result['methods'])
        self.assertTrue(all('A' not in (v['left'],v['right']) for v in result['paired']))

    def test_native_subset_plan_and_matching_intersection(self):
        broad=self.root/'large'
        runner.prepare(broad,['offline-unit'],2)
        p=self.run_stub('subset')
        large_path=self.root/'large-result'
        runner.run_campaign(broad,large_path,'broad',PIN,2,False,'ollama',lambda:PIN,
                            lambda _: ('{"verdict":"BLOCKED"}',{}))
        result=audit.report(broad,[large_path],configurations=[('budget 512',self.frozen,p)])
        model=result['methods']['budget 512']
        self.assertEqual(model['model'],'subset')
        self.assertEqual(model['native_planned'],21)
        self.assertEqual(model['outside_native_plan'],21)
        stats=model['populations']['all']['oracle_observable']
        self.assertEqual((stats['planned'],stats['attempted'],stats['pending']),(21,21,0))
        self.assertEqual(result['joint_completed']['n'],21)
        self.assertEqual(result['methods']['broad']['populations']['all']['oracle_observable']['attempted'],42)
        with self.assertRaisesRegex(ValueError,'outside primary corpus'):
            audit.report(self.frozen,[p],subset_runs=[(broad,large_path)])

    def test_truncation_even_if_raw_verdict_parses(self):
        p=self.run_stub('test.gguf',backend='llama.cpp',options=dict(audit.LLAMA_OPTIONS,max_tokens=180),
                        generate=lambda _: ('{"verdict":"CONFIRMED"}',{'finish_reason':'length'}))
        with self.assertRaisesRegex(ValueError, '64 tokens'):
            audit.report(self.frozen,[p])
        result=audit.report(self.frozen,[],configurations=[('test.gguf',self.frozen,p)])
        stats=result['methods']['test.gguf']['populations']['all']['oracle_observable']
        self.assertEqual((stats['attempted'],stats['valid'],stats['errors']),(21,0,21))

    def test_ollama_supplement_needs_explicit_identity_and_exact_controls(self):
        p=self.run_stub('qwen',options=dict(runner.OPTIONS,num_predict=512))
        with self.assertRaisesRegex(ValueError,'64 tokens'):
            audit.report(self.frozen,[p])
        result=audit.report(self.frozen,[],configurations=[('qwen-512',self.frozen,p)])
        self.assertEqual(result['methods']['qwen-512']['options'],dict(runner.OPTIONS,num_predict=512))
        meta,rows=self.read(p)
        meta['options']['temperature']=1
        self.save(p,meta,rows)
        with self.assertRaisesRegex(ValueError,'options'):
            audit.report(self.frozen,[],configurations=[('qwen-512',self.frozen,p)])

    def test_interrupted_prefix_and_journal_attestation(self):
        complete=self.run_stub('same-model')
        self.root=self.root/'prior'
        self.root.mkdir()
        sequence=iter([True,False,False,False])
        def generate(_):
            if next(sequence):
                return '{"verdict":"CONFIRMED"}',{}
            raise OSError('unit transport')
        archived=self.run_stub('same-model',generate)
        with (archived/'summary.json').open() as stream:
            summary=json.load(stream)
        summary.update(stop_reason='running',digest_after=None,identity_stable=None)
        summary.pop('sessions')
        (archived/'summary.tmp').write_text(json.dumps(summary))
        summary['completed']-=1
        (archived/'summary.json').write_text(json.dumps(summary))
        files=('summary.tmp','summary.json','progress.sqlite','cases.jsonl')
        attestation={'digest':PIN,'sha256':{k:audit.sha((archived/k).read_bytes()) for k in files}}
        (archived/'attestation.json').write_text(json.dumps(attestation))
        r=audit.report(self.frozen,[complete],repeat_runs=[(complete,archived)])
        proof=r['repeat_prefix'][0]
        self.assertEqual((proof['archived_summary_rows'],proof['common_cases_and_exact_prompt'],
                          proof['identical_final_text'],proof['identical_verdict_including_no_answer']),(3,4,1,1))
        self.assertFalse(proof['included_in_primary_counts'])
        (archived/'cases.jsonl').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError,'interrupted-export hash'):
            audit.repeat_prefix(self.manifest,self.fixtures,complete,archived)

    def test_tampered_inputs_or_counters_rejected(self):
        p=self.run_stub('unit')
        meta,rows=self.read(p)
        for key,value in [('model_digest','01'*32),('prompt_sha256','bad'),('reference','bad'),('case_id',rows[1]['case_id']),
                          ('model_response_text','{"verdict":"BLOCKED"}')]:
            with self.subTest(key=key):
                self.save(p,meta,[dict(rows[0],**{key:value}),*rows[1:]])
                with self.assertRaises(ValueError):
                    audit.read_run(p,self.manifest,self.fixtures)
        self.save(p,dict(meta,correct=333),rows)
        with self.assertRaisesRegex(ValueError,'checkpoint mismatch'):
            audit.read_run(p,self.manifest,self.fixtures)
        self.save(p,dict(meta,digest_after='ab'*32),rows)
        with self.assertRaisesRegex(ValueError,'per-session'):
            audit.read_run(p,self.manifest,self.fixtures)
        self.assertRaisesRegex(ValueError,'duplicate JSON key',audit.parse,'{"x":1,"x":1}')

    def test_replay_detects_forged_policy_reference_with_rehashed_manifest(self):
        packed=self.frozen/'fixtures.jsonl.gz'
        records=list(map(json.loads,gzip.decompress(packed.read_bytes()).splitlines()))
        records[0]['oracle_world']='tampered'
        raw=''.join(audit.calibration.canon(r)+'\n' for r in records).encode()
        packed.write_bytes(gzip.compress(raw))
        with self.assertRaisesRegex(ValueError,'hash mismatch'):
            audit.read_corpus(self.frozen)
        manifest=self.frozen/'manifest.json'
        manifest.write_text(json.dumps(dict(self.manifest,fixture_sha256=audit.sha(raw))))
        with self.assertRaisesRegex(ValueError,'ledger replay mismatch'):
            audit.read_corpus(self.frozen)


if __name__=='__main__':
    unittest.main()
