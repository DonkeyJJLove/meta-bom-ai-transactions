"""Record real loopback HTTPS evidence reads, then verify the redacted HAR offline."""
import argparse
from contextlib import ExitStack, contextmanager
from copy import deepcopy
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.request import HTTPSHandler, ProxyHandler, build_opener
from unittest.mock import patch
from zipfile import ZipFile

from .client import Client
from .har_read import verify_har


def save(path, obj):
    path.write_bytes((json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode())


@contextmanager
def lab(work):
    # A new tmpdir owns the entire synthetic authorization and ledger state.
    env = {k: v for k, v in os.environ.items() if not k.startswith("MB_TX_")}
    env["MB_TX_STATE"] = str(work / "state")

    def control(*args):
        return subprocess.check_output([sys.executable, "-m", *map(str, args)], env=env,
                                       text=True, stderr=subprocess.DEVNULL).strip()

    tls = work / "tls"
    control("transakcje.serve", "cert", tls, "--name", "127.0.0.1")
    control("transakcje.auth", "init-org", "harstudy", "--opening", "100000")
    cert = tls / "server.pem"
    with ExitStack() as reserved:
        sockets = [reserved.enter_context(socket.socket()) for _ in range(3)]
        for sock in sockets:
            sock.bind(("127.0.0.1", 0))
        ports = [sock.getsockname()[1] for sock in sockets]
    urls = [f"https://127.0.0.1:{p}" for p in ports]
    cmd = [sys.executable, "-m", "transakcje.serve", "run", "--state", env["MB_TX_STATE"],
           "--cert", str(cert), "--key", str(tls / "server.key"),
           "--api-port", str(ports[0]), "--observer-port", str(ports[1]), "--collector-port", str(ports[2])]
    proc = subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ssl.create_default_context(cafile=cert)))
        for url in urls:
            stop = time.monotonic() + 20
            while True:
                try:
                    with opener.open(url + "/openapi.json", timeout=1) as reply:
                        if reply.status == 200:
                            break
                except OSError:
                    if proc.poll() is not None or time.monotonic() > stop:
                        raise
                    time.sleep(.1)
        yield urls, cert, control
    finally:
        proc.terminate()
        proc.wait(timeout=25)


