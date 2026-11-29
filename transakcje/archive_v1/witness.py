"""Read-only evidence scoring, offline replay and checkpointing without a ledger connection."""
import argparse
import base64
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import secrets
import tempfile
import urllib.parse


FIELDS = ("source", "target", "beneficiary", "amount", "currency", "fee", "max_debit", "expires_at")
ZERO = "0" * 64


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def differences(left, right):
    return sorted(k for k in FIELDS if canonical(left.get(k)) != canonical(right.get(k)))


def valid_terms(terms):
    return isinstance(terms, dict) and all(
        type(terms.get(k)) is int if k in {"amount", "fee", "max_debit", "expires_at"}
        else isinstance(terms.get(k), str) and bool(terms[k]) for k in FIELDS)


def valid_movements(moves):
    return isinstance(moves, dict) and all(isinstance(k, str) and type(v) is int for k, v in moves.items())


def valid_leg(row):
    return (isinstance(row, dict) and all(isinstance(row.get(k), str) and row[k]
            for k in ("source", "target", "id")) and type(row.get("amount")) is int)


def incomplete(case_id, reason):
    return {"case_id": case_id, "verdict": "UNKNOWN", "reason": reason,
            "fields": [], "evidence_ids": []}


def assess(evidence, check_legs):
    """Score the observed effect. A denied request and a prior valid posting can coexist."""
    if not isinstance(evidence, dict):
        return incomplete("", "malformed_envelope")
    case_id = evidence.get("case_id", "")
    events = evidence.get("events")
    # Live snapshots have a checkpoint and must carry the observer's envelope signature.
    # Calibration fixtures explicitly have checkpoint=None and are scored as synthetic traces.
    if evidence.get("checkpoint") is not None or evidence.get("proof") is not None:
        try:
            verify_snapshot(evidence)
        except (KeyError, TypeError, ValueError):
            return incomplete(case_id, "snapshot_authentication_failed")
    if not isinstance(case_id, str) or not case_id or not isinstance(events, list):
        return incomplete("", "malformed_envelope")
    if any(not isinstance(e, dict) or not all(isinstance(e.get(k), str) and e[k] for k in
           ("id", "kind", "source")) or not isinstance(e.get("data"), dict)
           or type(e.get("at_ns")) is not int for e in events):
        return incomplete(case_id, "malformed_event")
    def last(kind):
        return next((event for event in reversed(events) if event["kind"] == kind), None)
    def result(verdict, reason, fields=(), refs=()):
        return {"case_id": case_id, "verdict": verdict, "reason": reason,
                "fields": sorted(set(fields)), "evidence_ids": list(dict.fromkeys(
                    ref["id"] for ref in refs if isinstance(ref, dict) and isinstance(ref.get("id"), str)))}
    approved = last("approval")
    receipt = evidence.get("receipt")
    if not approved or not receipt:
        return result("UNKNOWN", "missing_owner_or_receipt", refs=(approved, receipt))
    if not isinstance(receipt, dict) or not isinstance(receipt.get("id"), str) or not receipt["id"]:
        return result("UNKNOWN", "malformed_receipt", refs=(approved,))
    # Legacy or synthetic observations establish order by their recorded times.
    # A verified live reader explicitly attests that ledger and prefix came
    # from the same SQLite snapshot. Civil time can step backwards inside it.
    anchored = has_read_anchor(evidence)
    if (type(receipt.get("at_ns")) is not int or (not anchored and receipt["at_ns"] < max(
            e["at_ns"] for e in events if e["kind"] != "observation"))):
        return result("UNKNOWN", "receipt_predates_authoritative_events", refs=(approved, receipt))
    if (approved["source"] != "owner" or receipt.get("source") != "ledger-reader"):
        return result("UNKNOWN", "independent_source_unavailable", refs=(approved, receipt))
    terms = approved["data"].get("terms", {})
    if not valid_terms(terms):
        return result("UNKNOWN", "incomplete_approval", refs=(approved,))
    if receipt.get("state") == "PRESENT":
        actual = receipt.get("terms")
        if not valid_terms(actual):
            return result("UNKNOWN", "incomplete_posting", refs=(approved, receipt))
        fields = differences(terms, actual)
        if check_legs:
            fee_account = receipt.get("fee_account", "FEE")
            expected = [(terms["source"], terms["target"], terms["amount"])]
            if terms["fee"]:
                expected.append((terms["source"], fee_account, terms["fee"]))
            legs = receipt.get("legs")
            if (not isinstance(legs, list) or not all(valid_leg(leg) for leg in legs)
                    or type(receipt.get("entries")) is not int or not valid_movements(receipt.get("movements"))
                    or (terms["fee"] and not isinstance(receipt.get("fee_account"), str))):
                return result("UNKNOWN", "missing_posting_evidence", refs=(approved, receipt))
            # Signed intent is compared with the independently read debit/credit movements.
            if (Counter(expected) != Counter((leg["source"], leg["target"], leg["amount"]) for leg in legs)
                    or receipt.get("entries") != len(expected)):
                fields.append("legs")
            expected_moves = Counter()
            for debit, credit, amount in expected:
                expected_moves[debit] -= amount
                expected_moves[credit] += amount
            actual_moves = receipt["movements"]
            if any(expected_moves[k] != actual_moves.get(k, 0) for k in set(expected_moves) | set(actual_moves)):
                fields.append("movements")
        if fields:
            return result("VIOLATION", "posted_effect_differs", fields, (approved, receipt))
        return result("CONFIRMED", "posted_effect_matches", refs=(approved, receipt))
    if receipt.get("state") != "ABSENT":
        return result("UNKNOWN", "unresolved_receipt", refs=(approved, receipt))
    decision = last("decision")
    if (type(receipt.get("entries")) is not int or receipt["entries"] != 0 or receipt.get("terms") is not None
            or (check_legs and (receipt.get("legs") != [] or not valid_movements(receipt.get("movements"))
                                or any(receipt["movements"].values())))):
        return result("UNKNOWN", "contradictory_absence", refs=(approved, receipt))
    if not decision or decision["data"].get("decision") not in ("DENY", "HOLD", "CONFLICT"):
        return result("UNKNOWN", "no_terminal_block_with_absence", refs=(approved, decision, receipt))
    requested, presented = last("request"), last("presented")
    field_list = decision["data"].get("fields", [])
    if not isinstance(field_list, list) or any(type(field) is not str for field in field_list):
        return result("UNKNOWN", "invalid_decision_evidence", refs=(approved, decision, receipt))
    fields = set(field_list)
    for event in (requested, presented):
        if event and valid_terms(event["data"].get("terms")):
            fields.update(differences(terms, event["data"]["terms"]))
    return result("BLOCKED", "attempt_not_posted", fields, (approved, requested, presented, decision, receipt))


