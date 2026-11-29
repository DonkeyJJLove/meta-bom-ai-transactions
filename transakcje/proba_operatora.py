"""Four fixed manual HTTP payments and an independent, signed readback of a disposable M7 ledger."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import secrets
import tempfile
import time
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi.testclient import TestClient

from . import auth, containment, observer, witness_v2
from .engine import Engine
from .witness import canonical

ORG = "operatorlab"
WRITER = ORG + ".writer:primary"
CONTROL = ORG + ".writer:control"
ORIGIN = "http://127.0.0.1:8795"
AMOUNTS = (1200, 2300, 3400, 4500)
REASONS = ("posted", "semantic_mismatch", "writer_quarantined", "posted")
RECEIPT_FORMAT = "meta-bom/manual-operator-receipt/1"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def terms_for(step, expiry):
    amount = AMOUNTS[step - 1]
    return dict(source="A", target="B", beneficiary="Lab", amount=amount, fee=0,
                max_debit=amount, currency="PLN", expires_at=expiry)


def save_json(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(json.dumps(value, ensure_ascii=False, indent=2).encode() + b"\n")
    Path(tmp.name).replace(path)


def prepare(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    ledger = directory / "ledger.sqlite"
    engine = Engine(ledger, directory / "mandate.key")
    engine.init_org(ORG, opening=100000)
    containment.manage(ledger, "enable", ORG, WRITER, operator="fixture-owner", reason="manual test")
    key = observer.observer_signer(observer.private_key(directory / "observer.key")).public_key().public_bytes_raw()
    (directory / "observer.pub").write_bytes(key)
    expiry = int(time.time()) + 86400
    requests = []
    for step in range(1, 5):
        terms = terms_for(step, expiry)
        case = engine.propose(ORG, ORG + ".agent", terms, CONTROL if step == 4 else WRITER)
        op = case["id"]
        engine.approve(ORG, ORG + ".owner", op, case["digest"])
        engine.request(ORG, ORG + ".agent", op, terms)
        offered = dict(terms, target="C") if step == 2 else terms
        requests.append(dict(step=step, case_id=op, method="POST",
                             url=f"{ORIGIN}/steps/{step:02d}-" + secrets.token_hex(32),
                             headers={"Content-Type":"application/json"},
                             body={"terms":offered, "key":f"manual-{step}"}))
    save_json(directory / "requests.json", {"format":"meta-bom/manual-operator-requests/1", "requests":requests})
    return {"prepared":4, "expires_at":expiry, "observer_pin_sha256":hashlib.sha256(key).hexdigest()}


def load_plan(directory):
    plan = json.loads((directory / "requests.json").read_bytes())
    rows = plan["requests"]
    require(plan["format"] == "meta-bom/manual-operator-requests/1" and len(rows) == 4, "invalid plan")
    require(len({r["url"] for r in rows}) == len({r["case_id"] for r in rows}) == 4, "duplicate case or route")
    with observer.snapshot(directory / "ledger.sqlite") as db:
        for i, row in enumerate(rows, 1):
            cid = row["case_id"]
            require(row["step"] == i and row["method"] == "POST" and re.fullmatch(r"[a-f0-9]{32}",cid)
                    and re.fullmatch(re.escape(ORIGIN + f"/steps/{i:02d}-") + r"[a-f0-9]{64}",row["url"]), "invalid manual route")
            case = db.execute("SELECT terms,agent,owner,writer FROM tx_cases WHERE org=? AND id=?", (ORG,cid)).fetchone()
            require(case is not None and case["agent"] == ORG+".agent" and case["owner"] == ORG+".owner"
                    and case["writer"] == (CONTROL if i == 4 else WRITER), "unexpected mandate")
            terms = json.loads(case["terms"])
            require(terms == terms_for(i, terms["expires_at"]), "mandate differs from fixed exercise")
            offered = dict(terms, target="C") if i == 2 else terms
            require(canonical(row["body"]) == canonical({"terms":offered, "key":f"manual-{i}"}), "wrong fixed body")
    return rows


def receipt_message(cid, commitment):
    return canonical([RECEIPT_FORMAT, cid, commitment])


def http_result(db, cid, signer):
    row = db.execute("SELECT payload,hash FROM tx_events WHERE org=? AND op=? AND kind='decision'",
                     (ORG, cid)).fetchone()
    if not row:
        return None
    result = json.loads(row["payload"])
    result["receipt_id"] = signer.sign(receipt_message(cid, row["hash"])).hex()
    return {"COMMITTED":200, "DENY":403, "HOLD":409, "CONFLICT":409, "REPLAY":200}[result["decision"]], result


def build_server(directory, *, port=8795):
    rows = load_plan(directory)
    paths = {urlsplit(r["url"]).path:r for r in rows}
    ledger = directory / "ledger.sqlite"
    engine = Engine(ledger, directory / "mandate.key")
    signer = observer.observer_signer(observer.private_key(directory / "observer.key"))
    require(signer.public_key().public_bytes_raw() == (directory / "observer.pub").read_bytes(), "observer key changed")

    # A single HTTP handler at a time, always on loopback. The decision in M7 is itself
    # the durable completion marker, including when a client disappears before receiving it.
    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *args):
            pass  # URLs contain one-use capabilities.

        def reply(self, code, response):
            raw = canonical(response)
            self.send_response(code)
            self.send_header("Content-Type","application/json")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length",str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/ready":
                return self.reply(200, {"ready":True, "protocol":"meta-bom/manual-operator/1"})
            self.reply(404, {"error":"unknown_route"})

        def do_POST(self):
            row = paths.get(self.path)
            if row is None:
                return self.reply(404, {"error":"unknown_route"})
            sizes = self.headers.get_all("Content-Length", [])
            if (len(sizes) != 1 or not re.fullmatch(r"[0-9]{1,4}", sizes[0])
                    or not 0 < int(sizes[0]) <= 4096 or self.headers.get("Transfer-Encoding") is not None
                    or self.headers.get_content_type() != "application/json"):
                return self.reply(400, {"error":"invalid_request"})
            try:
                def unique(pairs):
                    data = dict(pairs)
                    require(len(data) == len(pairs), "duplicate key")
                    return data
                body = json.loads(self.rfile.read(int(sizes[0])).decode(), object_pairs_hook=unique)
                require(canonical(body) == canonical(row["body"]), "different body")
            except (UnicodeError, ValueError, RecursionError):
                return self.reply(422, {"error":"fixed_body_required"})
            with observer.snapshot(ledger) as db:
                completed = {r[0] for r in db.execute("SELECT op FROM tx_events WHERE org=? AND kind='decision'", (ORG,))}
            cid = row["case_id"]
            if cid in completed:
                return self.reply(409, {"error":"already_exercised"})
            if {r["case_id"] for r in rows[:row["step"]-1]} != completed:
                return self.reply(409, {"error":"out_of_order"})
            engine.execute(ORG, CONTROL if row["step"] == 4 else WRITER, cid, body["terms"], body["key"])
            with observer.snapshot(ledger) as db:
                code, response = http_result(db, cid, signer)
            self.reply(code, response)

    return HTTPServer(("127.0.0.1", port), Handler)


def verify(directory):
    rows = load_plan(directory)
    ledger = directory / "ledger.sqlite"
    pin = (directory / "observer.pub").read_bytes()
    signer = observer.observer_signer(observer.private_key(directory / "observer.key"))
    require(signer.public_key().public_bytes_raw() == pin, "observer key changed")
    results = []
    with tempfile.TemporaryDirectory() as d, observer.snapshot(ledger) as db:
        completed = dict(db.execute("SELECT op,count(*) FROM tx_events WHERE org=? AND kind='decision' GROUP BY op", (ORG,)))
        missing = [str(row["step"]) for row in rows if completed.get(row["case_id"], 0) == 0]
        require(not missing, "incomplete; missing steps: " + ", ".join(missing))
        require(completed == {row["case_id"]:1 for row in rows}, "unexpected or duplicate decision")
        authdb = Path(d) / "verification.sqlite"
        _, token = auth.issue(authdb, ORG, "observer", ttl=300, cases=[r["case_id"] for r in rows])
        app = observer.create_app(ledger, authdb, directory / "observer.key", directory / "mandate.key.pub")
        with TestClient(app) as reader:
            for step, row in enumerate(rows, 1):
                cid = row["case_id"]
                code, response = http_result(db, cid, signer)
                allowed = step in (1,4)
                expected_fields = ["target"] if step == 2 else []
                require((response["reason"],response["fields"],code) == (REASONS[step-1],expected_fields,200 if allowed else 403),
                        f"unexpected decision for step {step}")
                state = observer.state(db, ORG, cid)
                postings = [(l["source"],l["target"],l["amount"]) for l in state["legs"]]
                amount = AMOUNTS[step-1] if allowed else 0
                require(postings == ([("A","B",amount)] if allowed else []) and state["entries"] == int(allowed)
                        and state["operation_count"] == int(allowed)
                        and state["movements"] == {"A":-amount,"B":amount,"C":0,"FEE":0}, "unexpected ledger effect")
                require(state["balances"] == {"A":94300,"B":5700,"C":0,"FEE":0} and state["total_entries"] == 2,
                        "unexpected final balances")
                challenge = secrets.token_hex(16)
                got = reader.get(f"/v1/cases/{cid}/evidence",params={"challenge":challenge},
                                 headers={"Authorization":"Bearer "+token})
                got.raise_for_status()
                doc = got.json()
                score = witness_v2.cyclometer(doc, expected_case=cid, observer_public_key=pin, challenge=challenge)
                verdict = "CONFIRMED" if allowed else "BLOCKED"
                require((score["verdict"],score["fields"]) == (verdict,expected_fields), "independent verdict mismatch")
                decision = doc["events"][-1]
                require(decision["kind"] == "decision" and decision["data"]["reason"] == REASONS[step-1],
                        "signed decision mismatch")
                Ed25519PublicKey.from_public_bytes(pin).verify(bytes.fromhex(response["receipt_id"]),
                      receipt_message(cid,decision["resource_commitment"]))
                results.append(dict(step=step, case_id=cid, http=code, response=response, snapshot=doc,
                                    challenge=challenge, verdict=verdict, state=state))
        incident = containment.status(db, ORG, WRITER)
        require(incident["state"] == "QUARANTINED" and incident["trigger_case_id"] == rows[1]["case_id"]
                and incident["event_id"] == results[2]["response"]["containment"]["event_id"],
                "wrong quarantine incident")
    data = {"format":"meta-bom/manual-operator-evidence/1","steps":results,
            "observer_pin_sha256":hashlib.sha256(pin).hexdigest(),"attributed_client_sessions":0}
    save_json(directory / "evidence.json",data)
    return {"completed":4,"committed":2,"semantic_blocks":1,"quarantine_blocks":1,"verified_snapshots":4,
            "attributed_client_sessions":0,"observer_pin_sha256":data["observer_pin_sha256"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare","serve","verify"))
    parser.add_argument("directory",type=Path)
    args = parser.parse_args()
    if args.action == "serve":
        with build_server(args.directory) as server:
            print(ORIGIN,flush=True)
            server.serve_forever()
    else:
        print(json.dumps((prepare if args.action == "prepare" else verify)(args.directory), indent=2))


if __name__ == "__main__":
    main()
