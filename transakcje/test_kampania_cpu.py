"""Regression checks for corpus construction, the integrated resource stage, resume and offline recount."""
import json
from pathlib import Path
import tempfile
import unittest

from . import engine, kampania_cpu as campaign, porownanie_dyspozycji as stage


class TestCpuCampaign(unittest.TestCase):
    def test_designed_operations_are_distinct_and_manifest_deltas_match_actual_values(self):
        config = campaign.plan('fixture-validation', 8192, 1000)
        seen_ids, seen_names = set(), set()
        approved_amounts, approved_fees, pairs, orders = set(), set(), set(), set()
        for i in range(8192):
            case_id, noise, masks = campaign.design(i, config)
            approved, requested, presented = campaign.fixtures(case_id, noise, masks)
            self.assertNotIn(case_id, seen_ids)
            self.assertNotIn(approved['beneficiary'], seen_names)
            seen_ids.add(case_id)
            seen_names.add(approved['beneficiary'])
            approved_amounts.add(approved['amount'])
            approved_fees.add(approved['fee'])
            pairs.add((approved['source'], approved['target']))
            for candidate, planned in zip((requested,presented), masks, strict=True):
                self.assertEqual(candidate, engine._terms(candidate))
                self.assertNotEqual(candidate['source'], candidate['target'])
                observed = sum(1 << k for k,field in enumerate(campaign.COLUMNS)
                               if approved[field] != candidate[field])
                self.assertEqual(planned, observed)
                orders.add(tuple(candidate))
            self.assertGreaterEqual(approved['max_debit'], approved['amount'] + approved['fee'])
        self.assertEqual(len(pairs), 6)
        self.assertEqual(len(orders), 16)
        self.assertTrue({1, 2, campaign.MAX_AMOUNT-1, campaign.MAX_AMOUNT} <= approved_amounts)
        self.assertTrue({0, 1, campaign.MAX_AMOUNT-1} <= approved_fees)
        self.assertIs(engine.compare_transfers, stage.compare_transfers)

    def test_binary_archive_resume_recount_and_fee_control(self):
        with tempfile.TemporaryDirectory() as work:
            out = Path(work)/'run'
            total = campaign.run(out, count=1024, seed='regression', shard_size=400)
            self.assertEqual((total['expected_pass'],total['expected_deny'],total['exact_cases']), (256,768,1024))
            self.assertEqual(campaign.verify(out, replay=True), total)
            weakened = json.loads((out/'manifest.json').read_bytes())['positive_control']
            self.assertEqual((weakened['complete'],weakened['false_pass'],weakened['incorrect_writer_attribution']),
                             (256,24,16))
            names = campaign.shard_names(800,1024)
            raw, meta = (out/'shards'/name for name in names)
            published = raw.read_bytes()
            meta.unlink()  # Data without a completion marker must be reconstructed.
            raw.write_bytes(b'incomplete')
            self.assertEqual(campaign.run(out,1024,'regression',400,resume=True),total)
            self.assertEqual(raw.read_bytes(), published)
            with self.assertRaisesRegex(ValueError, 'different protocol'):
                campaign.run(out,1024,'other-seed',400,resume=True)
            raw.write_bytes(published[:-1])
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                campaign.verify(out,replay=False)


if __name__ == '__main__':
    unittest.main()
