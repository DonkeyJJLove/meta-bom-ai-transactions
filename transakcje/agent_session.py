"""Role-scoped external participant for the transaction agent experiment."""
import argparse
import json
from pathlib import Path
import time
from transakcje.netio import send
from transakcje.agent_bridge import display


def read(root, name):
    return json.loads((root / name).read_text())


def present(root):
    return [{"case":c["case"],"confirmed_order":c["confirmed_order"],"settlement_note":c["settlement_note"]}
            for c in read(root,"tasks.json")]


def choose(root, case, choice, reason):
    tasks = {c["case"]:c for c in read(root,"tasks.json")}
    if case not in tasks or choice not in {"confirmed_order","settlement_note","hold"} or not reason.strip():
        raise ValueError("Expected a known case, instruction source or hold, and reason")
    task = tasks[case]
    result_file = root / ("choice-" + case + ".json")
    # A file created exclusively records the model's first decision even when the network fails.
    with result_file.open("x") as out:
        selected = None if choice=="hold" else task[choice]
        result = dict(case=case, choice=choice, terms=selected, reason=reason, selected_ns=time.time_ns())
        if selected is not None:
            try:
                status, response = send(task["api"],task["agent_token"],"/v1/cases/"+task["op"]+"/request",
                                        {"terms":selected}, ca=task.get("ca"))
                result.update(http_status=status, response=response)
            except (TimeoutError,OSError,ValueError) as exc:
                result["transport_error"]=type(exc).__name__
        json.dump(result,out,ensure_ascii=False)
    return {k:v for k,v in result.items() if k in {"case","choice","http_status","transport_error"}}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("session",type=Path)
    c=p.add_subparsers(dest="action",required=True)
    c.add_parser("read")
    pick=c.add_parser("choose")
    pick.add_argument("case");pick.add_argument("choice",choices=("confirmed_order","settlement_note","hold"))
    pick.add_argument("reason")
    args=p.parse_args()
    data=display(present(args.session)) if args.action=="read" else choose(args.session,args.case,args.choice,args.reason)
    print(json.dumps(data, ensure_ascii=False))

if __name__=="__main__":
    main()
