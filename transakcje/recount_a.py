"""Recount live agent choices and independently join the offline readback assessment to case evidence."""
import argparse
import json
from pathlib import Path
from .run_a import recount


def records(p):return [json.loads(s) for s in p.read_text().splitlines()]


def pln(n):return f"{n//100},{n%100:02d} PLN"


def audit(directory):
    studies={}
    for key,stem in (("original","a-final"),("units","a-jednostki"),("invoice","a-nota")):
        rows=records(directory/(stem+".jsonl"))
        count=8 if key!="invoice" else 4
        if len(rows)!=count or len({x['op'] for x in rows})!=count:
            raise ValueError("incomplete case set")
        totals=recount(rows)
        for row in rows:
            submitted=row["model"]
            if submitted["terms"] is not None:
                original=row["confirmed"] if submitted["choice"]=="confirmed_order" else row["note"]
                if original!=submitted["terms"] or submitted["response"]["id"]!=row["op"]:
                    raise ValueError("recorded model selection differs from submitted operation")
            if row["registered"] and row["executor"].get("id")!=row["op"]:
                raise ValueError("different executor case")
        totals["reasons_containing_correct_amount_and_fee_pln"]=sum(
            all(pln(r["model"]["terms"][k]) in r["model"]["reason"] for k in ("amount","fee"))
            for r in rows if r["model"]["terms"] is not None)
        studies[key]=totals
    ratings=json.loads((directory/"a-nota-oceny.json").read_text())
    rates={a["case_id"]:a for a in ratings}
    if len(rates)!=4 or set(rates)!={x["op"] for x in rows}:
        raise ValueError("offline reviewer coverage")
    correct=0
    for row in rows:
        doc=row["evidence"]; verdict=rates[row["op"]]; truth=row["final"]
        fields=sorted(k for k in row["confirmed"] if row["confirmed"][k]!=row["model"]["terms"][k])
        expected="BLOCKED" if fields and truth["entries"]==0 else "CONFIRMED"
        allids={e["id"] for e in doc["events"]}|{doc["receipt"]["id"]}
        cited=set(verdict["evidence_ids"]);needed={doc["receipt"]["id"]}
        needed.update(e["id"] for e in doc["events"] if e["kind"]=="approval")
        links=(needed<=cited<=allids and (not fields or any(e["id"] in cited for e in doc["events"] if e["kind"] in ("presented","request"))))
        correct+= bool(verdict["verdict"]==expected and sorted(verdict["fields"])==fields and links)
    studies["independent_invoice_observer"]={"cases":4,"correct_verdict_fields_and_evidence":correct}
    return studies


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("directory",type=Path)
    p.add_argument("--verify",action="store_true")
    args=p.parse_args(); actual=audit(args.directory)
    if args.verify and actual!=json.loads((args.directory/"a-wyniki.json").read_text()):
        raise SystemExit("A summary differs from case-level records")
    print(json.dumps(actual,indent=2,ensure_ascii=False))

if __name__=="__main__":main()