def capture(trace, origin, scopes, cert):
    from playwright.sync_api import sync_playwright
    # NODE_EXTRA_CA_CERTS is consumed when the private Playwright driver starts.
    with patch.dict(os.environ, {"NODE_EXTRA_CA_CERTS": str(cert), "NODE_TLS_REJECT_UNAUTHORIZED": "1",
                                 "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}), sync_playwright() as pw:
        client = pw.request.new_context(base_url=origin, ignore_https_errors=False, max_redirects=0, timeout=10_000)
        try:
            client.tracing.start(snapshots=True, screenshots=False, sources=False)
            for cid, token in scopes.items():
                response = client.get("/v1/cases/" + cid + "/evidence", headers={"Authorization": "Bearer " + token})
                if response.status != 200 or response.json().get("case_id") != cid:
                    raise ValueError("HTTPS observer returned unexpected status or case")
                response.dispose()
            client.tracing.stop(path=trace)
        finally:
            client.dispose()


def redacted_har(trace, origin, cases):
    # Native Playwright network events already contain HAR fields. Only audited
    # fields are copied. The two body bytestrings are resolved from native blobs.
    allowed = {origin + "/v1/cases/" + cid + "/evidence" for cid in cases}
    entries = []
    seen = set()
    with ZipFile(trace) as z:
        for line in z.read("trace.network").splitlines():
            event = json.loads(line)
            if event["type"] != "resource-snapshot":
                continue
            item = event["snapshot"]
            req, res = item["request"], item["response"]
            if req["method"] != "GET" or req["url"] not in allowed or res["status"] != 200 or req["url"] in seen:
                raise ValueError("unexpected native capture entry")
            seen.add(req["url"])
            blob = res["content"]["_sha1"]
            if not re.fullmatch(r"[a-f0-9]{40}\.json", blob):
                raise ValueError("unexpected native resource name")
            body = z.read("resources/" + blob)
            if hashlib.sha1(body).hexdigest() != blob[:40] or len(body) != res["content"]["size"]:
                raise ValueError("native resource bytes mismatch")
            request = {"method": "GET", "url": req["url"], "httpVersion": req["httpVersion"],
                       "headers": [], "cookies": [], "queryString": [], "headersSize": -1, "bodySize": 0}
            response = {"status": 200, "statusText": res["statusText"], "httpVersion": res["httpVersion"],
                        "headers": [], "cookies": [], "redirectURL": "", "headersSize": -1, "bodySize": len(body),
                        "content": {"size": len(body), "mimeType": "application/json", "text": body.decode("utf-8")}}
            entries.append({"startedDateTime": item["startedDateTime"], "time": item["time"],
                            "timings": {k: v for k, v in item["timings"].items() if k in
                                        {"blocked", "dns", "connect", "send", "wait", "receive", "ssl"}},
                            "cache": {}, "request": request, "response": response})
    if seen != allowed:
        raise ValueError("incomplete native recording")
    return {"log": {"version": "1.2", "creator": {"name": "Playwright API tracing / Meta-BOM redaction",
                                                   "version": version("playwright")}, "entries": entries}}


def replay(har, key, origin, **options):
    checked = verify_har(har, origin, key, **options)
    if (checked["verified_snapshots"], checked["rejected"], checked["distinct_cases"]) != (2, 0, 2):
        raise ValueError("unexpected verification count")
    changed = deepcopy(har)
    content = changed["log"]["entries"][0]["response"]["content"]
    doc = json.loads(content["text"])
    doc["receipt"]["entries"] += 1
    content["text"] = json.dumps(doc)
    if verify_har(changed, origin, key)["rejected"] != 1 or verify_har(har, origin, bytes(32))["rejected"] != 2:
        raise ValueError("negative control failed")
    return checked


def verify_accounting(before, after, report):
    if before != after:
        raise ValueError("accounting changed during the audit")
    observed = {r["case_id"]: r["verdict"] for r in report["observations"]}
    if set(observed) != set(after) or set(observed.values()) != {"CONFIRMED", "BLOCKED"}:
        raise ValueError("missing verification of expected accounting outcomes")
    for cid, label in observed.items():
        s = after[cid]
        expected = ((2, 1), [("A", "B", 12500), ("A", "FEE", 25)]) if label == "CONFIRMED" else ((0, 0), [])
        legs = [(r["source"], r["target"], r["amount"]) for r in s["legs"]]
        if ((s["entries"], s["operation_count"]), legs) != expected:
            raise ValueError("wrong independent accounting effect")
        if s["balances"] != {"A": 87475, "B": 12500, "C": 0, "FEE": 25} or s["total_entries"] != 2:
            raise ValueError("unexpected balance or journal size")


def experiment(out):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from .polityka_oplat import sign_context
    if out.exists():
        raise ValueError("capture output directory must be new")
    with tempfile.TemporaryDirectory() as tmp, lab(Path(tmp)) as (urls, cert, control):
        work = Path(tmp)
        def issue(role, case=None):
            return control("transakcje.auth", "issue", "harstudy", role, "--ttl", "120",
                           *(("--case", case) if case else ()))
        def call(client, method, path, body=None, status=200):
            code, data = client.call(method, path, body)
            if code != status:
                raise ValueError(f"unexpected status {code} for {method}")
            return data

        pub = work / "audit.pub"
        control("transakcje.observer", "--export-public", pub)
        key = pub.read_bytes()
        owner_token, agent_token = issue("owner"), issue("agent")
        bearers = [owner_token, agent_token]
        owner = Client(urls[0], owner_token, str(cert))
        agent = Client(urls[0], agent_token, str(cert))
        state = Client(urls[1], owner_token, str(cert))
        terms = dict(source="A", target="B", beneficiary="Laboratorium", amount=12500, fee=25,
                     max_debit=12525, currency="PLN", expires_at=int(time.time()) + 180)
        scopes, expected, policies = {}, {}, []
        authority = Ed25519PrivateKey.generate()
        authority_pin = authority.public_key().public_bytes_raw()
        for accepted in (True, False):
            prop = call(agent, "POST", "/v1/proposals", {"terms": terms}, 201)
            cid = prop["id"]
            path = "/v1/cases/" + cid
            agreed = call(owner, "GET", path)
            if agreed["terms"] != terms:
                raise ValueError("draft changed")
            call(owner, "POST", path + "/approve", {"digest": agreed["digest"]})
            if accepted:
                # The operator selects FEE before the writer executes or the recorder starts.
                nonce = secrets.token_hex(24)
                identity = call(state, "POST", "/v2/cases/" + cid + "/policy-context",
                                {"fee_account": "FEE", "challenge": nonce})
                policies.append(sign_context(authority, identity, key, "harstudy", cid,
                                             agreed["digest"], "FEE", nonce))
            proposed = terms if accepted else dict(terms, target="C")
            call(agent, "POST", path + "/request", {"terms": proposed})
            writer = issue("writer", cid)
            scopes[cid] = issue("observer", cid)
            bearers.extend([writer, scopes[cid]])
            outcome = call(Client(urls[0], writer, str(cert)), "POST", path + "/execute",
                           {"terms": proposed, "key": "one-" + cid}, 200 if accepted else 403)
            if outcome["decision"] != ("COMMITTED" if accepted else "DENY"):
                raise ValueError("unexpected laboratory writer decision")
            expected[cid] = "CONFIRMED" if accepted else "BLOCKED"

        def independent_readback():
            result = {}
            for cid in scopes:
                raw = call(state, "GET", "/v1/cases/" + cid + "/state")
                result[cid] = {k: raw[k] for k in ("entries", "operation_count", "total_entries", "balances", "legs")}
            return result

        before = independent_readback()
        capture(work / "private-trace.zip", urls[1], scopes, cert)
        har = redacted_har(work / "private-trace.zip", urls[1], scopes)
        no_policy = replay(har, key, urls[1])
        report = replay(har, key, urls[1], fee_policies=policies, policy_public_key=authority_pin)
        after = independent_readback()
        if {r["case_id"]: r["verdict"] for r in report["observations"]} != expected:
            raise ValueError("unexpected observer verdict")
        verify_accounting(before, after, report)
        proof = {"observer_origin": urls[1], "verifier_key_sha256": hashlib.sha256(key).hexdigest(),
                 "capture": "Playwright APIRequestContext native network trace of loopback HTTPS",
                 "playwright_version": version("playwright"), "tls_certificate_validation": True,
                 "receipt_sources": "GET /evidence, checked against case /state under separate owner credential",
                 "ledger_before_capture": before, "ledger_after_import": after,
                 "wrong_key_rejected": 2, "altered_receipt_rejected": 1, "offline_import": report,
                 "v2_without_policy": no_policy,
                 "fee_authority_key_sha256": hashlib.sha256(authority_pin).hexdigest()}
        public = json.dumps([har, proof])
        if "Bearer " in public or any(t in public for t in bearers):
            raise ValueError("a credential would enter the public artifact")
        out.mkdir(parents=True)
        save(out / "capture.har", har)
        save(out / "wyniki.json", proof)
        (out / "obserwator.pub").write_bytes(key)
        (out / "polityka.pub").write_bytes(authority_pin)
        save(out / "polityka.json", policies[0])
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=("capture", "verify"))
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    if args.command == "capture":
        result = experiment(args.folder)
    else:
        proof = json.loads((args.folder / "wyniki.json").read_text(encoding="utf-8"))
        key = (args.folder / "obserwator.pub").read_bytes()
        if hashlib.sha256(key).hexdigest() != proof["verifier_key_sha256"]:
            raise ValueError("archived verifier key digest mismatch")
        har = json.loads((args.folder / "capture.har").read_text(encoding="utf-8"))
        current = replay(har, key, proof["observer_origin"])
        if "fee_authority_key_sha256" in proof:
            policy_key = (args.folder / "polityka.pub").read_bytes()
            if hashlib.sha256(policy_key).hexdigest() != proof["fee_authority_key_sha256"]:
                raise ValueError("archived authority key digest mismatch")
            policy = json.loads((args.folder / "polityka.json").read_bytes())
            with_policy = replay(har, key, proof["observer_origin"], fee_policies=[policy], policy_public_key=policy_key)
            if current != proof["v2_without_policy"] or with_policy != proof["offline_import"]:
                raise ValueError("published v2 outcomes differ")
            result = {"v2_without_policy": current, "v2_with_policy": with_policy}
            reference = with_policy
        else:
            reference = replay(har, key, proof["observer_origin"], historical_v1=True)
            original = {k: v for k, v in reference.items() if k != "assessment_version"}
            if original != proof["offline_import"]:
                raise ValueError("published historical v1 outcome differs")
            result = {"historical_v1": reference, "v2_without_policy": current}
        verify_accounting(proof["ledger_before_capture"], proof["ledger_after_import"], reference)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
