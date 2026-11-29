"""Operator commands for the private Meta-BOM HTTPS station on Moon (Linux)."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import ssl
import subprocess
import sys
import time
import urllib.request

BASE = Path(__file__).resolve().parent
ROOT = (BASE / "current").resolve()
LIVE = BASE / "live"
STATE = LIVE / "state"
TLS = LIVE / "tls"
READER = LIVE / "reader"
TOKEN = READER / "observer.token"
CASE = READER / "case.txt"
PID = LIVE / "supervisor.json"
ORG = "moonlab"
PORTS = (8010, 8011, 8012)
PYTHON = BASE / "venv/bin/python"
SPEC = ("transakcje", "obserwator", "kolektor")


def env():
    allowed = ("HOME", "PATH", "LANG", "LC_ALL")
    return {**{k: os.environ[k] for k in allowed if k in os.environ},
            "MB_TX_STATE": str(STATE), "PYTHONPATH": str(ROOT), "NO_PROXY": "127.0.0.1,localhost",
            "MB_TX_OBSERVER_PUBLIC_PIN":str(READER/"observer.pub"),
            "MB_TX_FEE_POLICY_PINS":str(READER/"fee-pins"),
            "MB_TX_FEE_POLICY_DIR":str(READER/"fee-policies")}


def cli(module, *args, extra=None):
    p = subprocess.run([str(PYTHON), "-m", "transakcje."+module, *map(str, args)],
                       cwd=ROOT, env={**env(), **(extra or {})}, capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError("the "+module+" command failed with exit "+str(p.returncode))
    return p.stdout.strip()


def atomic(path, value):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(value)
    tmp.replace(path)


def identity(pid):
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[1].split()
        args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        if fields[0] != "Z" and args[:4] == [os.fsencode(PYTHON), b"-m", b"transakcje.serve", b"run"] and os.fsencode(STATE) in args:
            return fields[19]
    except FileNotFoundError:
        pass


def supervisor():
    if PID.is_file():
        value = json.loads(PID.read_text())
        if identity(value["pid"]) == value["start_ticks"] and value["start_ticks"] is not None:
            return value["pid"]


def http_json(url, token=None, method="GET", body=None):
    context = ssl.create_default_context(cafile=TLS / "server.pem")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context))
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 method=method, headers=headers)
    with opener.open(req, timeout=3) as response:
        if response.status not in (200, 201):
            raise ValueError("unexpected HTTP status")
        return json.load(response)


def address(idx):
    return "https://127.0.0.1:" + str(PORTS[idx])


def specs():
    for i, name in enumerate(SPEC):
        expected = json.loads((ROOT / "transakcje" / ("openapi-"+name+".json")).read_text())
        if http_json(address(i)+"/openapi.json") != expected:
            raise ValueError("OpenAPI mismatch: "+name)


def start():
    if supervisor():
        specs()
        return
    if not TLS.is_dir():
        cli("serve", "cert", TLS, "--name", "127.0.0.1", "--days", "30")
    cli("auth", "init-org", ORG, "--opening", "100000")
    for port in PORTS:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
    args=[str(PYTHON), "-m", "transakcje.serve", "run", "--bind", "127.0.0.1", "--state", str(STATE),
          "--cert", str(TLS/"server.pem"), "--key", str(TLS/"server.key")]
    with (LIVE/"server.log").open("ab") as log:
        child = subprocess.Popen(args, cwd=ROOT, env=env(), stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
    try:
        deadline = time.monotonic()+17
        while True:
            try:
                specs()
                break
            except OSError:
                if child.poll() is not None or time.monotonic() >= deadline:
                    raise
                time.sleep(.15)
        ticks=identity(child.pid)
        if not ticks:
            raise RuntimeError("could not identify the private supervisor")
        atomic(PID, json.dumps({"pid":child.pid, "start_ticks":ticks}))
    except Exception:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=12)
        raise


def stop():
    pid=supervisor()
    if pid:
        os.kill(pid, signal.SIGTERM)
        deadline=time.monotonic()+15
        while supervisor():
            if time.monotonic()>=deadline:
                raise RuntimeError("supervisor did not finish")
            time.sleep(.1)
    PID.unlink(missing_ok=True)


def issue(role, cid=None, ttl=180):
    return cli("auth", "issue", ORG, role, "--ttl", ttl, *(("--case", cid) if cid else ()))


def renew():
    cid=CASE.read_text().strip()
    atomic(TOKEN, issue("observer",cid,86400)+"\n")
    key=READER/"observer.pub"
    if not key.exists():
        raise RuntimeError("Provision the independently approved observer public key at "+str(key))


def seed():
    if CASE.exists():
        if not TOKEN.exists() or not (READER/"observer.pub").exists():
            renew()
        return
    # Seed precisely one closed positive example. Additional actions require separate credentials.
    agent=issue("agent")
    terms={"source":"A","target":"B","beneficiary":"Alfa","amount":12500,"currency":"PLN",
           "fee":0,"max_debit":12500,"expires_at":int(time.time())+300}
    p=http_json(address(0)+"/v1/proposals",agent,"POST",{"terms":terms})
    cid=p["id"]
    prefix=address(0)+"/v1/cases/"+cid
    owner=issue("owner",cid)
    view=http_json(prefix,owner)
    if view["terms"]!=terms or view["digest"]!=p["digest"]:
        raise ValueError("invalid proposal")
    http_json(prefix+"/approve",owner,"POST",{"digest":view["digest"]})
    http_json(prefix+"/request",agent,"POST",{"terms":terms})
    res=http_json(prefix+"/execute",issue("writer",cid),"POST",{"terms":terms,"key":"moon-positive-example-v1"})
    if res["decision"]!="COMMITTED":
        raise ValueError("seed transaction did not commit")
    atomic(CASE,cid+"\n")
    renew()


def check():
    if not supervisor():
        raise RuntimeError("station is stopped")
    specs()
    cid=CASE.read_text().strip()
    token=TOKEN.read_text().strip()
    pub=READER/"observer.pub"
    sys.path.insert(0,str(ROOT))
    from transakcje.witness import verify_and_pin
    from transakcje.witness_v2 import cyclometer
    challenge=secrets.token_hex(32)
    response=http_json(address(1)+"/v2/cases/"+cid+"/assessment?challenge="+challenge,token)
    row=response["evidence"]
    verify_and_pin(row,READER/"checkpoints",expected_case=cid,challenge=challenge,public_key=pub.read_bytes())
    fee_key = READER/"fee-pins"/(ORG+".pub")
    report=cyclometer(row,expected_case=cid,challenge=challenge,observer_public_key=pub.read_bytes(),
                      fee_policy=response["fee_policy"],policy_public_key=fee_key.read_bytes() if fee_key.exists() else None)
    if report != response["assessment"]:
        raise ValueError("server and independently pinned client verdicts differ")
    atomic(LIVE/"signed-demo.jsonl",json.dumps(row,ensure_ascii=False,separators=(",",":"))+"\n")
    if report["verdict"]!="CONFIRMED":
        raise ValueError("unexpected positive fixture verdict")
    return {"schema":"meta-bom/moon-live-check/2","checked_unix":int(time.time()),"openapi_http_200":dict.fromkeys(SPEC,True),
            "urls":[address(i) for i in range(3)],"case_id":cid,"verdict":report["verdict"],
            "entry_count":row["receipt"]["entries"], "challenge":challenge, "signed_readback_checked":True,"observer_public_key_sha256":hashlib.sha256(pub.read_bytes()).hexdigest()}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("start","stop","restart","check","renew-reader"))
    action=p.parse_args().action
    os.umask(0o077)
    LIVE.mkdir(mode=0o700,exist_ok=True)
    READER.mkdir(mode=0o700,exist_ok=True)
    with (LIVE/"operator.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if action in ("stop","restart"):
            stop()
        if action in ("start","restart"):
            start()
            seed()
        elif action=="renew-reader":
            renew()
        if action!="stop":
            result=check()
            atomic(LIVE/"last-check.json",json.dumps(result,indent=2)+"\n")
            print(json.dumps(result))
        else:
            print("station stopped")

if __name__=="__main__":
    if Path(sys.prefix) != BASE/"venv":
        os.execv(str(PYTHON), [str(PYTHON), str(Path(__file__).resolve()), *sys.argv[1:]])
    main()
