"""Run the actual three-service HTTPS experiment against a fresh, private local lab."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import urlopen

from transakcje.client import Client


def verify_profile(state, cert, ports, pin_dir):
    def run(*arguments, env=None, **kwargs):
        return subprocess.run([sys.executable, "-m", *arguments], check=True,
                              env={**os.environ, "MB_TX_STATE": str(state), **(env or {})},
                              capture_output=True, text=True, **kwargs).stdout
    run("transakcje.auth", "init-org", "tlslab", "--opening", "100000")
    def issue(role, op=None):
        return run("transakcje.auth", "issue", "tlslab", role, "--ttl", "120",
                   *(("--case", op) if op else ())).strip()
    urls = [f"https://127.0.0.1:{port}" for port in ports]
    context = ssl.create_default_context(cafile=cert)
    def check(port):
        with socket.create_connection(("127.0.0.1", port), timeout=4) as sock:
            with context.wrap_socket(sock, server_hostname="127.0.0.1") as tls:
                return tls.version(), hashlib.sha256(tls.getpeercert(True)).hexdigest()
    tls = [check(p) for p in ports]
    assert len({fingerprint for _,fingerprint in tls}) == 1
    try:
        with urlopen(urls[0]+"/openapi.json", timeout=5):
            raise AssertionError("pin-only private lab certificate accepted by default public trust store")
    except URLError as exc:
        assert isinstance(exc.reason, ssl.SSLCertVerificationError), str(exc)
    def client(index, token): return Client(urls[index], token, str(cert))
    def ok(response):
        code, body = response
        assert 200 <= code < 300, response
        return body
    now = int(time.time())
    terms = dict(source="A",target="B",beneficiary="Alfa",amount=12500,currency="PLN",
                 fee=0,max_debit=12500,expires_at=now+180)
    agent=client(0,issue("agent")); owner_token=issue("owner")
    owner=client(0, owner_token); oracle=client(1,owner_token)
    proposed=ok(agent.call("POST","/v1/proposals",{"terms":terms}))
    op=proposed["id"]; path="/v1/cases/"+op
    reader_token=issue("observer",op); observer=client(1,reader_token); collector=client(2,reader_token)
    writer=client(0,issue("writer",op))
    before=ok(oracle.call("GET",path+"/state"))
    denied=client(0,reader_token).call("POST",path+"/approve",{"digest":proposed["digest"]})[0]
    assert denied == 403
    view=ok(owner.call("GET",path))
    assert view["terms"] == terms and view["digest"] == proposed["digest"]
    ok(owner.call("POST",path+"/approve",{"digest":view["digest"]}))
    pin_dir.mkdir(mode=0o700)
    witness_pub=pin_dir.parent / "auditor-observer-public.ed25519"
    run("transakcje.observer","--export-public",str(witness_pub))
    def observe_and_pin():
        stdout=run("transakcje.witness", "--url", urls[1],"--case",op,
                   "--ca",str(cert),"--observer-pub",str(witness_pub),"--pin-dir",str(pin_dir),
                   env={"MB_TX_OBSERVER_TOKEN":reader_token})
        files=list(pin_dir.glob("*.json"))
        assert len(files)==1
        return json.loads(stdout), json.loads(files[0].read_text())
    _,early=observe_and_pin()
    ok(agent.call("POST",path+"/request",{"terms":terms}))
    commit=ok(writer.call("POST",path+"/execute",{"terms":terms,"key":"single-op"}))
    assert commit["decision"]=="COMMITTED"
    observed,late=observe_and_pin()
    assert observed["verdict"]=="CONFIRMED" and late["seq"]>early["seq"]
    evidence=ok(observer.call("GET",path+"/evidence"))
    assert evidence["receipt"]["state"]=="PRESENT" and evidence["receipt"]["entries"]==1
    after=ok(oracle.call("GET",path+"/state"))
    assert before["balances"]==dict(A=100000,B=0,C=0,FEE=0)
    assert after["balances"]==dict(A=87500,B=12500,C=0,FEE=0) and after["entries"]==1
    result={k:observed[k] for k in ("verdict","fields","reason","evidence_ids")}
    ack=ok(collector.call("POST",path+"/assessments",{"method":"cyclometer",**result}))
    ack2=ok(collector.call("POST",path+"/assessments",{"method":"cyclometer",**result}))
    assert ack["id"]==ack2["id"]
    checked=ok(oracle.call("GET",path+"/state"))
    assert all(checked[k]==after[k] for k in ("balances","entries","legs"))
    return {"transport":"three separate HTTPS listeners, loopback IP certificate SAN",
            "lab_scope":"single host and Unix account, remote clients use HTTPS with no database mount",
            "certificate_sha256":tls[0][1],"tls_versions":[v for v,_ in tls],
            "private_certificate_rejected_by_public_store":True,
            "observer_attempt_to_approve_http":denied,"entry_count":after["entries"],
            "opening":before["balances"],"closing":after["balances"],"verdict":observed["verdict"],
            "signed_snapshot_checked_with_external_key_and_fresh_client_challenge":True,
            "checkpoint_prior":early,"checkpoint_final":late,"checkpoint_outside_service_state":True,
            "collector_deliveries":2,"distinct_acknowledgements":1,"unchanged_after_observation":True}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path)
    args=p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp);tls=work/"tls";state=work/"state"
        subprocess.run([sys.executable,"-m","transakcje.serve","cert",str(tls),"--name","127.0.0.1"],
                       check=True,stdout=subprocess.DEVNULL)
        sockets=[]
        for _ in range(3):
            s=socket.socket();s.bind(("127.0.0.1",0));sockets.append(s)
        ports=[s.getsockname()[1] for s in sockets]
        for s in sockets:s.close()
        command=[sys.executable,"-m","transakcje.serve","run","--state",str(state),
                 "--cert",str(tls/"server.pem"),"--key",str(tls/"server.key")]
        for flag,port in zip(("--api-port","--observer-port","--collector-port"),ports,strict=True):
            command.extend([flag,str(port)])
        server=subprocess.Popen(command, stdout=subprocess.DEVNULL)
        try:
            context=ssl.create_default_context(cafile=tls/"server.pem")
            deadline=time.monotonic()+15
            static = Path(__file__).resolve().parent
            for port, spec in zip(ports, ("transakcje", "obserwator", "kolektor"), strict=True):
                while True:
                    try:
                        with urlopen(f"https://127.0.0.1:{port}/openapi.json",context=context,timeout=1) as response:
                            if json.load(response) != json.loads((static / f"openapi-{spec}.json").read_text()):
                                raise AssertionError(f"HTTPS OpenAPI document differs: {spec}")
                        break
                    except (OSError,URLError):
                        if server.poll() is not None or time.monotonic()>deadline:raise
                        time.sleep(.1)
            result=verify_profile(state,tls/"server.pem",ports,work/"independent-auditor")
            result["openapi_documents_verified_over_https"] = 3
        finally:
            server.terminate();server.wait(timeout=25)
    text=json.dumps(result,ensure_ascii=False,indent=2)+"\n"
    if args.output:args.output.write_text(text)
    print(text,end="")


if __name__=="__main__":
    main()
