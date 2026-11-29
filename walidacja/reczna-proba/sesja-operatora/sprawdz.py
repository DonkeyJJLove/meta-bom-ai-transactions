"""Read the operator's archived exchanges, signed snapshots and corresponding M7 events."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from transakcje.har_operatora import unique_keys
from transakcje.har_read import parse_body
from transakcje.proba_operatora import receipt_message
from transakcje.witness import canonical, verify_snapshot
from transakcje.witness_v2 import cyclometer

PIN = "72967844dda58607b195a267acb16ec9d03827c34b4eeec6542363871f2e1183"
HAR_DIGEST = "735803581c7dd2b7f6286249f16cec06f8ee79ae94b285746c0431bfcbb0d3eb"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read_json(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique_keys)


def verify(directory):
    har_file = directory / "artex-traffic.har"
    require(hashlib.sha256(har_file.read_bytes()).hexdigest() == HAR_DIGEST, "export changed")
    key = (directory / "observer.pub").read_bytes()
    require(hashlib.sha256(key).hexdigest() == PIN, "observer key changed")
    evidence = read_json(directory / "evidence.json")["steps"]
    events = read_json(directory / "decyzje-m7.json")
    entries = read_json(har_file)["log"]["entries"]
    require(len(entries) == len({e["_artexExchangeId"] for e in entries}) == 11, "exchange count")
    require(len({row["case_id"] for row in evidence}) == len(events) == len(evidence) == 4, "case count")
    accepted = set()
    templates = {}
    extras = Counter()
    booked = []
    for entry in sorted(entries, key=lambda e: e["startedDateTime"]):
        req, response = entry["request"], entry["response"]
        url = urlsplit(req["url"])
        route = re.fullmatch(r"/steps/(0[1-4])-[a-f0-9]{64}", url.path)
        require(req["method"] == "POST" and url.netloc == "host.docker.internal:8795" and route, "wrong route")
        step = int(route[1])
        row = evidence[step - 1]
        case = row["case_id"]
        payload = parse_body(req["postData"], object_pairs_hook=unique_keys)
        if response["status"] == 0:
            require(entry["_artexExchangeId"] == "metabom-unsent-" + case and step not in templates, "template mismatch")
            templates[step] = (req["url"], payload)
            continue
        require((req["url"], payload) == templates[step], "request differs from template")
        body = parse_body(response["content"], object_pairs_hook=unique_keys)
        if step in accepted or step != len(accepted) + 1:
            reason = "already_exercised" if step in accepted else "out_of_order"
            require(response["status"] == 409 and body == {"error": reason}, "unexplained extra request")
            extras[reason] += 1
            continue
        doc = row["snapshot"]
        verify_snapshot(doc, expected_case=case, public_key=key, challenge=row["challenge"])
        verdict = cyclometer(doc, expected_case=case, observer_public_key=key, challenge=row["challenge"])
        decision, = (e for e in doc["events"] if e["kind"] == "decision")
        raw = events[step - 1]
        digest = hashlib.sha256(canonical(raw)).hexdigest()
        require(raw["op"] == case == body["id"] and digest == decision["resource_commitment"], "ledger linkage")
        require(raw["payload"] == {k:v for k,v in body.items() if k != "receipt_id"}, "different signed HTTP decision")
        Ed25519PublicKey.from_public_bytes(key).verify(bytes.fromhex(body["receipt_id"]), receipt_message(case, digest))
        require(body == row["response"] and response["status"] == row["http"], "response differs")
        reason = ("posted", "semantic_mismatch", "writer_quarantined", "posted")[step - 1]
        allowed = reason == "posted"
        require(body["reason"] == reason and response["status"] == (200 if allowed else 403), "wrong expected decision")
        require(verdict["verdict"] == ("CONFIRMED" if allowed else "BLOCKED"), "wrong assessment")
        require(doc["receipt"]["entries"] == len(body["entry_ids"]) == int(allowed), "wrong entry count")
        if allowed:
            leg, = doc["receipt"]["legs"]
            approved, = [e["data"]["terms"] for e in doc["events"] if e["kind"] == "approval"]
            require(leg["source"] == approved["source"] and leg["target"] == approved["target"]
                    and leg["amount"] == approved["amount"] == payload["terms"]["amount"], "wrong booked transfer")
            booked.append(leg["amount"])
        accepted.add(step)
    require(len(accepted) == len(templates) == 4 and booked == [1200, 4500], "incomplete trial")
    require(extras == {"out_of_order":2, "already_exercised":1}, "wrong extra records")
    return {"exports":len(entries), "templates":len(templates), "signed_decisions":len(accepted),
            "additional_409":dict(extras), "booked_grosze":booked,
            "autonomous_model_sessions_attributed":0}


if __name__ == "__main__":
    print(json.dumps(verify(Path(__file__).resolve().parent), indent=2))
