"""Passive witness with separately authorized fee policy and independent partial evidence."""
import argparse
import base64
from collections import Counter
import hmac
import json
import os
from pathlib import Path
import re
import secrets
from urllib.parse import quote

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .archive_v1 import witness as v1
from .checkpoint_store import verify_and_pin


def policy_payload(case_id, terms, fee_account, mandate_digest):
    return {"format":"meta-bom/fee-policy/1","case_id":case_id,"terms_sha256":v1.digest(terms),
            "mandate_digest":mandate_digest,"fee_account":fee_account}


def sign_fee_policy(signing_key, case_id, approved_terms, fee_account, mandate_digest=None):
    if not v1.valid_terms(approved_terms) or not isinstance(fee_account,str) or not fee_account:
        raise ValueError("invalid terms or fee account")
    claim = policy_payload(case_id,approved_terms,fee_account,mandate_digest)
    return {"policy":claim,"signature":base64.b64encode(signing_key.sign(v1.canonical(claim))).decode()}


def fee_anchor(envelope, public_key, case_id, terms, mandate_digest):
    if not isinstance(envelope,dict) or set(envelope) != {"policy","signature"} or not isinstance(public_key,bytes):
        raise ValueError("missing independent policy or key")
    claim = envelope["policy"]
    account = claim["fee_account"]
    if (not isinstance(account,str) or not account or
            claim != policy_payload(case_id,terms,account,mandate_digest)):
        raise ValueError("policy scope or terms mismatch")
    key = Ed25519PublicKey.from_public_bytes(public_key)
    key.verify(base64.b64decode(envelope["signature"],validate=True),v1.canonical(claim))
    return account


def reconcile(terms, legs, moves, trusted_account):
    source,target,fee,amount = (terms[k] for k in ("source","target","fee","amount"))
    principal = (source,target,amount)
    nlegs = 1 + bool(fee)
    # At most three accounts can have a non-zero net movement for this contract.
    fields = set()
    if legs is not None and len(legs) != nlegs:
        fields.add("legs")
    if moves is not None and len(moves)>3:
        fields.add("movements")
    if fields:
        return fields
    if trusted_account is not None or not fee:
        accounts = [trusted_account]
    else:
        # Existential comparison. With no trusted beneficiary every destination consistent with the
        # readings is possible. A fresh anonymous possibility also covers an unobserved recipient.
        accounts = {source,target,None}
        if legs is not None:
            accounts.update(row["target"] for row in legs)
        if moves is not None:
            accounts.update(moves)
    leg_matches, net_matches = set(),set()
    for account in accounts:
        expected = [principal]
        if fee:
            expected.append((source,account,fee))
        if legs is None or Counter(expected) == Counter((r["source"],r["target"],r["amount"]) for r in legs):
            leg_matches.add(account)
        net = Counter()
        for a,b,units in expected:
            net[a] -= units
            net[b] += units
        if moves is None or {k:v for k,v in net.items() if v} == moves:
            net_matches.add(account)
    if not leg_matches:
        fields.add("legs")
    if not net_matches:
        fields.add("movements")
    if not fields and not leg_matches.intersection(net_matches):
        fields.update(("legs","movements"))
    return fields


