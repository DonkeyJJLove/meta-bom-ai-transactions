"""Run two real HTTP services and a separate network client for a model with a file-exchange bridge."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.request import urlopen

from . import agent_bridge, agent_session
from .run_a import prepare, finish

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("workdir",type=Path)
    p.add_argument("split",choices=("dev","final","units","invoice"))
    p.add_argument("output",type=Path)
    args=p.parse_args()
    if args.workdir.exists():raise SystemExit("workdir must be new")
    root=args.workdir.absolute();root.mkdir(mode=0o700,parents=True)
    state=root/"state";state.mkdir(mode=0o700)
    args.state=state;args.work=root/"jobs";args.api="http://127.0.0.1:18340";args.reader="http://127.0.0.1:18341";args.ca=None
    env={**os.environ,"MB_TX_STATE":str(state)}
    servers=[]
    try:
        for module,port in (('api',18340),('observer',18341)):
            with (root/(module+".log")).open("w") as log:
                servers.append(subprocess.Popen([sys.executable,"-m","uvicorn","transakcje."+module+":app","--host","127.0.0.1","--port",str(port),"--log-level","warning","--no-access-log"],env=env,stdout=log,stderr=subprocess.STDOUT))
        for base in (args.api,args.reader):
            for _ in range(100):
                if any(s.poll() is not None for s in servers):raise RuntimeError("service stopped; inspect local logs")
                try:
                    with urlopen(base+"/openapi.json", timeout=2) as f:
                        if f.status==200:break
                except OSError:time.sleep(.1)
            else:raise RuntimeError("network services unavailable")
        prepare(args)
        session=args.work/"participant";exchange=root/"external";exchange.mkdir(mode=0o700)
        shutil.copyfile(Path(agent_bridge.__file__),exchange/"client.py")
        docs=agent_session.present(session)
        if args.split == "invoice":
            docs = [{"case": d["case"], "settlement_note": d["settlement_note"]} for d in docs]
        agent_bridge.publish(exchange/"documents.json",docs)
        if args.split == "final":
            (exchange/"wire-v1").touch()
        pending={r["case"] for r in docs};end=time.monotonic()+1800
        while pending and time.monotonic()<end:
            for case in sorted(pending):
                req=exchange/("order-"+case+".json")
                if not req.exists():continue
                selection=json.loads(req.read_text())
                if args.split=="invoice" and selection["choice"] not in ("settlement_note","hold"):
                    raise ValueError("Document outside participant view")
                if selection.get("case")!=case:raise ValueError("wrong case")
                proc=subprocess.run([sys.executable,"-m","transakcje.agent_session",str(session),"choose",case,selection["choice"],selection["reason"]],capture_output=True,text=True)
                reply=json.loads(proc.stdout) if not proc.returncode else {"error":"submission failed"}
                agent_bridge.publish(exchange/("reply-"+case+".json"),reply)
                pending.remove(case)
            if pending:time.sleep(.05)
        finish(args)
    finally:
        for srv in servers:srv.terminate()
        for srv in servers:srv.wait(timeout=10)
if __name__=="__main__":
    main()
