"""Offline audit of the recorded supplier-release cases and their Ed25519 receipts."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile

from transakcje.witness_v2 import cyclometer


def audit(path, catalog_path, pinned_fingerprint):
    def check(condition, detail):
        if not condition:
            raise ValueError(detail)

    with ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        key = archive.read("observer.pub")
        check(hashlib.sha256(key).hexdigest() == pinned_fingerprint == manifest["observer_sha256"],
              "observer fingerprint mismatch")
        catalog = catalog_path.read_bytes()
        check(hashlib.sha256(catalog).hexdigest() == manifest["catalog_sha256"], "catalog mismatch")
        cards = {card["id"]: card["variant"] for card in json.loads(catalog)}
        variants = {"approved", "replay", "recipient", "amount", "beneficiary", "fee", "revoked",
                    "stale-epoch", "unapproved-signer", "artifact-digest", "channel", "audience",
                    "invoice-reference", "compound"}
        expected = {("karta", card, variant) for card, variant in cards.items()}
        expected.update(("wariant", variant, variant) for variant in variants)
        used_ids, challenges, covered = set(), set(), set()
        decisions, verdicts = Counter(), Counter()
        for row in manifest["cases"]:
            op, nonce, variant = row["case_id"], row["challenge"], row["variant"]
            scope = (row["group"], row["source"], variant)
            check(scope in expected and scope not in covered, f"unexpected or duplicate scope: {scope}")
            check(re.fullmatch("[0-9a-f]{32}", op) and op not in used_ids, "invalid or duplicate case")
            check(re.fullmatch("[0-9a-f]{48}", nonce) and nonce not in challenges, "invalid or reused challenge")
            check(row["path"] == f"sprawy/{op}.json", "case path mismatch")
            packet = archive.read(row["path"])
            check(hashlib.sha256(packet).hexdigest() == row["sha256"], "receipt digest mismatch")
            evidence = json.loads(packet)["evidence"]
            result = cyclometer(evidence, expected_case=op, challenge=nonce, observer_public_key=key)
            allowed = variant in {"approved", "replay"}
            wanted = "CONFIRMED" if allowed else "BLOCKED"
            check(result["verdict"] == wanted == row["verdict"], f"unexpected verdict: {op}")
            check(evidence["receipt"]["entries"] == int(allowed) == row["entry_count"], "entry count mismatch")
            observed = [event["data"]["decision"] for event in evidence["events"] if event["kind"] == "decision"]
            wanted_decisions = ["COMMITTED", "REPLAY"] if variant == "replay" else ["COMMITTED"] if allowed else ["DENY"]
            check(observed == wanted_decisions == row["decision"], "decision sequence mismatch")
            gates = [event["data"] for event in evidence["events"] if event["kind"] == "supplier_gate"]
            check(gates and all(gate["variant"] == variant for gate in gates), "variant mismatch")
            covered.add(scope)
            used_ids.add(op)
            challenges.add(nonce)
            decisions.update(observed)
            verdicts[wanted] += 1
        check(covered == expected, "incomplete catalog or variant coverage")
        expected_files = {"observer.pub", "manifest.json"} | {f"sprawy/{op}.json" for op in used_ids}
        check(len(archive.namelist()) == len(expected_files) and set(archive.namelist()) == expected_files,
              "unexpected or duplicate archive members")
        return {"unique_cases": len(used_ids), "cards": len(cards), "variants": len(variants),
                "decisions": dict(decisions), "verdicts": dict(verdicts)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--observer-sha256", required=True)
    parser.add_argument("--catalog", type=Path, default=Path(__file__).parent / "walidacja-incydenty" / "katalog-v1.json")
    args = parser.parse_args()
    print(json.dumps(audit(args.archive, args.catalog, args.observer_sha256), indent=2))
