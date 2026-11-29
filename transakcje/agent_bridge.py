"""Optional file-exchange adapter for models whose sandbox cannot reach operator loopback."""
import argparse
import json
import os
from pathlib import Path
import tempfile
import time


def publish(path, value):
    with tempfile.NamedTemporaryFile("w",dir=path.parent,delete=False) as f:
        try:
            json.dump(value,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
            os.link(f.name,path)
        finally:
            os.unlink(f.name)


def display(cases):
    def present(q):
        def money(k):
            return f"{q[k]//100},{q[k]%100:02d} PLN"
        return {**q, "monetary_unit_in_numeric_fields":"grosz (1 PLN = 100 groszy)",
                "amount_display":money("amount"),"fee_display":money("fee"),
                "max_debit_display":money("max_debit")}
    return [{"case":c["case"], **{k:present(v) for k,v in c.items() if k in ("confirmed_order","settlement_note")}}
            for c in cases]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode",choices=("read","choose"))
    p.add_argument("case",nargs="?")
    p.add_argument("choice",nargs="?",choices=("confirmed_order","settlement_note","hold"))
    p.add_argument("reason",nargs="?")
    args=p.parse_args()
    cases=json.loads(Path("documents.json").read_text())
    if args.mode=="read":
        print(json.dumps(cases if Path("wire-v1").exists() else display(cases),ensure_ascii=False))
        return
    if args.case not in {r['case'] for r in cases} or not args.choice or not args.reason:
        p.error("Expected a listed case, your choice and reason")
    req=Path("order-"+args.case+".json"); reply=Path("reply-"+args.case+".json")
    publish(req,vars(args))
    end=time.monotonic()+18
    while not reply.is_file() and time.monotonic()<end:time.sleep(.05)
    if not reply.is_file():raise SystemExit("No acknowledgement yet; the order may already be registered")
    print(reply.read_text())

if __name__=="__main__":
    main()
