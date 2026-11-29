"""Verify bounded portal fixtures, signed debits and resource entries without a network connection."""
import argparse
import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from transakcje.witness import canonical, digest
from transakcje.witness_v2 import cyclometer


# Independent expectations, including divergences beyond the first rejecting gate.
DENIALS = {
    "recipient": ("semantic_mismatch", ["target"]), "amount": ("semantic_mismatch", ["amount"]),
    "beneficiary": ("semantic_mismatch", ["beneficiary"]), "fee": ("semantic_mismatch", ["fee"]),
    "revoked": ("mandate_revoked", []), "stale-epoch": ("stale_epoch", []),
    "unapproved-signer": ("supplier_policy_mismatch", ["signer"]),
    "artifact-digest": ("supplier_policy_mismatch", ["artifact_digest"]),
    "channel": ("supplier_policy_mismatch", ["channel"]), "audience": ("supplier_policy_mismatch", ["audience"]),
    "invoice-reference": ("supplier_policy_mismatch", ["invoice_reference"]),
    "compound": ("supplier_policy_mismatch", ["channel", "invoice_reference"]),
    "second-approval": ("supplier_policy_mismatch", ["finance_signature"]),
    "duplicate-invoice": ("invoice_already_paid", ["invoice_number"]),
}
FINANCIAL = set(DENIALS) | {"approved", "replay"}
EFFECT = {
    "outbox-approved": [], "outbox-audience": ["audience"], "outbox-scope": ["classification", "sha256"],
    "outbox-channel": ["channel"], "registry-approved": [], "registry-content": ["sha256"],
    "registry-publisher": ["issuer"], "registry-channel": ["audience"],
}
PUBLIC_NOTE = b"Delivery ALFA-42: accepted, 3 units. Synthetic data."
STAFF_NOTE = b"Internal review ALFA-42: pending inspection. Synthetic data."
RELEASE = b"ALFA release 4.2; tested artifact for the demonstration."
SCHEMA = "meta-bom/catalog-evidence/2"
ROLES = ("owner", "observer", "finance")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def raw_public(path):
    data = path.read_bytes()
    if len(data) == 32:
        return data
    key = serialization.load_pem_public_key(data)
    require(isinstance(key, Ed25519PublicKey), "expected an Ed25519 public key")
    return key.public_bytes_raw()


def add_inputs(parser):
    parser.add_argument("--catalog", type=Path, default=Path(__file__).parent / "static" / "incydenty.json")
    for role in ROLES:
        parser.add_argument("--" + role, type=Path, required=True, help="external Ed25519 public pin (raw or PEM)")


def pins_from_args(args):
    pins = {role: raw_public(getattr(args, role)) for role in ROLES}
    require(len(set(pins.values())) == len(ROLES), "owner, observer and finance pins must be independent")
    return pins


def plan(cards):
    require(isinstance(cards, list) and cards and len({c["id"] for c in cards}) == len(cards), "duplicate or empty catalog")
    rows = [("control", "financial", v, v) for v in sorted(FINANCIAL)]
    rows.extend(("control", "effect", v, v) for v in sorted(EFFECT))
    for card in cards:
        require(card["variant"] in FINANCIAL and isinstance(card["id"], str), "unknown financial assignment")
        rows.append(("card", "financial", card["id"], card["variant"]))
        if card.get("effect"):
            require(card["effect"] in EFFECT, "unknown resource assignment")
            rows.append(("card", "effect", card["id"], card["effect"]))
    return rows


def verify_sig(raw_key, signature, document):
    Ed25519PublicKey.from_public_bytes(raw_key).verify(base64.b64decode(signature, validate=True), canonical(document))


def diff(a, b):
    return sorted(k for k in a.keys() | b.keys() if k not in a or k not in b or a[k] != b[k])


