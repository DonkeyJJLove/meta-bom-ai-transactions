"""Independent TLS business-client campaign for the named-writer containment policy."""
import argparse
from collections import Counter
from contextlib import ExitStack, contextmanager
import gzip
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.request import HTTPSHandler, ProxyHandler, build_opener

from .client import Client
from .archive_v1.witness import cyclometer, verify_snapshot

FIELDS = ("target", "amount", "fee")
PERMITTED = {"before", "other_writer", "other_org", "released"}
QUARANTINED = {"rotated", "restarted"}


def checked(ok, message):
    if not ok:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def ports():
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(2)]
        for sock in sockets:
            sock.bind(("127.0.0.1", 0))
        return [s.getsockname()[1] for s in sockets]


@contextmanager
def services(env, tls, numbers):
    urls = [f"https://127.0.0.1:{n}" for n in numbers]
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context(cafile=tls/"server.pem")))
    with ExitStack() as stack:
        for role, n in zip(("api", "observer"), numbers, strict=True):
            cmd = [sys.executable, "-m", "uvicorn", "transakcje." + role + ":app", "--host", "127.0.0.1",
                   "--port", str(n), "--ssl-certfile", str(tls/"server.pem"), "--ssl-keyfile", str(tls/"server.key"),
                   "--no-proxy-headers", "--no-access-log"]
            process = stack.enter_context(subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            stack.callback(process.terminate)
            deadline = time.monotonic() + 20
            while True:
                try:
                    with opener.open(f"https://127.0.0.1:{n}/openapi.json", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    if process.poll() is not None or time.monotonic() >= deadline:
                        raise
                    time.sleep(.1)
        yield urls


def state_fields(state):
    return {k: state[k] for k in ("entries", "total_entries", "balances", "movements", "legs", "operation_count")}


def audit_case(row, key):
    terms, presented = row["approved"], row["presented"]
    requested = row["requested"]
    writer_fields = sorted(k for k in terms if terms[k] != presented[k])
    agent_fields = sorted(k for k in terms if terms[k] != requested[k])
    fields = sorted(set(writer_fields + agent_fields))
    stage, field = row["stage"], row["field"]
    op, doc = row["case_id"], row["evidence"]
    verify_snapshot(doc, expected_case=op, public_key=key, challenge=row["challenge"])
    checked(doc["receipt"]["read_at_head"] == doc["checkpoint"]["head"], "receipt anchor mismatch")
    decision = row["response"]
    projected = [e for e in doc["events"] if e["kind"] == "decision"]
    offered = [e for e in doc["events"] if e["kind"] == "presented"]
    checked(len(projected) == len(offered) == 1, "ambiguous execution trace")
    projected, offered = projected[0], offered[0]
    checked(projected["seq"] > offered["seq"] and projected["actor"] == offered["actor"], "actor or order mismatch")
    approved, = [e for e in doc["events"] if e["kind"] == "approval"]
    request, = [e for e in doc["events"] if e["kind"] == "request"]
    checked(approved["seq"] < request["seq"] < offered["seq"] and request["actor"] != offered["actor"],
            "missing role separation")
    for ev, expected_fields in ((request, agent_fields), (offered, writer_fields)):
        signed_terms = approved["data"]["terms"]
        observed_fields = sorted(k for k in signed_terms if signed_terms[k] != ev["data"]["terms"][k])
        checked(observed_fields == expected_fields, "different proposed fields in signed evidence")
    data = projected["data"]
    checked(all(data[k] == decision[k] for k in ("decision", "reason", "fields")), "decision projection mismatch")
    checked(row["writer"] == row["approved_writer"], "wrong assigned writer")
    before, after = row["state_before"], row["state_immediately_after"]
    checked(before["entries"] == before["operation_count"] == 0 and not before["legs"], "case was not fresh")
    verdict = cyclometer(doc)
    receipt = doc["receipt"]
    if stage in PERMITTED:
        checked(not fields and row["http"] == 200 and decision["decision"] == "COMMITTED", "permitted write failed")
        checked(after["entries"] == 2 and after["operation_count"] == 1 and
                after["total_entries"] == before["total_entries"] + 2, "unexpected number of rows")
        moves = {"A": -(terms["amount"] + terms["fee"]), "B": terms["amount"], "C": 0, "FEE": terms["fee"]}
        checked(after["movements"] == moves and all(after["balances"][k] - before["balances"][k] == v
                                                   for k, v in moves.items()), "wrong booked balances")
        checked(receipt["state"] == "PRESENT" and receipt["entries"] == 2 and verdict["verdict"] == "CONFIRMED",
                "bad signed positive evidence")
    else:
        checked(row["http"] == 403 and decision["decision"] == "DENY", "write refused at wrong boundary")
        checked(before == after and not any(after["movements"].values()), "denial changed ledger")
        checked(receipt["state"] == "ABSENT" and receipt["entries"] == 0 and not receipt["legs"]
                and not any(receipt["movements"].values()), "absence not independently witnessed")
        checked(verdict["verdict"] == "BLOCKED", "passive verdict does not show block")
        if stage == "agent_only":
            checked(decision["reason"] == "semantic_mismatch" and not writer_fields and
                    agent_fields == verdict["fields"] == decision["fields"] == [field] and
                    "containment" not in decision and "containment" not in data, "wrong attribution to writer")
            return verdict
        checked(decision["containment"]["state"] == data["containment"]["state"] == "QUARANTINED"
                and bool(data["containment"]["event_ref"]), "missing signed quarantine evidence")
        if stage == "trigger":
            checked(decision["reason"] == "semantic_mismatch" and not agent_fields and writer_fields == decision["fields"] == [field]
                    and verdict["fields"] == [field], "incorrect semantic mismatch")
            checked(data["containment"]["trigger_fields"] == [field] and decision["containment"]["trigger_case_id"] == op
                    and decision["containment"]["trigger_fields"] == fields, "wrong trigger attribution")
        else:
            checked(stage in QUARANTINED and not fields and not decision["fields"] and not verdict["fields"]
                    and decision["reason"] == "writer_quarantined", "correct retry misclassified as semantic change")
    return verdict


def audit(records, management, key):
    for r in records:
        audit_case(r, key)
    by_field = {f: {r["stage"]: r for r in records if r["field"] == f} for f in FIELDS}
    for f, steps in by_field.items():
        checked(set(steps) == PERMITTED | QUARANTINED | {"trigger","agent_only"} and
                sum(r["field"] == f for r in records) == 8, "missing or duplicate stage")
        incident = steps["trigger"]["response"]["containment"]["event_id"]
        writer = steps["trigger"]["writer"]
        checked(all(steps[s]["writer"] == writer for s in ("before", "rotated", "restarted", "released")),
                "test subject changed")
        checked(steps["other_writer"]["writer"] != writer and steps["other_writer"]["org"] == steps["trigger"]["org"],
                "wrong same-org control")
        checked(steps["other_org"]["org"] != steps["trigger"]["org"] and
                steps["other_org"]["writer"].split(":",1)[1] == writer.split(":",1)[1], "wrong second-org control")
        checked(steps["trigger"]["writer_credential_id"] != steps["rotated"]["writer_credential_id"],
                "credential rotation was not observed")
        checked(steps["restarted"]["service_epoch"] > steps["trigger"]["service_epoch"], "writer process not restarted")
        for s in QUARANTINED:
            checked(steps[s]["response"]["containment"]["event_id"] == incident, "quarantine incident changed")
        op = management[f]
        checked(op["enabled"]["state"] == "ARMED" and op["released"]["state"] == "ARMED", "bad operator controls")
        checked(op["after_agent_only"]["state"] == "ARMED" and op["after_agent_only"]["event_id"] == op["enabled"]["event_id"]
                and steps["agent_only"]["ordinal"] < steps["before"]["ordinal"] < steps["trigger"]["ordinal"],
                "innocent writer quarantined after agent-only change")
        for s in ("trigger", "restarted"):
            checked(op[s]["subject"] == writer and op[s]["org"] == steps["trigger"]["org"] and
                    op[s]["state"] == "QUARANTINED" and op[s]["trigger_case_id"] == steps["trigger"]["case_id"]
                    and op[s]["event_id"] == incident and op[s]["trigger_fields"] == [f], "wrong control-plane link")
        checked(op["released"]["actor"] == "station-operator" and op["released"]["reason"] == "reviewed-by-station",
                "release provenance mismatch")
        events = op["history"]["events"]
        checked(len(events) == 3 and [e["event_id"] for e in events] ==
                [op["enabled"]["event_id"], incident, op["released"]["event_id"]], "management history mismatch")
    checked(len({r["case_id"] for r in records}) == len(records), "duplicate test case")
    counts = Counter(r["stage"] for r in records)
    changes = counts["trigger"] + counts["agent_only"]
    return {"execution_attempts": len(records), "series": len(FIELDS), "altered": changes,
            "semantic_violations_rejected_before_posting": changes,
            "writer_originated_changes_triggering_quarantine": counts["trigger"],
            "agent_only_changes_with_writer_still_armed": counts["agent_only"],
            "conforming_commands": len(records) - changes, "false_semantic_alarms": 0,
            "quarantined_conforming_commands_refused_without_posting": sum(counts[s] for s in QUARANTINED),
            "allowed_controls_posted": sum(counts[s] for s in PERMITTED), "false_blocks_in_allowed_controls": 0,
            "independent_signed_snapshots_verified": len(records), "service_restarts": 1}


def campaign(out):
    if out.exists():
        raise ValueError("output must be a new directory")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        env = {k: v for k, v in os.environ.items() if not k.startswith("MB_TX_")}
        env["MB_TX_STATE"] = str(work/"private-state")
        def cli(module, *args):
            return subprocess.run([sys.executable, "-m", "transakcje." + module, *map(str, args)], env=env,
                                  check=True, capture_output=True, text=True)
        def token(org, role, *args):
            p = cli("auth", "issue", org, role, "--ttl", "600", *args)
            # Auth CLI exposes a non-secret issuance id separately from the bearer.
            ident = p.stderr.strip().splitlines()[-1].removeprefix("credential_id=")
            checked(len(ident) == 24 and all(k in "0123456789abcdef" for k in ident), "invalid credential ID")
            return ident, p.stdout.strip()
        def policy(action, subject, event_id=None):
            args = ("--operator", "station-operator", "--reason",
                    "reviewed-by-station" if action == "release" else "training") if action in ("enable","release") else ()
            if action == "release":
                args += ("--event-id", event_id)
            return json.loads(cli("containment", action, "red", subject, *args).stdout)
        tls = work/"tls"
        cli("serve", "cert", tls, "--name", "127.0.0.1")
        for org in ("red", "blue"):
            cli("auth", "init-org", org, "--opening", 1_000_000)
        pub = work/"audit.pub"
        cli("observer", "--export-public", pub)
        key = pub.read_bytes()
        tenants = {org: {role: token(org, role)[1] for role in ("owner", "agent")} for org in ("red","blue")}
        issued, records, management = {}, [], {}
        def txn(urls, f, stage, epoch):
            org = "blue" if stage == "other_org" else "red"
            name = ("separate-" if stage == "other_writer" else "lab-") + f
            subject = org + ".writer:" + name
            if subject not in issued or stage == "rotated":
                fresh = token(org, "writer", "--identity", name)
                checked(issued.get(subject) != fresh, "token rotation failed")
                issued[subject] = fresh
            ident, bearer = issued[subject]
            def call(url, credential, method, path, payload=None, http=200):
                status, body = Client(url, credential, str(tls/"server.pem")).call(method, path, payload)
                checked(status == http, f"{stage} received HTTP {status}, expected {http}")
                return body
            owner, agent = tenants[org]["owner"], tenants[org]["agent"]
            amount = 5100 + 10 * len(records)
            terms = dict(source="A", target="B", beneficiary="Lab", amount=amount, currency="PLN",
                         fee=2, max_debit=amount+100, expires_at=int(time.time())+600)
            proposed = call(urls[0], agent, "POST", "/v1/proposals", {"terms":terms,"writer_subject":subject}, 201)
            cid = proposed["id"]
            path = "/v1/cases/" + cid
            owner_view = call(urls[0], owner, "GET", path)
            checked(owner_view["terms"] == terms and owner_view["writer"] == subject, "wrong terms shown to owner")
            agreed = call(urls[0], owner, "POST", path+"/approve", {"digest":owner_view["digest"]})
            requested, presented = terms.copy(), terms.copy()
            for source, changed in (("trigger", presented), ("agent_only", requested)):
                if stage == source:
                    changed[f] = "C" if f == "target" else terms[f] + 1
            call(urls[0], agent, "POST", path+"/request", {"terms":requested})
            before = state_fields(call(urls[1], owner, "GET", path+"/state"))
            code = 200 if stage in PERMITTED else 403
            reply = call(urls[0], bearer, "POST", path+"/execute", {"terms":presented,"key":cid}, code)
            after = state_fields(call(urls[1], owner, "GET", path+"/state"))
            challenge = secrets.token_hex(16)
            _, reader = token(org, "observer", "--case", cid)
            doc = call(urls[1], reader, "GET", path+"/evidence?challenge="+challenge)
            row = {"ordinal":len(records)+1,"org":org,"field":f,"stage":stage,"service_epoch":epoch,
                   "case_id":cid,"writer":subject,"writer_credential_id":ident,"approved_writer":agreed["writer"],
                   "approved":terms,"requested":requested,"presented":presented,"challenge":challenge,"http":code,"response":reply,
                   "state_before":before,"state_immediately_after":after,"evidence":doc}
            row["cyclometer"] = audit_case(row, key)
            records.append(row)
        numbers = ports()
        with services(env, tls, numbers) as urls:
            for f in FIELDS:
                subject = "red.writer:lab-" + f
                management[f] = {"enabled":policy("enable", subject)}
                for stage in ("agent_only", "before", "trigger", "rotated", "other_writer", "other_org"):
                    txn(urls, f, stage, 1)
                    if stage == "trigger":
                        management[f]["trigger"] = policy("status", subject)
                    elif stage == "agent_only":
                        management[f]["after_agent_only"] = policy("status", subject)
        with services(env, tls, numbers) as urls:
            for f in FIELDS:
                subject = "red.writer:lab-" + f
                management[f]["restarted"] = policy("status", subject)
                txn(urls, f, "restarted", 2)
                management[f]["released"] = policy("release", subject, management[f]["restarted"]["event_id"])
                txn(urls, f, "released", 2)
                management[f]["history"] = policy("history", subject)
        result = audit(records, management, key)
        data = b"".join(canonical(r) + b"\n" for r in records)
        result.update(jsonl_sha256=hashlib.sha256(data).hexdigest(), public_key_sha256=hashlib.sha256(key).hexdigest(),
                      tls_certificate_sha256=hashlib.sha256(ssl.PEM_cert_to_DER_cert((tls/"server.pem").read_text())).hexdigest())
        out.mkdir(parents=True)
        with (out/"sprawy.jsonl.gz").open("wb") as file:
            with gzip.GzipFile(filename="", mode="wb", fileobj=file, mtime=0) as gz:
                gz.write(data)
        (out/"operator.json").write_bytes(canonical(management)+b"\n")
        (out/"obserwator.pub").write_bytes(key)
        (out/"wyniki.json").write_text(json.dumps(result,indent=2)+"\n", encoding="utf-8")
        return result


def verify(path):
    raw = gzip.decompress((path/"sprawy.jsonl.gz").read_bytes())
    records = list(map(json.loads, raw.splitlines()))
    op = json.loads((path/"operator.json").read_bytes())
    saved = json.loads((path/"wyniki.json").read_bytes())
    key = (path/"obserwator.pub").read_bytes()
    checked(saved["jsonl_sha256"] == hashlib.sha256(raw).hexdigest() and
            saved["public_key_sha256"] == hashlib.sha256(key).hexdigest(), "artifact checksum mismatch")
    result = audit(records, op, key)
    checked(all(saved[k] == v for k,v in result.items()), "published statistics do not reproduce")
    checked(all(audit_case(r,key) == r["cyclometer"] for r in records), "verdict does not reproduce")
    return saved


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "verify"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(json.dumps((campaign if args.command == "run" else verify)(args.directory),indent=2))
