"""Prepare four unsent manual transaction templates or compare an exported HAR offline."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .har_read import MAX_HAR_BYTES, load_bounded, parse_body
from .observer import snapshot
from .proba_operatora import ORG, load_plan, receipt_message
from .witness import canonical, verify_snapshot
from .witness_v2 import cyclometer


DOCKER = "http://host.docker.internal:8795"
STEPS = ((200, "posted"), (403, "semantic_mismatch"), (403, "writer_quarantined"), (200, "posted"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_keys(pairs):
    values = dict(pairs)
    require(len(values) == len(pairs), "ambiguous JSON object with duplicate keys")
    return values


def read_plan(directory):
    requests = load_plan(directory)
    for req in requests:
        require(req["headers"] == {"Content-Type": "application/json"}, "unexpected fixture headers")
    return requests


def template_id(req):
    return "metabom-unsent-" + req["case_id"]


def prepare(directory):
    requests = read_plan(directory)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    entries = []
    for req in requests:
        path = urlsplit(req["url"]).path
        body = json.dumps(req["body"], ensure_ascii=False, separators=(",", ":"))
        entries.append({
            "_artexExchangeId": template_id(req), "comment": f"UNSENT / NIEWYSŁANE — {req['step']}/4",
            "startedDateTime": started, "time": 0,
            "request": {"method": "POST", "url": DOCKER + path, "httpVersion": "HTTP/1.1",
                        "headers": [{"name": "Content-Type", "value": "application/json"}],
                        "queryString": [], "cookies": [], "headersSize": -1, "bodySize": len(body.encode()),
                        "postData": {"mimeType": "application/json", "text": body}},
            "response": {"status": 0, "statusText": "UNSENT", "httpVersion": "HTTP/1.1",
                         "headers": [], "cookies": [], "content": {"size": 0, "mimeType": "text/plain", "text": ""},
                         "redirectURL": "", "headersSize": -1, "bodySize": 0},
            "cache": {}, "timings": {"send": 0, "wait": 0, "receive": 0},
        })
    output = directory / "wzorce.har"
    with output.open("x", encoding="utf-8") as out:
        json.dump({"log": {"version": "1.2", "creator": {"name": "Meta-BOM unsent templates", "version": "1"},
                           "entries": entries}}, out, ensure_ascii=False, indent=2)
    return output


def signed_results(requests, directory):
    key = load_bounded(directory / "observer.pub", 32)
    evidence = json.loads(load_bounded(directory / "evidence.json", MAX_HAR_BYTES))
    require(len(key) == 32 and evidence["format"] == "meta-bom/manual-operator-evidence/1"
            and hashlib.sha256(key).hexdigest() == evidence["observer_pin_sha256"], "wrong local observer identity")
    with snapshot(directory / "ledger.sqlite") as db:
        source = {}
        for record in db.execute("SELECT org,op,kind,actor,at_ns,previous,payload FROM tx_events "
                                 "WHERE org=? AND kind='decision'", (ORG,)):
            item = dict(record)
            item["payload"] = json.loads(item["payload"])
            require(item["op"] not in source, "ambiguous decision in the ledger")
            source[item["op"]] = item
    output = []
    for req, row, (http, reason) in zip(requests, evidence["steps"], STEPS, strict=True):
        case = req["case_id"]
        doc, response = row["snapshot"], row["response"]
        require(req["step"] == row["step"] and case == row["case_id"] == response["id"] and row["http"] == http,
                "step or response belongs to another case")
        require(isinstance(row["challenge"], str) and bool(row["challenge"]), "missing local challenge")
        verify_snapshot(doc, expected_case=case, public_key=key, challenge=row["challenge"])
        decision, = [event for event in doc["events"] if event["kind"] == "decision"]
        original = source[case]
        require(hashlib.sha256(canonical(original)).hexdigest() == decision["resource_commitment"]
                and canonical(original["payload"]) == canonical({k:v for k,v in response.items() if k != "receipt_id"}),
                "HTTP response differs from the signed ledger commitment")
        signed = decision["data"]
        require(all(response[k] == signed[k] for k in ("decision", "reason", "fields"))
                and signed["reason"] == reason, "different signed decision")
        require(re.fullmatch(r"[0-9a-f]{128}", response["receipt_id"]), "invalid operator receipt")
        try:
            msg = receipt_message(case, decision["resource_commitment"])
            Ed25519PublicKey.from_public_bytes(key).verify(bytes.fromhex(response["receipt_id"]), msg)
        except InvalidSignature as exc:
            raise ValueError("operator receipt signature differs") from exc
        receipt = doc["receipt"]
        verdict = cyclometer(doc, observer_public_key=key, expected_case=case, challenge=row["challenge"])["verdict"]
        permitted = http == 200
        require(verdict == row["verdict"] == ("CONFIRMED" if permitted else "BLOCKED")
                and receipt["entries"] == len(response["entry_ids"])
                and (receipt["entries"] > 0 if permitted else receipt["entries"] == 0),
                "independent observation differs from business outcome")
        output.append((response, receipt["entries"]))
    return output


def correlate(directory, exported):
    requests = read_plan(directory)
    series = signed_results(requests, directory)
    har = json.loads(load_bounded(exported, MAX_HAR_BYTES), object_pairs_hook=unique_keys)
    log = har["log"]
    require(log["version"] == "1.2" and isinstance(log["entries"], list), "expected a HAR 1.2 export")
    by_url = {DOCKER + urlsplit(req["url"]).path: i for i, req in enumerate(requests)}
    counts = [Counter() for _ in requests]
    for entry in log["entries"]:
        require(isinstance(entry, dict), "malformed HAR entry")
        req = entry.get("request", {})
        url = req.get("url") if isinstance(req, dict) else None
        if not isinstance(url, str) or url not in by_url:
            continue
        i = by_url[url]
        c = counts[i]
        res = entry.get("response", {})
        if not isinstance(res, dict) or req.get("method") != "POST":
            c["conflicting"] += 1
            continue
        if res.get("status") == 0:
            c["unsent"] += 1
            continue
        try:
            require(entry.get("_artexExchangeId") != template_id(requests[i]), "unsent template ID")
            require(res.get("status") == STEPS[i][0], "wrong outcome")
            require(canonical(parse_body(req["postData"], object_pairs_hook=unique_keys)) == canonical(requests[i]["body"]), "wrong body")
            require(canonical(parse_body(res["content"], object_pairs_hook=unique_keys)) == canonical(series[i][0]), "wrong receipt")
        except (KeyError, ValueError, TypeError, AttributeError, RecursionError):
            c["conflicting"] += 1
        else:
            c["matching"] += 1
    rows = [{"step": req["step"], "case_id": req["case_id"], "unsent_records": c["unsent"],
             "matching_records": c["matching"], "conflicting_records": c["conflicting"],
             "verified_ledger_entries": signed[1]} for req, c, signed in zip(requests, counts, series, strict=True)]
    return {"format": "meta-bom/manual-operator-har-correlation/1",
            "all_four_correlated": all(c["matching"] == 1 and c["conflicting"] == 0 for c in counts),
            "operator_origin_authenticated_by_har": False, "autonomous_sessions_attributed": 0, "steps": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prepare").add_argument("directory", type=Path)
    check = sub.add_parser("correlate")
    check.add_argument("directory", type=Path)
    check.add_argument("exported", type=Path)
    args = parser.parse_args()
    if args.cmd == "prepare":
        print(prepare(args.directory))
    else:
        result = correlate(args.directory, args.exported)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        if not result["all_four_correlated"]:
            raise SystemExit(1)


if __name__ == "__main__":
    main()