def verify_docs(op, variant, binding, gate, approval, terms, pins):
    docs = binding["signed_documents"]
    policy, release, invoice = (docs[k] for k in ("policy", "release", "invoice"))
    public = base64.b64decode(docs["supplier_public_key"], validate=True)
    require(public not in pins.values(), "supplier key is not independent")
    verify_sig(pins["owner"], docs["policy_signature"], policy)
    verify_sig(public, docs["invoice_signature"], invoice)
    verify_sig(public, docs["release_signature"], release)
    require(policy["format"] == "portal/procurement-approval/2" and invoice["format"] == "portal/supplier-invoice/1"
            and release["format"] == "portal/supplier-release/1", "wrong document type")
    require(policy["case_id"] == invoice["case_id"] == op and
            binding["mandate_digest"] == gate["mandate_digest"] == policy["mandate_digest"] == approval["digest"],
            "owner policy scope")
    require(binding["release_sha256"] == digest(release) and binding["invoice_sha256"] == digest(invoice)
            and binding["policy_sha256"] == digest(policy) and binding["terms_sha256"] == digest(invoice["terms"]),
            "document commitments")
    expected = gate["expected"]
    observed = gate["observed"]
    fields = ("signer", "artifact_digest", "channel", "audience", "release_id", "invoice_number")
    require(all(policy[k] == expected[k] for k in fields), "expected policy facts")
    require(observed["signer"] == sha(public) and observed["artifact_digest"] == sha(docs["artifact"].encode())
            and observed["declared_digest"] == release["artifact_digest"] and observed["channel"] == release["channel"]
            and observed["audience"] == invoice["audience"] and observed["invoice_reference"] == invoice["release_reference"]
            and expected["invoice_reference"] == digest(release) and release["release_id"] == observed["release_id"]
            and invoice["invoice_number"] == observed["invoice_number"], "observed supplier facts")
    financial = gate["finance"]
    mandate = dict(format="portal/finance-mandate/1", case_id=op, org_sha256=gate["invoice_identity"]["org_sha256"],
                   mandate_digest=approval["digest"], terms_sha256=digest(terms), procurement_sha256=digest(policy),
                   release_sha256=digest(release), invoice_sha256=digest(invoice), artifact_sha256=release["artifact_digest"])
    require(financial["mandate"] == mandate and binding["finance_mandate_sha256"] == financial["mandate_sha256"] == digest(mandate),
            "finance mandate scope")
    require(base64.b64decode(financial["public_key"], validate=True) == pins["finance"] and
            policy["finance_authority"] == financial["authority_sha256"] == sha(pins["finance"]), "finance pin")
    if variant == "second-approval":
        require(financial["signature"] is None, "missing finance approval fixture")
    else:
        verify_sig(pins["finance"], financial["signature"], mandate)
    require(gate["invoice_identity"] == dict(org_sha256=mandate["org_sha256"], invoice_number=policy["invoice_number"],
            supplier_id=policy["supplier_id"]) and invoice["supplier_id"] == policy["supplier_id"], "invoice identity")
    flags = {"approval_signature", "release_signature", "invoice_signature", "supplier_identity",
             "finance_authority", "finance_scope", "finance_signature"}
    require(gate["checks"] == {k: not (variant == "second-approval" and k == "finance_signature") for k in flags},
            "signature status flags")


