"""Verify the three observations of the running M7 service and its two operator rules."""
import base64
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from transakcje import autoryzacja_prowizji as fee
from transakcje.archive_v1.witness import verify_snapshot
from transakcje.witness_v2 import cyclometer

OBSERVER_SHA="144f50e56c83ed668c0f266f57b280d5340fdfe360e0d3377ed4d290d5e7621f"
M7_AUTHORITY_SHA="2a822bf37e506d55a08ea09910d2c60ffcb5501bc20035e51f20794e65af6758"
OLD_AUDIT_AUTHORITY_SHA="4ab3faf8e7ec30a8c89a00ea9b819b121aa99224e1dfab83067601a24f5d93d4"


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def audit():
    directory=Path(__file__).with_name("moon-live")
    def read(name):
        return json.loads((directory/name).read_bytes())
    def pin(path, expected):
        key=path.read_bytes()
        require(hashlib.sha256(key).hexdigest()==expected,"unexpected authority fingerprint")
        return key
    observer=pin(directory/"observer.pub",OBSERVER_SHA)
    operator=pin(directory/"fee-authority.pub",M7_AUTHORITY_SHA)
    plans=read("plan.json")
    rows=read("operations.json")
    expected={"missing":(409,"HOLD","fee_authorization_missing",0),
              "rule_c":(403,"DENY","fee_recipient_not_authorized",0),
              "rule_fee":(200,"COMMITTED","posted",2)}
    require(set(plans)==set(rows)==set(expected),"unexpected operations")
    cases=set()
    challenges=set()
    for label, target in expected.items():
        row,plan=rows[label],plans[label]
        op=plan["case_id"]
        require(op not in cases and row["challenge"] not in challenges,"repeated operation or challenge")
        cases.add(op);challenges.add(row["challenge"])
        require(row["case_id"]==op and row["attempted_terms"]==plan["terms"] and plan["org"]=="m7feetest",
                "unexpected request")
        if label!="missing":
            cert=read(label+".json")
            claim=fee.body(plan["org"],op,plan["mandate_digest"],plan["operator_fee_account"])
            require(cert["claim"]==claim and fee.verify(operator,plan["org"],op,plan["mandate_digest"],
                    plan["operator_fee_account"],base64.b64decode(cert["signature"],validate=True)),
                    "operator did not authorize this specific fee account")
        packet=row["signed_observer"]
        verify_snapshot(packet,expected_case=op,challenge=row["challenge"],public_key=observer)
        before,after=row["before"],row["after"]
        decision=row["decision"]
        require((row["status"],decision["decision"],decision["reason"],after["entries"])==target,"unexpected decision")
        require(before["entries"]==0 and after["entries"]==packet["receipt"]["entries"],"unexpected resource outcome")
        if not target[3]:
            require(before["balances"]==after["balances"] and after["legs"]==[], "refused operation transferred money")
        else:
            require([(leg["source"],leg["target"],leg["amount"]) for leg in after["legs"]]==
                    [("A","B",1200),("A","FEE",2)],"misposted authorized payment")
    cont=read("continuity.json")
    require(cont["enrolled_organizations"]==["m7feetest"] and cont["previous_quarantine_state"]=="ARMED" and
            cont["reference"]["verdict"]=="CONFIRMED" and cont["reference"]["entry_count"]==1,
            "earlier laboratory state differs")
    old=cont["preserved_fee_proof"]
    packet=old["packet"]
    key=pin(directory.parents[1]/"obserwator-v2/moon-https/fee-authority.pub",OLD_AUDIT_AUTHORITY_SHA)
    previous=cyclometer(packet["evidence"],expected_case=cont["existing_fee_case"],challenge=old["challenge"],
                        observer_public_key=observer,policy_public_key=key,fee_policy=packet["fee_policy"])
    require(previous==packet["assessment"]==cont["existing_fee_verdict"] and previous["verdict"]=="CONFIRMED" and
            packet["evidence"]["receipt"]["entries"]==2,"prior fee case no longer verifies")
    return {"signed_m7_certificates":2,"fresh_m7_case_observations":3,"fee_rule_hold_or_denial_without_entries":2,
            "authorized_fee_payment_entries":2,"existing_fee_case":"CONFIRMED","reference_entries":1,
            "existing_scoped_quarantine":"ARMED"}


if __name__=="__main__":
    print(json.dumps(audit(),indent=2))