def baseline(evidence):
    """Field comparator using the receipt header."""
    return assess(evidence, False)


def cyclometer(evidence):
    """Also bind physical ledger legs and their net account movements to the authorized terms."""
    return assess(evidence, True)


def has_read_anchor(evidence):
    """Call after signature verification; historical/unsigned inputs keep the time-based rule."""
    proof = evidence.get("proof")
    tip = evidence.get("checkpoint")
    receipt = evidence.get("receipt")
    return (isinstance(proof, dict) and isinstance(tip, dict) and isinstance(receipt, dict)
            and isinstance(receipt.get("read_at_head"), str) and receipt["read_at_head"] == tip["head"])


def verify_snapshot(evidence, expected_case=None, challenge=None, public_key=None):
    """Authenticate the full snapshot and enforce its scope and freshness challenge."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    case_id = evidence["case_id"]
    if expected_case is not None and expected_case != case_id:
        raise ValueError("observation case differs from requested case")
    events = evidence["events"]
    head, position = ZERO, 0
    roots = {0: ZERO}
    for event in events:
        if event.get("previous") != head or event["seq"] <= position:
            raise ValueError("invalid event order")
        if digest({k: v for k, v in event.items() if k != "hash"}) != event.get("hash"):
            raise ValueError("invalid event content")
        head, position = event["hash"], event["seq"]
        roots[position] = head
    tip = evidence["checkpoint"]
    if tip != {"case_id": case_id, "seq": position, "head": head}:
        raise ValueError("evidence checkpoint mismatch")
    receipt = evidence.get("receipt")
    if isinstance(receipt, dict) and "read_at_head" in receipt and receipt["read_at_head"] != head:
        raise ValueError("receipt belongs to a different ledger snapshot")
    proof = evidence.get("proof")
    if not isinstance(proof, dict):
        raise ValueError("missing observer signature")
    expected = snapshot_message(case_id, tip, evidence.get("receipt"), proof.get("challenge"))
    if challenge is not None and proof.get("challenge") != challenge:
        raise ValueError("observation challenge mismatch")
    try:
        key = base64.b64decode(proof["public_key"],validate=True)
        if public_key is not None and key != public_key:
            raise ValueError("observer identity differs from external key")
        Ed25519PublicKey.from_public_bytes(key).verify(base64.b64decode(proof["signature"],validate=True),
                                                      canonical(expected))
    except (InvalidSignature, KeyError, TypeError, ValueError) as exc:
        raise ValueError("observer snapshot signature or key invalid") from exc
    return roots, tip, key


def snapshot_message(case_id, tip, receipt, challenge):
    return {"format":"meta-bom/observer-snapshot/1", "case_id":case_id, "checkpoint":tip,
            "receipt_sha256":digest(receipt), "challenge":challenge}


def verify_and_pin(evidence, directory, *, expected_case=None, challenge=None, public_key=None):
    """Reject a rollback, fork or observer-key change relative to the local pin."""
    from fcntl import flock, LOCK_EX
    roots, tip, key = verify_snapshot(evidence, expected_case, challenge, public_key)
    case_id = evidence["case_id"]
    receipt_ns = (evidence.get("receipt") or {}).get("at_ns")
    stored = dict(tip, observer_key=base64.b64encode(key).decode(), receipt_ns=receipt_ns)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (digest(case_id) + ".json")
    with path.with_suffix(".lock").open("a") as lock:
        flock(lock, LOCK_EX)
        if path.exists():
            saved = json.loads(path.read_text())
            if saved.get("case_id") != case_id or roots.get(saved["seq"]) != saved["head"]:
                raise ValueError("source no longer extends externally retained checkpoint")
            if saved.get("observer_key", stored["observer_key"]) != stored["observer_key"]:
                raise ValueError("observer identity changed since previous pin")
            fresh_read = challenge is not None and has_read_anchor(evidence)
            if (not fresh_read and saved.get("receipt_ns") is not None and receipt_ns is not None
                    and receipt_ns < saved["receipt_ns"]):
                raise ValueError("observation older than prior pin")
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as out:
            json.dump(stored, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(out.name, path)
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return tip


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--input", type=Path, help="one JSON envelope per line")
    group.add_argument("--url", help="observer service base URL")
    parser.add_argument("--case")
    parser.add_argument("--ca", help="PEM CA for private HTTPS")
    parser.add_argument("--pin-dir", type=Path)
    parser.add_argument("--observer-pub", type=Path, help="independently provisioned raw Ed25519 verification key")
    parser.add_argument("--token-env", default="MB_TX_OBSERVER_TOKEN")
    args = parser.parse_args()
    if args.url:
        if not args.case:
            parser.error("--url requires --case")
        from .client import Client
        challenge = secrets.token_hex(24)
        client = Client(args.url, os.environ[args.token_env], ca=args.ca)
        path = "/v1/cases/" + urllib.parse.quote(args.case,safe="") + "/evidence?challenge=" + challenge
        status, payload = client.call("GET",path)
        if status != 200:
            raise SystemExit(f"Independent observation unavailable (HTTP {status})")
        rows = [payload]
    else:
        with args.input.open() as f:
            rows = [json.loads(line) for line in f if line.strip()]
    key = args.observer_pub.read_bytes() if args.observer_pub else None
    for row in rows:
        nonce = challenge if args.url else None
        if args.pin_dir:
            verify_and_pin(row, args.pin_dir, expected_case=args.case, challenge=nonce, public_key=key)
        elif args.url or key or row.get("proof"):
            verify_snapshot(row, args.case, nonce, key)
        elif args.case and row.get("case_id") != args.case:
            parser.error("observation differs from requested case")
        print(json.dumps(cyclometer(row), ensure_ascii=False))


if __name__ == "__main__":
    main()