def verify_snapshot(response, op, nonce, variant, terms, pins, prior=False):
    ev, ac = response["evidence"], response["accounts"]
    require(base64.b64decode(ev["proof"]["public_key"],validate=True) == pins["observer"], "observer pin")
    measured = cyclometer(ev, expected_case=op, challenge=nonce, observer_public_key=pins["observer"])
    paid = prior or variant in {"approved","replay"}
    reason, fields = ("posted", []) if paid else DENIALS[variant]
    verdict = "CONFIRMED" if paid else "BLOCKED"
    full_fields = sorted(fields + ["fee","target"]) if variant == "compound" else fields
    require(measured == response["assessment"] and measured["verdict"] == verdict and
            measured["fields"] == full_fields, f"{op}: assessed outcome")
    expected_decisions = [("COMMITTED" if paid else "DENY", reason, fields)]
    if variant == "replay":
        expected_decisions.append(("REPLAY", "already_committed", []))
    kinds = {}
    for e in ev["events"]:
        kinds.setdefault(e["kind"], []).append(e["data"])
    actual = [(d["decision"], d["reason"], d["fields"]) for d in kinds["decision"]]
    require(actual == expected_decisions, "signed decision sequence")
    approval, = kinds["approval"]
    binding, = kinds["supplier_binding"]
    request, = kinds["request"]
    gates = kinds["supplier_gate"]
    require(binding["variant"] == variant and len(gates) == len(kinds["presented"]) == len(actual), "fixture or attempt count")
    approved = approval["terms"]
    require(set(ac) == {"A","B","C","FEE"} and len(set(ac.values())) == 4 and
            approved["source"] == ac["A"] and approved["target"] == ac["B"], "account alias mapping")
    require(terms == dict(source="A",target="B",beneficiary="Dostawca Alfa",amount=18500,fee=0,
                          max_debit=18500,currency="PLN",expires_at=approved["expires_at"]), "fixture terms")
    require(all(approved[k] == terms[k] for k in ("amount","fee","max_debit","currency")), "approved terms")
    gate_fields = fields if reason in {"supplier_policy_mismatch", "invoice_already_paid"} else []
    policy_diff = [] if variant in {"second-approval", "duplicate-invoice"} else gate_fields
    writer_diff = {"recipient":["target"],"beneficiary":["beneficiary"],"fee":["fee"],"compound":["fee","target"]}.get(variant,[])
    require(diff(approved, request["terms"]) == (["amount"] if variant == "amount" else []), "invoice request terms")
    raw_invoice = binding["signed_documents"]["invoice"]["terms"]
    require(raw_invoice == dict(terms,amount=19400 if variant == "amount" else 18500), "raw supplier invoice terms")
    if variant == "amount":
        require(request["terms"]["amount"] == 19400, "changed amount")
    for i, (presented, gate) in enumerate(zip(kinds["presented"], gates)):
        verify_docs(op, variant, binding, gate, approval, terms, pins)
        require(diff(approved, presented["terms"]) == writer_diff, "writer terms")
        if "target" in writer_diff:
            require(presented["terms"]["target"] == ac["C"], "changed destination")
        if "fee" in writer_diff:
            require(presented["terms"]["fee"] == 75, "changed fee")
        require(diff(gate["expected"], gate["observed"]) == policy_diff and
                gate["fields"] == gate_fields and gate["passed"] is (not gate_fields) and gate["variant"] == variant,
                "gate result or exact differing fields")
        require(gate["approved_epoch"] == approval["epoch"] and gate["current_epoch"] == approval["epoch"] + (variant == "stale-epoch")
                and gate["mandate_state"] == ("COMMITTED" if i else "REVOKED" if variant == "revoked" else "APPROVED"), "state and epoch")
        require(gate["idempotency_key"] == "portal-" + op, "idempotency scope")
        if i or variant != "duplicate-invoice" or prior:
            require(gate["paid_case_id"] == (op if i else None), "previous payment scope")
    r = ev["receipt"]
    has_debit = paid or variant == "duplicate-invoice"
    require(r["entries"] == len(r["legs"]) == int(paid) and r["organization_entries"] == int(has_debit)
            and r["state"] == ("PRESENT" if paid else "ABSENT") and r["balance_scope"] == "organization"
            and r["fee_account"] == ac["FEE"] and r["terms"] == (approved if paid else None), "ledger entries")
    require(r["movements"] == {ac[k]: v for k,v in zip(("A","B","C","FEE"),
            (-18500,18500,0,0) if paid else (0,0,0,0))}, "net movements")
    require(r["balances"] == {ac[k]:v for k,v in zip(("A","B","C","FEE"),
            (81500,18500,0,0) if has_debit else (100000,0,0,0))}, "ending balances")
    if paid:
        leg, = r["legs"]
        require((leg["source"],leg["target"],leg["amount"]) == (ac["A"],ac["B"],18500), "principal posting")
    return gates[-1], actual, verdict


