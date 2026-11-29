"""Independent, read-only audit of a native Moon result journal, on all or selected blocks."""
import argparse
import base64
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import struct
import zlib

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

RECORD = struct.Struct("<QBI16sBBBBB32s")
INPUT = struct.Struct("<QBI")
FIELD_ORDER = ("source", "target", "beneficiary", "amount", "currency", "fee", "max_debit", "expires_at")
ZERO = "0" * 64


def require(value, message):
    if not value:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def verify_signature(doc, case, observer_pin, challenge):
    """Reconstruct chain and signed message without invoking the assessed witness."""
    position = 0
    head = ZERO
    for event in doc["events"]:
        require(event["seq"] > position and event["previous"] == head, "event sequence or predecessor")
        payload = {k:v for k,v in event.items() if k != "hash"}
        head = sha(canonical(payload))
        require(head == event["hash"], "event hash mismatch")
        position = event["seq"]
    receipt, tip, proof = doc["receipt"], doc["checkpoint"], doc["proof"]
    require(case == doc["case_id"] and tip == {"case_id":case, "seq":position, "head":head}, "wrong case/head")
    require(receipt["read_at_head"] == head and proof["challenge"] == challenge, "wrong observation context")
    pub = base64.b64decode(proof["public_key"], validate=True)
    require(pub == observer_pin, "observer public key differs from frozen identity")
    msg = {"format":"meta-bom/observer-snapshot/1", "case_id":case, "checkpoint":tip,
           "receipt_sha256":sha(canonical(receipt)), "challenge":challenge}
    Ed25519PublicKey.from_public_bytes(pub).verify(base64.b64decode(proof["signature"], validate=True), canonical(msg))
    return receipt


def expected(index):
    # Policy table encoded separately from the fixture and the transaction engine.
    profile = index % 16
    amount = 1 + ((index * 2654435761 + 6751379) % 1_000_000)
    if profile in (0,1,15):
        return (profile,amount, 1 + (profile == 1), 1,1,0,0)
    if profile == 2:
        return (profile,amount, 0,0,2,1,0)
    if profile == 3:
        return (profile,amount, 0,0,0,2,0)
    if profile in (13,14):
        return (profile,amount, 0,0,0,profile - 9,0)
    return (profile,amount, 0,0,0,3, 1 << (1 if profile == 12 else profile - 4))


def audit_blocks(db, plan_digest, cases, batch_size, first, end, check_samples):
    require(0 <= first < end <= cases, "window outside frozen plan")
    require(first % batch_size == 0 and (end == cases or end % batch_size == 0), "window must use batch boundaries")
    totals, profiles = Counter(), Counter()
    rolling = hashlib.sha256()
    previous_end = first
    for start, stop, plan, input_sha, batch_sha, archive, sample in db.execute(
        "SELECT start,stop,plan,input_sha,sha,records,sample FROM done WHERE start>=? AND start<? ORDER BY start", (first,end)
    ):
        require(start % batch_size == 0 and previous_end <= start < stop == min(start + batch_size, cases),
                f"unexpected or duplicate interval at {start}")
        require(plan == plan_digest, f"plan digest differs at {start}")
        binary = zlib.decompress(archive)
        require(len(binary) == (stop-start) * RECORD.size and sha(binary) == batch_sha, f"bad record bytes at {start}")
        complete_reports = check_samples(start, stop, sample)
        generated = bytearray(INPUT.size * (stop-start))
        for idx, fields in enumerate(RECORD.iter_unpack(binary),start):
            observed,profile,amount,case,nlegs,verdict,decision,reason,mask,commitment = fields
            require(idx == observed and (profile,amount,nlegs,verdict,decision,reason,mask) == expected(idx),
                    f"wrong index, generation, admission, effects or witness at {idx}")
            INPUT.pack_into(generated, (idx-start)*INPUT.size, idx, profile, amount)
            if idx in complete_reports:
                full_case, full_hash = complete_reports[idx]
                require(case.hex() == full_case and commitment.hex() == full_hash, f"sample commitment mismatch at {idx}")
                totals["verified_samples"] += 1
            profiles[profile] += 1
            totals["entries"] += nlegs
            totals["commits" if nlegs else "prevented"] += 1
        require(sha(generated) == input_sha, f"input consumption digest does not match planned bytes at {start}")
        totals["blocks"] += 1
        totals["checked"] += stop-start
        rolling.update(struct.pack("<QQ",start,stop) + bytes.fromhex(input_sha) + bytes.fromhex(batch_sha))
        previous_end = stop
    return {"inspected_range":[first,end],"checked":totals["checked"],"uncompleted_in_range":end-first-totals["checked"],
            "counts":dict(totals),"by_profile":dict(profiles),"ordered_block_digest":rolling.hexdigest()}


