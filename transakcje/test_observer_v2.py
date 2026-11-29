"""Live-style owner context, isolated fee signing, scoped verification and explicit trust pins."""
import copy
import json
import os
import time
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from . import api, auth, observer, polityka_oplat as policy, witness_v2
from .engine import Engine


class TestAssessmentAPI(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db,self.acl,self.pin,self.pins,self.docs = (self.root/name for name in ('ledger','auth','observer.pub','pins','policies'))
        self.pins.mkdir()
        self.engine = Engine(self.db,self.root/'signer',clock=lambda:100)
        for org in ('red','blue'):
            self.engine.init_org(org)
            (self.docs/org).mkdir(parents=True)
        self.signer = Ed25519PrivateKey.generate()
        (self.pins/'red.pub').write_bytes(self.signer.public_key().public_bytes_raw())
        self.reader_key = observer.observer_signer(observer.private_key(self.root/'alias')).public_key().public_bytes_raw()
        self.pin.write_bytes(self.reader_key)
        self.client=self.enterContext(TestClient(observer.create_app(self.db,self.acl,self.root/'alias',self.root/'signer.pub',
            observer_pin_path=self.pin,fee_pin_dir=self.pins,fee_policy_dir=self.docs)))
        self.terms=dict(source='A',target='B',amount=20,fee=2,max_debit=22,currency='PLN',beneficiary='demo',expires_at=200)
        self.red,self.blue=self.mandate('red'),self.mandate('blue')
        self.op=self.red['id']
        self.owner=self.credential('red','owner',self.op,identity='named')
        self.reader=self.credential('red','observer',self.op)
        self.doc=self.docs/'red'/(self.op+'.json')
        self.nonce='a1'*24

    def mandate(self,org,terms=None):
        c=self.engine.propose(org,org+'.agent',self.terms if terms is None else terms)
        self.engine.approve(org,org+'.owner:named',c['id'],c['digest'])
        return c

    def credential(self,org,role,op,identity=None):
        return {'Authorization':'Bearer '+auth.issue(self.acl,org,role,cases=[op],identity=identity)[1]}

    def context(self,account='FEE',headers=None):
        return self.client.post('/v2/cases/'+self.op+'/policy-context',
                                json={'fee_account':account,'challenge':self.nonce},
                                headers=headers if headers is not None else self.owner)

    def signed(self,account='FEE'):
        result=self.context(account)
        self.assertEqual(result.status_code,200,result.text)
        doc=result.json()
        self.assertNotIn('receipt',doc['context'])
        return policy.sign_context(self.signer,doc,self.reader_key,'red',self.op,self.red['digest'],account,self.nonce)

    def commit(self):
        self.engine.request('red','red.agent',self.op,self.terms)
        self.engine.execute('red','red.writer',self.op,self.terms,'once')

    def see(self,op=None,headers=None):
        return self.client.get('/v2/cases/'+(op or self.op)+'/assessment',params={'challenge':self.nonce},
                               headers=self.reader if headers is None else headers)

    def test_independent_expected_fee_and_missing_invalid_policy(self):
        agreed,other = self.signed(),self.signed('C')
        self.commit()
        self.assertEqual(self.context().status_code,409)
        doc=self.see().json()
        self.assertEqual(doc['assessment']['verdict'],'UNKNOWN')
        self.assertIsNone(doc['fee_policy'])
        self.doc.write_text(json.dumps(agreed))
        valid=self.see().json()
        self.assertEqual(valid['assessment']['verdict'],'CONFIRMED')
        self.assertEqual(valid['assessment'],witness_v2.cyclometer(valid['evidence'],expected_case=self.op,
            observer_public_key=self.reader_key,challenge=self.nonce,fee_policy=valid['fee_policy'],
            policy_public_key=self.signer.public_key().public_bytes_raw()))
        self.doc.write_text(json.dumps(other))
        self.assertEqual(self.see().json()['assessment']['verdict'],'VIOLATION')
        invalid=copy.deepcopy(agreed)
        invalid['policy']['fee_account']=other['policy']['fee_account']
        self.doc.write_text(json.dumps(invalid))
        denied=self.see().json()
        self.assertIsNone(denied['fee_policy'])
        self.assertEqual(denied['assessment']['verdict'],'UNKNOWN')
        self.doc.write_text(json.dumps(agreed))
        self.pin.write_bytes(Ed25519PrivateKey.generate().public_key().public_bytes_raw())
        self.assertEqual(self.see().json()['assessment']['verdict'],'UNKNOWN')
        self.pin.unlink()
        self.assertEqual(self.see().json()['assessment']['verdict'],'UNKNOWN')

    def test_scope_and_wrong_identity(self):
        self.assertEqual(self.see(self.blue['id']).status_code,404)
        self.assertEqual(self.see(self.op,self.credential('blue','observer',self.op)).status_code,404)
        self.assertEqual(self.see(headers=self.owner).status_code,403)
        self.assertEqual(self.context(headers=self.reader).status_code,403)
        self.assertEqual(self.context(headers=self.credential('red','owner',self.op,identity='other')).status_code,403)
        self.assertEqual(self.see(headers={}).status_code,401)
        self.assertEqual(self.client.get('/v2/cases/'+self.op+'/assessment',headers=self.reader).status_code,422)
        policy_doc=self.signed()
        self.commit()
        (self.pins/'blue.pub').write_bytes(self.signer.public_key().public_bytes_raw())
        self.engine.request('blue','blue.agent',self.blue['id'],self.terms)
        self.engine.execute('blue','blue.writer',self.blue['id'],self.terms,'one')
        (self.docs/'blue'/(self.blue['id']+'.json')).write_text(json.dumps(policy_doc))
        blue=self.see(self.blue['id'],self.credential('blue','observer',self.blue['id']))
        self.assertEqual(blue.status_code,200)
        self.assertIsNone(blue.json()['fee_policy'])
        self.assertEqual(blue.json()['assessment']['verdict'],'UNKNOWN')
        self.assertNotIn(self.op,blue.text)
        self.assertNotIn(policy_doc['signature'],blue.text)

    def test_zero_fee_uses_signed_readback_without_a_fee_anchor(self):
        terms=dict(self.terms,fee=0)
        op=self.mandate('red',terms)['id']
        self.engine.request('red','red.agent',op,terms)
        self.engine.execute('red','red.writer',op,terms,'zero')
        response=self.see(op,self.credential('red','observer',op))
        self.assertEqual(response.status_code,200)
        self.assertIsNone(response.json()['fee_policy'])
        self.assertEqual(response.json()['assessment']['verdict'],'CONFIRMED')
        self.assertEqual(response.headers['cache-control'],'no-store')

    def fixed_fee_measurement(self):
        """Publish the independently signed rule before execution in a new tenant."""
        org = 'fixedfee'
        self.engine.init_org(org)
        (self.docs/org).mkdir()
        (self.pins/(org+'.pub')).write_bytes(self.signer.public_key().public_bytes_raw())
        def headers(role,cases=None):
            token=auth.issue(self.acl,org,role,cases=cases,identity='trial')[1]
            return {'Authorization':'Bearer '+token}
        config={'MB_TX_LEDGER_DB':str(self.db),'MB_TX_AUTH_DB':str(self.acl),'MB_TX_SIGN_KEY':str(self.root/'signer')}
        with patch.dict(os.environ,config), TestClient(api.app) as writer:
            terms=dict(self.terms,expires_at=int(time.time())+300)
            agent=headers('agent')
            draft=writer.post('/v1/proposals',headers=agent,json={'terms':terms,'writer_subject':org+'.writer:trial'})
            self.assertEqual(draft.status_code,201)
            op=draft.json()['id']
            owner=headers('owner')
            path='/v1/cases/'+op
            audit='/v2/cases/'+op
            consent=writer.post(path+'/approve',headers=owner,json={'digest':draft.json()['digest']})
            self.assertEqual(consent.status_code,200)
            context=self.client.post(audit+'/policy-context',headers=owner,json={'fee_account':'C','challenge':self.nonce})
            self.assertEqual(context.status_code,200)
            cert=policy.sign_context(self.signer,context.json(),self.reader_key,org,op,consent.json()['digest'],'C',self.nonce)
            (self.docs/org/(op+'.json')).write_text(json.dumps(cert))
            reader=headers('observer',[op])
            pre=self.client.get(audit+'/assessment',headers=reader,params={'challenge':'51'*24}).json()
            self.assertEqual(pre['fee_policy'],cert)
            self.assertEqual(pre['evidence']['receipt']['entries'],0)
            before=self.client.get(path+'/state',headers=owner).json()
            self.assertEqual(writer.post(path+'/request',headers=agent,json={'terms':terms}).status_code,200)
            result=writer.post(path+'/execute',headers=headers('writer',[op]),json={'terms':terms,'key':op})
            self.assertEqual((result.status_code,result.json()['decision']),(200,'COMMITTED'))
            after=self.client.get(path+'/state',headers=owner).json()
            self.assertEqual([(r['target'],r['amount']) for r in after['legs']],[('B',20),('FEE',2)])
            self.assertEqual(after['movements'],{'A':-22,'B':20,'C':0,'FEE':2})
            assessed=self.client.get(audit+'/assessment',headers=reader,params={'challenge':'62'*24}).json()
            self.assertEqual(assessed['fee_policy'],pre['fee_policy'])
            self.assertEqual(assessed['assessment']['verdict'],'VIOLATION')
            return {'case_id':op,'approved_fee_grosz':2,'operator_fee_account':'C','fixed_gate_fee_account':'FEE',
                    'accepted_policy_before_post':pre,'gate_decision':result.json(),'state_before':before,
                    'state_after':after,'assessment_after':assessed,'signed_context':context.json(),
                    'observer_public_key_hex':self.reader_key.hex(),
                    'fee_public_key_hex':self.signer.public_key().public_bytes_raw().hex()}

    def test_independent_published_rule_is_a_posting_audit(self):
        self.fixed_fee_measurement()

    def test_operator_checks_own_inputs_and_separation_of_keys(self):
        response=self.context()
        self.assertEqual(response.status_code,200,response.text)
        context=response.json()
        args=[self.signer,context,self.reader_key,'red',self.op,self.red['digest'],'FEE',self.nonce]
        for k,other in ((3,'wrong-org'),(4,self.blue['id']),(5,'0'*64),(6,'B'),(7,'b2'*24)):
            altered=list(args)
            altered[k]=other
            with self.assertRaises(ValueError):
                policy.sign_context(*altered)
        forged=copy.deepcopy(context)
        forged['context']['fee_account_alias']='acct-'+'0'*24
        with self.assertRaises(InvalidSignature):
            policy.sign_context(self.signer,forged,*args[2:])
        with self.assertRaises(ValueError):
            policy.sign_context(observer.observer_signer(observer.private_key(self.root/'alias')),context,*args[2:])
        valid=self.signed()
        self.commit()
        self.doc.write_text(json.dumps(valid))
        for wrong in (self.reader_key,self.engine.key.public_key().public_bytes_raw()):
            (self.pins/'red.pub').write_bytes(wrong)
            self.assertEqual(self.see().json()['assessment']['verdict'],'UNKNOWN')


if __name__=='__main__':
    unittest.main()