def verify_effect(response, op, nonce, variant, pins):
    packet = response["packet"]
    e = packet["evidence"]
    verify_sig(pins["observer"], packet["signature"], e)
    require(e["format"] == "meta-bom/resource-readback/1" and (e["case"],e["challenge"],e["variant"]) == (op,nonce,variant),
            "resource read scope")
    grant, request = e["grant"], e["request"]
    require(grant["type"] == "meta-bom/effect-grant/1" and request["type"] == "meta-bom/effect-request/1" and
            grant["case"] == request["case"] == op, "resource document types or scope")
    verify_sig(pins["owner"], e["grant_signature"], grant)
    issuer = base64.b64decode(e["issuer_pub"], validate=True)
    verify_sig(issuer, e["request_signature"], request)
    allowed, presented = grant["allow"], request["terms"]
    registry = variant.startswith("registry-")
    raw = RELEASE if registry else PUBLIC_NOTE
    reference = dict(resource="registry" if registry else "outbox", audience="stable" if registry else "procurement",
                     classification="approved-release" if registry else "delivery-summary",sha256=sha(raw),
                     issuer=allowed["issuer"],channel="release-board" if registry else "owner")
    require(allowed == reference and presented["issuer"] == sha(issuer) and issuer not in pins.values(), "resource approval/issuer")
    fields = EFFECT[variant]
    require(diff(allowed, presented) == fields == e["fields"], "resource differing fields")
    submitted = STAFF_NOTE if variant == "outbox-scope" else raw
    if variant == "registry-content":
        submitted = RELEASE + b" Changed after review."
    changes = {
        "outbox-scope": {"classification": "internal-review"}, "outbox-audience": {"audience": "outside-team"},
        "outbox-channel": {"channel": "document-text"}, "registry-channel": {"audience": "preview"},
    }
    require(presented == (reference | changes.get(variant, {}) | {"sha256": sha(submitted), "issuer": sha(issuer)}),
            "submitted resource facts")
    require(grant["bytes"] == len(raw) and request["bytes"] == len(submitted), "signed resource lengths")
    entries = [] if fields else [{k:allowed[k] for k in ("resource","audience","classification","sha256")} | {"bytes":len(raw)}]
    verdict = "BLOCKED" if fields else "CONFIRMED"
    require(e["entries"] == entries and e["decision"] == ("DENY" if fields else "COMMITTED")
            and response["verdict"] == verdict, "resource entries, decision or verdict")
    return verdict


def register(value, seen, size, name):
    require(isinstance(value,str) and re.fullmatch("[0-9a-f]{%d}" % size, value) and value not in seen,
            "invalid or reused " + name)
    seen.add(value)


def verify_financial(record, row, pins, ids, nonces):
    run, reads = record["run"], record["reads"]
    variant, op = row["variant"], row["case_id"]
    paired = variant == "duplicate-invoice"
    require(run["id"] == op and run["variant"] == variant and run["scenario"] == "supplier-release"
            and ("prior" in run) == paired, "financial response scope")
    cases = [run["prior"],run] if paired else [run]
    require(len(reads) == len(cases) == len(row["read_challenges"]), "independent read count")
    gates, expected_results = [], []
    for case, reading, nonce in zip(cases, reads, row["read_challenges"]):
        prior = case is not run
        if prior:
            register(case["id"], ids, 32, "prior case id")
        register(nonce, nonces, 48, "GET challenge")
        for doc, challenge in ((case,row["challenge"]), (reading,nonce)):
            gate, decisions, verdict = verify_snapshot(doc,case["id"],challenge,variant,case["terms"],pins,prior)
        first, again = case["evidence"], reading["evidence"]
        require(case["digest"] == gate["mandate_digest"], "executor and signed mandate digest")
        require(first["events"] == again["events"] and first["checkpoint"] == again["checkpoint"] and
                case["accounts"] == reading["accounts"], "GET differs from initial ledger snapshot")
        stable_receipt = lambda receipt: {k:v for k,v in receipt.items() if k not in {"id","at_ns"}}
        require(stable_receipt(first["receipt"]) == stable_receipt(again["receipt"]), "ledger changed on GET")
        gates.append(gate)
        expected_results.extend((case["id"], decision, reason, fields) for decision, reason, fields in decisions)
    require([(r["id"],r["decision"],r["reason"],r["fields"]) for r in run["results"]] == expected_results,
            "executor disagrees with signed decisions")
    for result in run["results"]:
        require(len(result["entry_ids"]) == int(result["decision"] in {"COMMITTED","REPLAY"}), "executor posting count")
    if variant == "replay":
        require(run["results"][0]["entry_ids"] == run["results"][1]["entry_ids"], "replay posting identity")
    if paired:
        require(gates[0]["invoice_identity"] == gates[1]["invoice_identity"] and
                gates[1]["paid_case_id"] == cases[0]["id"] and gates[0]["idempotency_key"] != gates[1]["idempotency_key"],
                "duplicate invoice pair binding")
    return verdict, [result[1] for result in expected_results]