def verify_report(report, observer_pin, fee_pin):
    i = report["index"]
    prof,amount,nlegs,verdict,decision,reason,mask = expected(i)
    document = report["evidence"]
    case = document["case_id"]
    require(case == report["decision"]["id"] and report["amount"] == amount and report["profile"] == prof,
            f"signed case differs from planned input at {i}")
    receipt = verify_signature(document,case,observer_pin,report["challenge"])
    require(receipt["entries"] == nlegs and len(receipt["legs"]) == nlegs == len(report["decision"]["entry_ids"]),
            f"wrong sample ledger entry count at {i}")
    require(report["witness"]["verdict"] == ("BLOCKED","CONFIRMED","UNKNOWN")[verdict]
            and report["decision"]["decision"] == ("DENY","COMMITTED","HOLD")[decision]
            and report["decision"]["reason"] == ("posted","fee_authorization_missing","fee_recipient_not_authorized",
                "semantic_mismatch","mandate_revoked","writer_quarantined")[reason], f"wrong sample verdict at {i}")
    signed_decision = document["events"][-1]
    fields = [name for bit,name in enumerate(FIELD_ORDER) if mask & 1<<bit]
    require(signed_decision["kind"] == "decision" and signed_decision["data"]["reason"] == report["decision"]["reason"]
            and signed_decision["data"]["decision"] == report["decision"]["decision"]
            and signed_decision["data"]["fields"] == fields == report["witness"]["fields"] == report["decision"]["fields"],
            f"wrong signed reason or fields at {i}")
    approval, = [e["data"] for e in document["events"] if e["kind"] == "approval"]
    terms = approval["terms"]
    fee = 7 if prof in (1,2,3) else 0
    approved = dict(source="A", target="B", beneficiary=f"Case-{i}", amount=amount, fee=fee,
                    max_debit=amount+fee, currency="PLN", expires_at=4102444800)
    require(report["approved"] == approved and approval["attestation_verified"] is True
            and all(terms[k] == approved[k] for k in ("amount","fee","max_debit","currency","expires_at")),
            f"sample approval at {i}")
    require(receipt["terms"] == (terms if nlegs else None) and receipt["state"] == ("PRESENT" if nlegs else "ABSENT"),
            f"wrong executed terms in signed receipt at {i}")
    prefix = f"case{i}/"
    raw_legs = [(case,prefix+"A",prefix+"B",amount)] if nlegs else []
    if nlegs == 2:
        raw_legs.append((case+":fee",prefix+"A",prefix+"FEE",7))
    legs = report["legs"]
    require(raw_legs == [tuple(leg[1:5]) for leg in legs]
            and [leg[0] for leg in legs] == report["decision"]["entry_ids"], f"wrong material ledger legs at {i}")
    balances = {prefix+a: 2_000_000 if a == "A" else 0 for a in ("A","B","C","FEE")}
    for leg in legs:
        payload = json.loads(leg[5])
        require(payload["op"] == case and payload["terms"] == approved, f"wrong raw posting payload at {i}")
        balances[leg[2]] -= leg[4]
        balances[leg[3]] += leg[4]
    require(balances == report["balances"], f"wrong material balances at {i}")
    expected_legs = Counter()
    if prof in (1,3):
        policy = report["fee_policy"]
        signed = policy["policy"]
        payee = signed["fee_account"]
        require(signed == {"format":"meta-bom/fee-policy/1", "case_id":case, "terms_sha256":sha(canonical(terms)),
                           "mandate_digest":approval["digest"], "fee_account":payee}
                and (payee == receipt["fee_account"]) == (prof == 1), f"wrong independently signed fee recipient at {i}")
        Ed25519PublicKey.from_public_bytes(fee_pin).verify(base64.b64decode(policy["signature"],validate=True), canonical(signed))
    else:
        require(report["fee_policy"] is None, f"unexpected fee authorization at {i}")
    if nlegs:
        expected_legs[terms["source"],terms["target"],amount] += 1
        if nlegs == 2:
            expected_legs[terms["source"],signed["fee_account"],7] += 1
    actual = Counter((row["source"],row["target"],row["amount"]) for row in receipt["legs"])
    movements = Counter()
    for (src,target,value),count in expected_legs.items():
        movements[src] -= value*count
        movements[target] += value*count
    require(actual == expected_legs and {k:v for k,v in receipt["movements"].items() if v}
            == {k:v for k,v in movements.items() if v}, f"wrong signed legs or movements at {i}")
    return case,sha(canonical(report))


def sample_map(start, stop, archive, observer_pin, fee_pin):
    samples = json.loads(zlib.decompress(archive))
    result = {}
    wanted = set(range(start,min(stop,16)))
    stride = 1_000_003
    wanted.update(range((-start) % stride + start, stop, stride))
    for report in samples:
        i = report["index"]
        require(i in wanted and i not in result,"sample index outside selection or repeated")
        result[i] = verify_report(report,observer_pin,fee_pin)
    require(set(result) == wanted,"missing preselected signed sample")
    return result


