"""Recount frozen passive observations before and after adding independent fee policy."""
import argparse
import base64
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import calibration as c, large_model_eval as large, witness_v2 as current
from .archive_v1 import witness as historical


DATA = Path(__file__).resolve().parents[1]/"walidacja/duze-modele"
N = 1050
METHODS = ("v1","v2_old_packet","v2_with_policy")


def provision(key,case_id,events):
    # The fixture's provisioning rule assigns the fee account before any ledger observation.
    # This input deliberately contains neither an effect or receipt nor oracle/scenario labels.
    owner = next((e for e in events if e["kind"]=="approval"),None)
    if owner is None:
        return None
    data = owner["data"]
    fee_account = c.digest([case_id,"fees"])[:12]
    return current.sign_fee_policy(key,case_id,data["terms"],fee_account,data.get("digest"))


def compare(records,policies,pub):
    totals = {name:Counter() for name in METHODS}
    groups = {}
    rows = []
    for r,envelope in zip(records,policies,strict=True):
        doc,op = r["evidence"],r["case_id"]
        old = historical.cyclometer(doc)
        a = current.cyclometer(doc,allow_synthetic=True)
        b = current.cyclometer(doc,allow_synthetic=True,fee_policy=envelope,policy_public_key=pub)
        if old["verdict"] != r["methods"]["cyclometer"]["verdict"]:
            raise ValueError("historical score differs from frozen evaluation")
        # The oracle changes only for the previously unobservable external policy when supplied.
        expected = r["oracle_observable"]
        expected_plus = r["oracle_world"] if r["group"]=="external_policy" else expected
        results = dict(zip(METHODS,(old,a,b),strict=True))
        group = groups.setdefault(r["scenario"],{k:Counter() for k in METHODS})
        for k,v in results.items():
            truth = expected_plus if k=="v2_with_policy" else expected
            for bucket in (totals[k],group[k]):
                bucket["cases"]+=1
                bucket["correct"]+=int(v["verdict"]==truth)
                bucket[v["verdict"]]+=1
                bucket["false_confirmations"]+=int(v["verdict"]=="CONFIRMED" and truth!="CONFIRMED")
        rows.append({"case_id":op,"scenario":r["scenario"],"old_reference":expected,"new_reference":expected_plus,
                     "policy":envelope,"results":{k:{"verdict":v["verdict"],"reason":v["reason"],"fields":v["fields"]}
                                                  for k,v in results.items()}})
    return {"counts":totals,"profiles":groups},rows


def evaluate(out,recount=False):
    manifest,records = large.load_dataset(DATA)
    if len(records)!=N:
        raise ValueError("expected frozen 1,050 observations")
    if recount:
        pub = (out/"polityka.pub").read_bytes()
        with gzip.open(out/"sprawy.jsonl.gz","rt",encoding="utf8") as f:
            published = [json.loads(line) for line in f]
        if [r["case_id"] for r in published] != [r["case_id"] for r in records]:
            raise ValueError("case list differs")
        policies = [s["policy"] for s in published]
    else:
        out.mkdir(parents=True,exist_ok=False)
        signer = Ed25519PrivateKey.generate()
        pub = signer.public_key().public_bytes_raw()
        policies = [provision(signer,r["case_id"],r["evidence"]["events"]) for r in records]
    summary,rows = compare(records,policies,pub)
    summary.update(format="meta-bom/witness-comparison/2",cases=N,
                   frozen_fixture_sha256=manifest["fixture_sha256"],fee_authority_pub=base64.b64encode(pub).decode(),
                   v1_sha256=large.version_hash(historical),v2_sha256=large.version_hash(current),
                   observations="frozen synthetic packets",
                   policy_source="separately signed synthetic account assignment derived from case ID before scoring",
                   individually_signed_policies=sum(x is not None for x in policies))
    data = "".join(c.canon(r)+"\n" for r in rows).encode()
    summary["rows_sha256"] = hashlib.sha256(data).hexdigest()
    if recount:
        if rows != published or summary != json.loads((out/"wyniki.json").read_text(encoding="utf8")):
            raise ValueError("published scores or evidence differ")
    else:
        (out/"polityka.pub").write_bytes(pub)
        with (out/"sprawy.jsonl.gz").open("xb") as raw, gzip.GzipFile(fileobj=raw,mode="wb",filename="",mtime=0) as f:
            f.write(data)
        large.local.write_summary(out/"wyniki.json",summary)
    return summary


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--recount",action="store_true")
    args=parser.parse_args()
    print(json.dumps(evaluate(args.out,args.recount)["counts"]))