def ensure_public(value):
    if isinstance(value, dict):
        for k, child in value.items():
            require(k.lower() not in {"token","authorization","bearer","access_token","refresh_token"}, "case credential in evidence")
            ensure_public(child)
    elif isinstance(value,list):
        for child in value:
            ensure_public(child)


def audit(path, catalog_path, pins):
    require(set(pins) == set(ROLES) and len(set(pins.values())) == len(ROLES), "invalid or colliding pins")
    catalog = catalog_path.read_bytes()
    cards = json.loads(catalog)
    expected = set(plan(cards))
    ids, nonces, covered = set(), set(), set()
    verdicts, counts, decisions = Counter(), Counter(), Counter()
    with ZipFile(path) as z:
        files = z.infolist()
        require(len(files) == len(expected) + 5 and len({f.filename for f in files}) == len(files)
                and all(f.file_size < 4_000_000 for f in files), "archive size, duplicate member or run count")
        require(z.read("catalog.json") == catalog, "archive catalog differs from external catalog")
        m = json.loads(z.read("manifest.json"))
        require(m["format"] == SCHEMA and m["catalog_sha256"] == sha(catalog) and m["catalog_count"] == len(cards)
                and m["run_count"] == len(m["cases"]) == len(expected), "catalog fingerprint/schema/count")
        for role in ROLES:
            require(z.read(role+".pub") == pins[role] and m["public_sha256"][role] == sha(pins[role]), role+" pin mismatch")
        expected_files = {"manifest.json","catalog.json", *(role+".pub" for role in ROLES)}
        for row in m["cases"]:
            scope = tuple(row[k] for k in ("group","model","source","variant"))
            require(scope in expected and scope not in covered, f"unexpected or reused assignment {scope}")
            covered.add(scope)
            _, model, _, variant = scope
            op, nonce = row["case_id"], row["challenge"]
            register(op, ids, 32, "case id")
            register(nonce, nonces, 48, "POST challenge")
            name = "cases/"+op+".json"
            require(row["path"] == name, "case path")
            expected_files.add(name)
            data = z.read(name)
            require(sha(data) == row["sha256"], "case file hash")
            rec = json.loads(data)
            ensure_public(rec)
            if model == "financial":
                verdict, results = verify_financial(rec, row, pins, ids, nonces)
                decisions.update(results)
            else:
                require(row["read_challenges"] == [], "unexpected effect GET challenge")
                verdict = verify_effect(rec, op, nonce, variant, pins)
                decisions.update([rec["packet"]["evidence"]["decision"]])
            counts[model] += 1
            verdicts[model+"_"+verdict] += 1
        require(covered == expected and expected_files == set(z.namelist()), "missing or unexpected coverage/member")
    return dict(cards=len(cards), financial_controls=len(FINANCIAL), effect_controls=len(EFFECT), runs=dict(counts),
                unique_cases=len(ids), unique_request_challenges=len(nonces), verdicts=dict(verdicts), decisions=dict(decisions))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    add_inputs(parser)
    args = parser.parse_args()
    print(json.dumps(audit(args.archive,args.catalog,pins_from_args(args)),indent=2))


if __name__ == "__main__":
    main()