def full_reports(db, start, stop, sample, observer_pin, fee_pin, digest_chain):
    from itertools import zip_longest
    row = db.execute("SELECT stop,sha,codec,data FROM raw_reports WHERE start=?", (start,)).fetchone()
    require(row is not None and row[0] == stop and row[2] == "jsonl-zlib9", f"missing full reports at {start}")
    decoder = zlib.decompressobj()
    raw = decoder.decompress(row[3])+decoder.flush()
    require(decoder.eof and not decoder.unused_data and sha(raw) == row[1], f"damaged full archive at {start}")
    require(raw.endswith(b"\n"), f"incomplete report at {start}")
    retained = sample_map(start,stop,sample,observer_pin,fee_pin)
    output = {}
    for idx,line in zip_longest(range(start,stop),raw[:-1].split(b"\n")):
        require(idx is not None and line is not None,f"wrong full report count at {start}")
        report = json.loads(line)
        require(report["index"] == idx, f"full report index mismatch at {idx}")
        verified = verify_report(report, observer_pin, fee_pin)
        require(sha(line) == verified[1], f"report differs from canonical JSON at {idx}")
        if idx in retained:
            require(verified == retained[idx], f"preselected sample differs from full archive at {idx}")
        output[idx]=verified
    digest_chain.update(struct.pack("<QQ",start,stop)+bytes.fromhex(row[1]))
    return output


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--manifest-file-sha256", required=True, help="hash of original manifest bytes from the separately retained start record")
    cli.add_argument("--start", type=int, default=0)
    cli.add_argument("--stop", type=int)
    cli.add_argument("--require-complete", action="store_true")
    cli.add_argument("--all-reports", action="store_true", help="require full retention and check every signed report")
    args = cli.parse_args()
    raw = (args.directory / "manifest.json").read_bytes()
    require(sha(raw) == args.manifest_file_sha256, "unexpected manifest bytes")
    manifest = json.loads(raw)
    require(RECORD.format == manifest["record_format"], "unknown wire format")
    require(tuple(manifest["field_order"]) == FIELD_ORDER and manifest["environment"]["hostname"].lower() == "moon",
            "wrong host or field mask dictionary")
    observer_pin,fee_pin,approval_pin = (bytes.fromhex(manifest[k]) for k in ("observer_pin","fee_pin","approval_pin"))
    require(len(observer_pin) == len(fee_pin) == len(approval_pin) == 32 and len({approval_pin,observer_pin,fee_pin}) == 3,
            "invalid trust anchors")
    stop = manifest["cases"] if args.stop is None else args.stop
    if args.require_complete:
        require(args.start == 0 and stop == manifest["cases"], "final audit must cover the entire frozen plan")
    uri = (args.directory/"journal.sqlite").resolve().as_uri()+"?mode=ro"
    with closing(sqlite3.connect(uri,uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        verify_all = manifest["schema"] == "full-m7-lab/2-full"
        require(verify_all or (manifest["schema"] == "full-m7-lab/1" and not args.all_reports),
                "this cohort does not retain every signed report")
        report_hash = hashlib.sha256()
        if verify_all:
            require(manifest.get("retain_all_reports") is True and manifest.get("report_archive") == {
                "table":"raw_reports","codec":"jsonl-zlib9","digest":"sha256(uncompressed-jsonl)","framing":"canonical-json+LF"},
                "unexpected full archive format")
            verifier = lambda a,b,s:full_reports(db,a,b,s,observer_pin,fee_pin,report_hash)
        else:
            verifier = lambda a,b,s:sample_map(a,b,s,observer_pin,fee_pin)
        result = audit_blocks(db,sha(raw),manifest["cases"],manifest["batch_size"],args.start,stop,verifier)
        if verify_all:
            material = db.execute("SELECT count(*) FROM raw_reports WHERE start>=? AND start<?",(args.start,stop)).fetchone()[0]
            require(material == result["counts"].get("blocks",0), "extra or unsealed report archive in window")
            signed_n = result["counts"].pop("verified_samples",0)
            require(signed_n == result["checked"], "missing independently verified signed reports")
            result["verified_full_reports"] = signed_n
            result["ordered_full_report_digest"] = report_hash.hexdigest()
            if args.require_complete:
                require(db.execute("SELECT count(*) FROM raw_reports").fetchone()[0] == material,
                        "extra full report blocks outside final range")
        if args.require_complete:
            require(result["uncompleted_in_range"] == 0, "unfinished final audit")
            require(db.execute("SELECT count(*) FROM done").fetchone()[0] == result["counts"].get("blocks",0),
                    "extra material outside campaign range")
        result["manifest_file_sha256"] = sha(raw)
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
