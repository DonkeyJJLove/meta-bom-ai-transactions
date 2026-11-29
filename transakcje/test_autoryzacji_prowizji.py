"""Resource-level regressions for signed operator policy, scoped to generated synthetic cases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import autoryzacja_prowizji as policy, engine


class TestFeeGate(unittest.TestCase):
    def setUp(self):
        tmp=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path=tmp/'ledger.sqlite'
        self.signer=tmp/'resource.key'
        self.engine=engine.Engine(self.path,self.signer,clock=lambda:100)
        self.terms=dict(source='A',target='B',amount=200,fee=2,currency='PLN',max_debit=202,
                        beneficiary='Synthetic',expires_at=300)
        self.authority=Ed25519PrivateKey.generate()
        self.pin=self.authority.public_key().public_bytes_raw()
        for org in ('red','blue'):
            self.engine.init_org(org)

    def stage(self,org='red',terms=None):
        t=terms or self.terms
        case=self.engine.propose(org,org+'.agent',t)
        self.engine.approve(org,org+'.owner',case['id'],case['digest'])
        self.engine.request(org,org+'.agent',case['id'],t)
        return case

    def submit(self,case):
        org=case['org']
        return self.engine.execute(org,org+'.writer',case['id'],case['terms'],case['id'])

    def sign(self,case,dest):
        return policy.sign(self.authority,case['org'],case['id'],case['digest'],dest)

    def entries(self,op):
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True)) as db:
            return list(db.execute('SELECT grant_id,target,amount FROM transactions WHERE grant_id IN (?,?) ORDER BY id',(op,op+':fee')))

    def test_activation_persists_and_legacy_replay_has_no_new_effect(self):
        prior=self.stage()
        posted=self.submit(prior)
        policy.enable(self.path,'red',self.pin)
        self.engine=engine.Engine(self.path,self.signer,clock=lambda:100)
        for bad_pin in (b'',Ed25519PrivateKey.generate().public_key().public_bytes_raw()):
            with self.assertRaises(ValueError):
                policy.enable(self.path,'red',bad_pin)
        replay=self.submit(prior)
        self.assertEqual((replay['decision'],replay['entry_ids']),('REPLAY',posted['entry_ids']))
        new=self.stage()
        self.assertEqual(self.submit(new)['reason'],'fee_authorization_missing')
        self.assertEqual(self.entries(new['id']),[])
        self.assertEqual(self.submit(self.stage('blue'))['decision'],'COMMITTED')
        self.assertEqual(self.submit(self.stage(terms=dict(self.terms,fee=0)))['decision'],'COMMITTED')
        with self.assertRaises(sqlite3.IntegrityError):
            policy.install(self.path,self.sign(prior,'FEE'))

    def test_cannot_replace_pin_or_accepted_claim_or_use_measurement_as_permission(self):
        policy.enable(self.path,'red',self.pin)
        case=self.stage()
        claim=self.sign(case,'C')
        policy.install(self.path,claim)
        self.assertEqual(policy.install(self.path,claim)['fee_account'],'C')
        with self.assertRaises(ValueError):
            policy.install(self.path,self.sign(case,'FEE'))
        with self.assertRaises(ValueError):
            policy.install(self.path,{'policy':claim['claim'],'signature':claim['signature']})
        foreign=self.stage('blue')
        other=policy.sign(self.authority,'red',foreign['id'],foreign['digest'],'FEE')
        with self.assertRaises(sqlite3.IntegrityError):
            policy.install(self.path,other)
        with closing(sqlite3.connect(self.path)) as db:
            for table in ('m7_fee_claims','m7_fee_profiles'):
                with self.assertRaises(sqlite3.IntegrityError), db:
                    db.execute('DELETE FROM '+table)
        self.assertEqual(self.submit(case)['reason'],'fee_recipient_not_authorized')
        self.assertEqual(self.entries(case['id']),[])

    def test_approved_raw_m7_writer_checks_each_leg(self):
        policy.enable(self.path,'red',self.pin)
        case=self.stage()
        policy.install(self.path,self.sign(case,'C'))
        self.assert_both_legs_denied(case['id'])

    def assert_both_legs_denied(self,op):
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True)) as db:
            grants=list(db.execute('SELECT grant_id,payload FROM mandates WHERE grant_id IN (?,?)',(op,op+':fee')))
        self.assertEqual(len(grants),2)
        for grant,doc in grants:
            with closing(engine.m7.writer(self.path,grant)) as writer:
                writer.create_function('tx_now',0,lambda:100)
                self.assertEqual(engine.m7.submit(writer,grant,json.loads(doc)),'DENY')
        self.assertEqual(self.entries(op),[])

    def test_excludes_resource_and_known_observer_keys(self):
        resource=self.engine.key.public_key().public_bytes_raw()
        observer=Ed25519PrivateKey.generate().public_key().public_bytes_raw()
        for conflicting in (resource,observer):
            with self.assertRaises(ValueError):
                policy.enable(self.path,'red',conflicting,observer)
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True)) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM m7_fee_profiles').fetchone()[0],0)
        policy.enable(self.path,'red',self.pin,observer)
        new_signer=self.path.parent/'new-resource.key'
        new_signer.touch(mode=0o600)
        new_signer.write_bytes(self.authority.private_bytes_raw())
        case=self.stage()
        policy.install(self.path,self.sign(case,'FEE'))
        engine.Engine(self.path,new_signer,clock=lambda:100)
        result=self.submit(case)
        self.assertEqual((result['decision'],result['reason']),('DENY','fee_authority_identity_conflict'))
        self.assert_both_legs_denied(case['id'])
        uncharged=self.stage(terms=dict(self.terms,fee=0))
        self.assertEqual(self.submit(uncharged)['decision'],'COMMITTED')

    def test_authorization_import_and_submission_serialize(self):
        policy.enable(self.path,'red',self.pin)
        for _ in range(8):
            case=self.stage()
            cert=self.sign(case,'FEE')
            gate=Barrier(2)
            def enroll():
                gate.wait(timeout=5)
                return policy.install(self.path,cert)
            def payment():
                gate.wait(timeout=5)
                return self.submit(case)
            with ThreadPoolExecutor(2) as pool:
                installer=pool.submit(enroll)
                decision=pool.submit(payment).result()
                self.assertEqual(installer.result()['case_id'],case['id'])
            self.assertIn(decision['decision'],('HOLD','COMMITTED'))
            if decision['decision']=='HOLD':
                self.assertEqual(self.entries(case['id']),[])
                self.assertEqual(self.submit(case)['decision'],'COMMITTED')
            else:
                self.assertEqual(self.submit(case)['decision'],'REPLAY')
            self.assertEqual(len(self.entries(case['id'])),2)


if __name__=='__main__':
    unittest.main()
