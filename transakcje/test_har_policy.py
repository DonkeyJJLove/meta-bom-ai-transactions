"""Offline signed fee-policy HAR checks using an independent, explicitly synthetic ledger."""
import base64
from copy import deepcopy
import json
from pathlib import Path
import random
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import har_read, witness
from .witness_v2 import reconcile, sign_fee_policy

ORIGIN = "https://synthetic-evidence.invalid"
AMOUNT, FEE = 401, 17


def signed_pair():
    observer, authority, owner = [Ed25519PrivateKey.generate() for _ in range(3)]
    op_key, policy_key = [k.public_key().public_bytes_raw() for k in (observer, authority)]
    terms = dict(source="S", target="B", beneficiary="Client", currency="PLN", amount=AMOUNT,
                 fee=FEE, max_debit=AMOUNT + FEE, expires_at=2_000_000_000)
    ids = ["1" * 32, "2" * 32]
    # The independent tariff authorizes F in both cases, before the receipts exist.
    mandates = {op: witness.canonical({"case_id": op, "version": 1, "terms": terms}) for op in ids}
    digests = {op: witness.digest(json.loads(value)) for op, value in mandates.items()}
    policies = [sign_fee_policy(authority, op, terms, "F", digests[op]) for op in ids]
    alternate = sign_fee_policy(authority, ids[1], terms, "X", digests[ids[1]])
    entries = []
    for op, observed_account in zip(ids, ("F", "X"), strict=True):
        owner.public_key().verify(owner.sign(mandates[op]), mandates[op])
        ev = {"kind":"approval","source":"owner","data":{"terms":terms, "digest":digests[op], "attestation_verified":True},"id":"approval",
              "at_ns":1,"seq":1,"previous":witness.ZERO}
        ev["hash"] = witness.digest(ev)
        tip = {"case_id":op,"seq":1,"head":ev["hash"]}
        rec = {"id":"receipt","source":"ledger-reader","terms":terms,"read_at_head":tip["head"],
               "at_ns":2,"state":"PRESENT","entries":2,"fee_account":observed_account,
               "legs":[{"id":"principal","source":"S","target":"B","amount":AMOUNT},
                       {"id":"fee","source":"S","target":observed_account,"amount":FEE}],
               "movements":{"S":-(AMOUNT+FEE),"B":AMOUNT,observed_account:FEE}}
        signed = observer.sign(witness.canonical(witness.snapshot_message(op,tip,rec,None)))
        doc = {"case_id":op,"events":[ev],"receipt":rec,"checkpoint":tip,"proof":{
            "public_key":base64.b64encode(op_key).decode(),"challenge":None,"signature":base64.b64encode(signed).decode()}}
        body = json.dumps(doc, separators=(",",":"))
        entries.append({"startedDateTime":"2026-01-01T00:00:00Z","time":0,
                        "timings":{"send":0,"wait":0,"receive":0},"cache":{},
                        "request":{"url":ORIGIN+f"/v1/cases/{op}/evidence","method":"GET","httpVersion":"HTTP/1.1",
                                   "cookies":[],"headers":[],"headersSize":-1,"bodySize":0,"queryString":[]},
                        "response":{"status":200,"statusText":"OK","httpVersion":"HTTP/1.1","cookies":[],
                                    "headers":[],"headersSize":-1,"bodySize":len(body),"redirectURL":"",
                                    "content":{"mimeType":"application/json","size":len(body),"text":body}}})
    har = {"log":{"version":"1.2","creator":{"name":"Synthetic Meta-BOM unit fixture","version":"2"},"entries":entries}}
    return har, op_key, policy_key, policies, alternate