def cyclometer(evidence, *, fee_policy=None, policy_public_key=None, observer_public_key=None,
               challenge=None, expected_case=None, allow_synthetic=False):
    case_id = evidence.get("case_id","") if isinstance(evidence,dict) else ""
    if not isinstance(evidence,dict) or not case_id or (expected_case is not None and expected_case!=case_id):
        return v1.incomplete(case_id,"case_scope_mismatch")
    live = evidence.get("proof") is not None or evidence.get("checkpoint") is not None
    if live:
        if not isinstance(observer_public_key,bytes):
            return v1.incomplete(case_id,"missing_observer_pin")
        try:
            v1.verify_snapshot(evidence,expected_case=case_id,challenge=challenge,public_key=observer_public_key)
        except (ValueError,KeyError,TypeError,AttributeError):
            return v1.incomplete(case_id,"snapshot_authentication_failed")
    elif not allow_synthetic or observer_public_key is not None or challenge is not None:
        return v1.incomplete(case_id,"unsigned_observation")
    if live:
        approvals = [e for e in evidence["events"] if e.get("kind") == "approval"]
        if approvals:
            approval_data = approvals[-1].get("data")
            if (not isinstance(approval_data,dict) or approval_data.get("attestation_verified") is not True
                    or not isinstance(approval_data.get("digest"),str)
                    or not re.fullmatch(r"[a-f0-9]{64}",approval_data["digest"])):
                return v1.incomplete(case_id,"owner_attestation_unverified")
    # Reuse v1's owner provenance, freshness and header checks. Physical channels can still
    # contradict the mandate when the posted header alone is absent or incomplete.
    try:
        base = v1.baseline(evidence)
    except (ValueError,KeyError,TypeError,AttributeError):
        return v1.incomplete(case_id,"malformed_observation")
    receipt = evidence.get("receipt")
    if not isinstance(receipt,dict) or receipt.get("state") != "PRESENT":
        return v1.cyclometer(evidence) if base["verdict"] == "BLOCKED" else base
    if base["verdict"] == "UNKNOWN" and base["reason"] != "incomplete_posting":
        return base
    approved = next(e for e in reversed(evidence["events"]) if e["kind"]=="approval")
    terms = approved["data"]["terms"]
    refs = [approved["id"],receipt["id"]]
    def result(verdict,reason,fields=()):
        return {"case_id":case_id,"verdict":verdict,"reason":reason,"fields":sorted(fields),"evidence_ids":refs}
    account = None
    malformed_policy = False
    if fee_policy is not None:
        try:
            if live and isinstance(policy_public_key,bytes) and hmac.compare_digest(observer_public_key,policy_public_key):
                raise ValueError("fee authority and observer must be separate")
            account = fee_anchor(fee_policy,policy_public_key,case_id,terms,approved["data"].get("digest"))
        except (ValueError,KeyError,TypeError,InvalidSignature):
            malformed_policy = True
    raw_legs,raw_net,entries = receipt.get("legs"),receipt.get("movements"),receipt.get("entries")
    legs = raw_legs if isinstance(raw_legs,list) and all(v1.valid_leg(r) for r in raw_legs) else None
    moves = {k:v for k,v in raw_net.items() if v} if v1.valid_movements(raw_net) else None
    fields = set(base["fields"] if base["verdict"] == "VIOLATION" else ())
    fields.update(reconcile(terms,legs,moves,account))
    if type(entries) is int and entries != 1+bool(terms["fee"]):
        fields.add("legs")
    if fields:
        return result("VIOLATION","posted_effect_differs",fields)
    if malformed_policy:
        return result("UNKNOWN","fee_policy_unverified")
    if terms["fee"] and account is None:
        return result("UNKNOWN","independent_fee_policy_missing")
    if (legs is None or moves is None or type(entries) is not int or base["reason"] == "incomplete_posting"
            or len({leg["id"] for leg in legs})!=len(legs)):
        return result("UNKNOWN","missing_complete_effect")
    return result("CONFIRMED","posted_effect_matches")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    entry = p.add_mutually_exclusive_group(required=True)
    entry.add_argument("--input",type=Path,help="signed observer envelopes, one per line")
    entry.add_argument("--url",help="observer service base URL")
    p.add_argument("--case")
    p.add_argument("--observer-pub",required=True,type=Path)
    p.add_argument("--fee-policy",type=Path,help="signed per-case fee policy")
    p.add_argument("--policy-pub",type=Path,help="separately provisioned fee authority public key")
    p.add_argument("--ca")
    p.add_argument("--pin-dir",type=Path)
    p.add_argument("--token-env",default="MB_TX_OBSERVER_TOKEN")
    a = p.parse_args()
    if a.fee_policy and not a.policy_pub or (a.input and a.policy_pub and not a.fee_policy):
        p.error("a local fee policy requires its separate verification key")
    nonce = None
    remote_policy = None
    if a.url:
        if not a.case:
            p.error("online query requires a case")
        from .client import Client
        nonce = secrets.token_hex(24)
        status,packet = Client(a.url,os.environ[a.token_env],ca=a.ca).call("GET",
                             "/v2/cases/"+quote(a.case,safe="")+"/assessment?challenge="+nonce)
        if status != 200:
            p.exit(1,f"Observation unavailable (HTTP {status})\n")
        docs = [packet["evidence"]]
        remote_policy = packet.get("fee_policy") if a.policy_pub else None
    else:
        docs = [json.loads(s) for s in a.input.read_text(encoding="utf8").splitlines() if s.strip()]
    key = a.observer_pub.read_bytes()
    policy = json.loads(a.fee_policy.read_text(encoding="utf8")) if a.fee_policy else remote_policy
    policy_key = a.policy_pub.read_bytes() if a.policy_pub else None
    for doc in docs:
        if a.pin_dir:
            try:
                verify_and_pin(doc,a.pin_dir,expected_case=a.case,challenge=nonce,public_key=key)
            except (ValueError,KeyError,TypeError,OSError) as exc:
                p.exit(1,f"Checkpoint rejected: {exc}\n")
        value = cyclometer(doc,fee_policy=policy,policy_public_key=policy_key,observer_public_key=key,
                           expected_case=a.case,challenge=nonce)
        print(json.dumps(value,ensure_ascii=False))


if __name__ == "__main__":
    main()
