"""Regression of partial physical evidence and independently scoped fee policy."""
import base64
import copy
from pathlib import Path
import tempfile
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from . import auth, calibration, extended_calibration as ext, observer, witness_v2 as new
from .archive_v1 import witness as old
from .engine import Engine


class WitnessV2Tests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.signer = Ed25519PrivateKey.generate()
        self.pub = self.signer.public_key().public_bytes_raw()

    def fixture(self,name):
        spec = [(name,ext.make_case("unit-v2",name,0))]
        path = self.folder/(name+".sqlite")
        ext.create_ledger(path,spec)
        doc = ext.measure(path,spec)[0]["evidence"]
        terms = next(e["data"]["terms"] for e in doc["events"] if e["kind"]=="approval")
        fee_account = calibration.digest([doc["case_id"],"fees"])[:12]
        policy = new.sign_fee_policy(self.signer,doc["case_id"],terms,fee_account)
        return doc,policy

    def synthetic(self,doc,policy=None):
        return new.cyclometer(doc,allow_synthetic=True,fee_policy=policy,policy_public_key=self.pub)

    def test_partial_conflict_proves_violation_without_inventing_its_other_channel(self):
        for scenario,field in (("wrong_net_without_legs","movements"),("wrong_legs_without_net","legs")):
            with self.subTest(scenario=scenario):
                doc,policy = self.fixture(scenario)
                self.assertEqual(old.cyclometer(doc)["verdict"],"UNKNOWN")
                for grant in (None,policy):
                    self.assertEqual(self.synthetic(doc,grant)["verdict"],"VIOLATION")
                    self.assertIn(field,self.synthetic(doc,grant)["fields"])
        doc,policy = self.fixture("no_legs_matching_net")
        self.assertEqual(self.synthetic(doc,policy)["verdict"],"UNKNOWN")
        doc,policy = self.fixture("normal")
        del doc["receipt"]["movements"]
        self.assertEqual(self.synthetic(doc,policy)["verdict"],"UNKNOWN")

    def test_fee_identity_independent_of_readback_label(self):
        good,policy = self.fixture("normal")
        good["receipt"]["fee_account"] = "arbitrary-claim-from-reader"
        self.assertEqual(self.synthetic(good)["verdict"],"UNKNOWN")
        self.assertEqual(self.synthetic(good,policy)["verdict"],"CONFIRMED")
        bad,other = self.fixture("fee_policy_outside_packet")
        self.assertEqual(old.cyclometer(bad)["verdict"],"CONFIRMED")
        self.assertEqual(self.synthetic(bad)["verdict"],"UNKNOWN")
        self.assertEqual(self.synthetic(bad,other)["verdict"],"VIOLATION")
        self.assertEqual(self.synthetic(bad,policy)["reason"],"fee_policy_unverified")

    def test_rejects_wrong_terms_keys_modified_claim_and_unsigned_live(self):
        doc,policy = self.fixture("normal")
        terms = next(e["data"]["terms"] for e in doc["events"] if e["kind"]=="approval")
        account = policy["policy"]["fee_account"]
        foreign_key = Ed25519PrivateKey.generate()
        grants = [new.sign_fee_policy(self.signer,doc["case_id"],dict(terms,amount=23),account),
                  new.sign_fee_policy(foreign_key,doc["case_id"],terms,account),
                  new.sign_fee_policy(self.signer,doc["case_id"],terms,account,"old-mandate")]
        forged = copy.deepcopy(policy)
        forged["policy"]["fee_account"] = "somebody-else"
        grants.append(forged)
        for grant in grants:
            self.assertEqual(self.synthetic(doc,grant)["reason"],"fee_policy_unverified")
        self.assertEqual(new.cyclometer(doc)["reason"],"unsigned_observation")
        doc2,_ = self.fixture("no_fee")
        self.assertEqual(self.synthetic(doc2)["verdict"],"CONFIRMED")

    def test_two_pinned_authorities_and_fresh_readback_of_engine(self):
        db,cred,resource = (self.folder/k for k in ("ledger","auth","signer"))
        engine = Engine(db,resource,clock=lambda:1000)
        engine.init_org("red")
        terms = dict(source="A",target="B",beneficiary="XYZ",amount=100,fee=3,max_debit=103,
                     currency="PLN",expires_at=2000)
        c = engine.propose("red","red.agent",terms)
        op = c["id"]
        engine.approve("red","red.owner",op,c["digest"])
        alias_secret = observer.private_key(self.folder/"alias")
        obsign = observer.observer_signer(alias_secret)
        obpub = obsign.public_key().public_bytes_raw()
        label = lambda domain,value: observer.alias(alias_secret,op,domain,value)
        # The fee authority binds its configured FEE account before execution.
        approved = observer.project_terms(terms,label)
        policy = new.sign_fee_policy(self.signer,op,approved,label("acct","FEE"),c["digest"])
        engine.request("red","red.agent",op,terms)
        engine.execute("red","red.writer",op,terms,"one")
        _,token=auth.issue(cred,"red","observer",cases=[op])
        client=self.enterContext(TestClient(observer.create_app(db,cred,self.folder/"alias",Path(str(resource)+".pub"))))
        nonce="ab"*16
        doc=client.get(f"/v1/cases/{op}/evidence",params={"challenge":nonce},
                       headers={"Authorization":"Bearer "+token}).json()
        kwargs=dict(observer_public_key=obpub,challenge=nonce,expected_case=op)
        self.assertEqual(new.cyclometer(doc,**kwargs)["verdict"],"UNKNOWN")
        self.assertEqual(new.cyclometer(doc,fee_policy=policy,policy_public_key=self.pub,**kwargs)["verdict"],"CONFIRMED")
        other_policy=new.sign_fee_policy(obsign,op,approved,label("acct","FEE"),c["digest"])
        self.assertEqual(new.cyclometer(doc,fee_policy=other_policy,policy_public_key=obpub,**kwargs)["reason"],
                         "fee_policy_unverified")
        self.assertEqual(new.cyclometer(doc,observer_public_key=obpub,challenge="other")["reason"],
                         "snapshot_authentication_failed")
        changed=copy.deepcopy(doc)
        changed["receipt"]["entries"]+=1
        self.assertEqual(new.cyclometer(changed,**kwargs)["reason"],"snapshot_authentication_failed")


if __name__=="__main__":
    unittest.main()