class TestHarFeePolicy(unittest.TestCase):
    def test_relations_against_independent_finite_ledger(self):
        # Test truth is obtained by enumerating legal postings into a separate
        # finite ledger. No scenario label, receipt payee or scorer sets truth.
        rnd = random.Random(8421093)
        names = ["S", "B", "F", "X"]
        n = 0
        for fee in (0, 2, 3):
            for amount in (2, 5):
                for target in ("S", "B"):
                    terms = dict(source="S", target=target, amount=amount, fee=fee)
                    def expected(payee):
                        postings = [("S", target, amount)]
                        if fee:
                            postings.append(("S", payee, fee))
                        balances = {}
                        for source, account, units in postings:
                            balances[source] = balances.get(source, 0) - units
                            balances[account] = balances.get(account, 0) + units
                        return sorted(postings), {k:v for k,v in balances.items() if v}
                    for pinned in (None, "F"):
                        legal = [expected(a) for a in (names + ["OTHER"] if pinned is None else [pinned])]
                        for i in range(1500):
                            legs, net = expected(rnd.choice(names))
                            if i % 4 == 0:
                                legs.append(("S", "X", 1))
                            if i % 4 == 1:
                                legs = [(s,a,v+int(j == 0)) for j,(s,a,v) in enumerate(legs)]
                            if i % 4 == 3:
                                net = expected(rnd.choice(names))[1]
                            if i % 13 == 0:
                                net["bogus"] = 2
                            if i % 9 == 0:
                                legs = None
                            if i % 5 == 0:
                                net = None
                            feasible = any((legs is None or sorted(legs) == postings)
                                           and (net is None or net == balances) for postings,balances in legal)
                            visible = None if legs is None else [{"source":s,"target":a,"amount":v} for s,a,v in legs]
                            self.assertEqual(bool(reconcile(terms, visible, net, pinned)), not feasible)
                            n += 1
        self.assertEqual(n, 36_000)

    def test_separate_trust_changes_only_justified_verdicts(self):
        har, observer, authority, policies, alternate = signed_pair()
        def outcomes(**kw):
            result = har_read.verify_har(har, ORIGIN, observer, **kw)
            self.assertEqual(result["verified_snapshots"], 2)
            self.assertFalse(result["live_freshness_verified"])
            return [s["verdict"] for s in result["observations"]]
        self.assertEqual(outcomes(), ["UNKNOWN", "UNKNOWN"])
        self.assertEqual(outcomes(historical_v1=True), ["CONFIRMED", "CONFIRMED"])
        self.assertEqual(outcomes(fee_policies=policies, policy_public_key=authority), ["CONFIRMED", "VIOLATION"])
        self.assertEqual(outcomes(fee_policies=[policies[0],alternate], policy_public_key=authority),
                         ["CONFIRMED","CONFIRMED"])
        self.assertEqual(outcomes(fee_policies=policies[:1], policy_public_key=authority), ["CONFIRMED","UNKNOWN"])
        damaged=deepcopy(policies)
        damaged[1]["policy"]["fee_account"]="X"
        self.assertEqual(outcomes(fee_policies=damaged, policy_public_key=authority), ["CONFIRMED","UNKNOWN"])
        self.assertEqual(outcomes(fee_policies=policies, policy_public_key=bytes(32)), ["UNKNOWN","UNKNOWN"])
        with self.assertRaises(ValueError):
            outcomes(fee_policies=policies, policy_public_key=observer)
        with self.assertRaises(ValueError):
            outcomes(fee_policies=[policies[0],policies[0]], policy_public_key=authority)
        with self.assertRaises(ValueError):
            outcomes(historical_v1=True, fee_policies=policies, policy_public_key=authority)


def export_fixture(folder):
    har, observer, authority, policies, alternate = signed_pair()
    folder.mkdir(parents=True, exist_ok=False)
    (folder/"obserwator.pub").write_bytes(observer)
    (folder/"polityka.pub").write_bytes(authority)
    outputs={"obserwacje.har":har,"zgodna.json":policies[0],"podmiana.json":policies[1],"alternatywna.json":alternate}
    outputs["wyniki.json"] = {
        "v2_no_policy":har_read.verify_har(har,ORIGIN,observer),
        "v2_independent_policy":har_read.verify_har(har,ORIGIN,observer,fee_policies=policies,policy_public_key=authority),
        "same_observations_alternate_policy":har_read.verify_har(har,ORIGIN,observer,fee_policies=[policies[0],alternate],policy_public_key=authority)}
    for name,data in outputs.items():
        (folder/name).write_bytes((json.dumps(data,indent=2)+"\n").encode())


if __name__ == "__main__":
    import argparse
    p=argparse.ArgumentParser(description="Generate public synthetic fee-policy fixtures with fresh keys.")
    p.add_argument("output",type=Path)
    export_fixture(p.parse_args().output)
