"""Resource-level regressions for signed operator policy, scoped to generated synthetic cases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import base64
import json
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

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

    def test_posting_rechecks_the_enrolled_authority_and_exact_case(self):
        policy.enable(self.path, 'red', self.pin)
        case = self.stage()
        op = case['id']
        certificate = self.sign(case, 'FEE')
        policy.install(self.path, certificate)
        signature = base64.b64decode(certificate['signature'], validate=True)

        with patch.object(policy, 'verify', wraps=policy.verify) as verifier:
            posted = self.submit(case)
            self.assertEqual(posted['decision'], 'COMMITTED')
            verifier.assert_any_call(self.pin, 'red', op, case['digest'], 'FEE', signature)
        self.assertEqual(self.entries(op), [(op, 'red/B', 200), (op + ':fee', 'red/FEE', 2)])
        replay = self.submit(case)
        self.assertEqual((replay['decision'], replay['entry_ids']), ('REPLAY', posted['entry_ids']))
        self.assertEqual(len(self.entries(op)), 2)

    def test_negative_verification_at_posting_holds_both_balances_unchanged(self):
        policy.enable(self.path, 'red', self.pin)
        case = self.stage()
        policy.install(self.path, self.sign(case, 'FEE'))
        # Model a foreign signature at the verification boundary while preserving the database.
        other_authority = Ed25519PrivateKey.generate()
        other = policy.sign(other_authority, 'red', case['id'], case['digest'], 'FEE')
        foreign_signature = base64.b64decode(other['signature'], validate=True)
        verify = policy.verify

        def verify_foreign_signature(pin, org, op, digest, account, stored_signature):
            return verify(pin, org, op, digest, account, foreign_signature)

        with patch.object(policy, 'verify', side_effect=verify_foreign_signature):
            decision = self.submit(case)
        self.assertEqual((decision['decision'], decision['reason']),
                         ('DENY', 'fee_authorization_invalid_signature'))
        self.assertEqual(self.entries(case['id']), [])
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as reader:
            balances = dict(reader.execute("SELECT name, amount FROM accounts WHERE name LIKE 'red/%'"))
        self.assertEqual(balances, {'red/A': 100000, 'red/B': 0, 'red/C': 0, 'red/FEE': 0})

        self.assertEqual(self.submit(case)['decision'], 'COMMITTED')
        self.assertEqual(len(self.entries(case['id'])), 2)

    def test_current_mandate_requires_matching_issuer_and_epoch(self):
        policy.enable(self.path, 'red', self.pin)
        case = self.stage()
        other_authority = Ed25519PrivateKey.generate()
        other_certificate = policy.sign(other_authority, 'red', case['id'], case['digest'], 'FEE')
        with self.assertRaises(ValueError):
            policy.install(self.path, other_certificate)
        missing = self.submit(case)
        self.assertEqual((missing['decision'], missing['reason']), ('HOLD', 'fee_authorization_missing'))
        self.assertEqual(self.entries(case['id']), [])

        policy.install(self.path, self.sign(case, 'FEE'))
        self.engine.advance_epoch('red', 'red.owner')
        stale = self.submit(case)
        self.assertEqual((stale['decision'], stale['reason']), ('DENY', 'stale_epoch'))
        self.assertEqual(self.entries(case['id']), [])

    def test_fee_verification_failure_rolls_back_first_posting(self):
        policy.enable(self.path, 'red', self.pin)
        case = self.stage()
        op = case['id']
        policy.install(self.path, self.sign(case, 'FEE'))
        connect = self.engine._connect
        first_posting_seen = []

        def observe_transaction():
            db = connect()

            def verify_until_first_posting(*args):
                verified = policy.verify(*args)
                payment = db.execute('SELECT id FROM transactions WHERE grant_id=?', (op,)).fetchone()
                if payment is not None:
                    first_posting_seen.append(payment[0])
                    return 0
                return verified

            db.create_function('m7_verify_fee', 6, verify_until_first_posting)
            return db

        with patch.object(self.engine, '_connect', side_effect=observe_transaction):
            result = self.submit(case)
        self.assertEqual(result['decision'], 'DENY')
        self.assertTrue(first_posting_seen)
        self.assertEqual(self.entries(op), [])
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True)) as reader:
            balances = dict(reader.execute("SELECT name, amount FROM accounts WHERE name LIKE 'red/%'"))
        self.assertEqual(balances, {'red/A': 100000, 'red/B': 0, 'red/C': 0, 'red/FEE': 0})
        self.assertEqual(self.submit(case)['decision'], 'COMMITTED')
        self.assertEqual(self.entries(op), [(op, 'red/B', 200), (op + ':fee', 'red/FEE', 2)])

    def test_scoped_writer_registers_the_same_signature_verifier(self):
        policy.enable(self.path, 'red', self.pin)
        case = self.stage()
        document = self.sign(case, 'FEE')
        op = case['id']
        signature = base64.b64decode(document['signature'], validate=True)
        args = (self.pin, 'red', op, case['digest'], 'FEE', signature)
        other_pin = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
        with closing(engine.m7.writer(self.path, op)) as reader:
            query = 'SELECT m7_verify_fee(?,?,?,?,?,?)'
            self.assertEqual(reader.execute(query, args).fetchone()[0], 1)
            self.assertEqual(reader.execute(query, (other_pin,) + args[1:]).fetchone()[0], 0)
        self.assertEqual(self.entries(op), [])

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
