"""Recheck the two signed HTTPS observations and the separately signed fee authorization."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from transakcje import witness, witness_v2

OBSERVER = "144f50e56c83ed668c0f266f57b280d5340fdfe360e0d3377ed4d290d5e7621f"
AUTHORITY = "4ab3faf8e7ec30a8c89a00ea9b819b121aa99224e1dfab83067601a24f5d93d4"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def audit(directory):
    def read(name):
        return json.loads((directory/name).read_bytes())
    observer = (directory/"observer.pub").read_bytes()
    authority = (directory/"fee-authority.pub").read_bytes()
    require(hashlib.sha256(observer).hexdigest()==OBSERVER and
            hashlib.sha256(authority).hexdigest()==AUTHORITY, "unexpected trust anchors")
    owner = read("owner-plan.json")
    context = read("context.json")
    data = context["context"]
    Ed25519PublicKey.from_public_bytes(observer).verify(base64.b64decode(context["signature"],validate=True),
                                                        witness.canonical(data))
    require(all(data[a]==owner[b] for a,b in (("org","org"),("case_id","case"),("mandate_digest","mandate_digest"),
                                              ("fee_account","fee_account"),("challenge","challenge"))),
            "signed context differs from operator-reviewed choice")
    require(owner["reviewed_terms"]["fee"]==2 and owner["fee_account"]=="FEE","unexpected fee authorization")
    policy = read("signed-policy.json")
    require(witness_v2.fee_anchor(policy,authority,owner["case"],data["approved_terms"],owner["mandate_digest"])
            ==data["fee_account_alias"], "operator signature failed to bind the chosen fee account")
    legs = None
    nonces = set()
    checked = {}
    for name, expected in (("without-policy","UNKNOWN"),("with-policy","CONFIRMED")):
        packet = read(name+".json")
        nonce = packet["challenge"]
        row = packet["evidence"]
        require(nonce not in nonces and packet["expected_case"]==owner["case"],"unexpected case or repeated challenge")
        nonces.add(nonce)
        witness.verify_snapshot(row,expected_case=owner["case"],challenge=nonce,public_key=observer)
        claim = policy if name=="with-policy" else None
        require(packet["fee_policy"]==claim,"wrong policy envelope")
        score = witness_v2.cyclometer(row,expected_case=owner["case"],challenge=nonce,observer_public_key=observer,
                                      fee_policy=claim,policy_public_key=authority)
        require(score==packet["assessment"] and score["verdict"]==expected,"server and replay disagree")
        require(row["receipt"]["entries"]==2,"unexpected ledger entry count")
        current = row["receipt"]["legs"]
        require(legs is None or current==legs,"business entries changed between reads")
        legs = current
        checked[name]={"verdict":score["verdict"], "reason":score["reason"]}
    return {"case":owner["case"],"signed_observations":2,"signed_projection":True,"fee_authority_signed":True,
            "distinct_challenges":len(nonces),"unchanged_ledger_entries":len(legs),"observations":checked}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory",type=Path,nargs="?",default=Path(__file__).with_name("moon-https"))
    print(json.dumps(audit(parser.parse_args().directory),indent=2))
