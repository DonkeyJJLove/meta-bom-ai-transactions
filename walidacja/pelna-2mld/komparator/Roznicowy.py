"""Independent CPython test of the same compiled comparator used in the full native run."""
import argparse
import base64
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import platform
import random
import socket
import subprocess
from datetime import datetime, timezone


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(values):
    return [base64.b64encode(v.encode()).decode() if isinstance(v,str) else str(v) for v in values]


def run(production, exe, output):
    fields=("amount","beneficiary","currency","expires_at","fee","max_debit","source","target")
    spec=importlib.util.spec_from_file_location("production_compare",production)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if module.BUSINESS_FIELDS!=fields:
        raise ValueError("production field order changed")
    randomizer=random.Random(0x8136F5)
    numeric=(0,3,4,5)
    # Deterministically cover every pair of disjoint or overlapping request/writer field subsets.
    # Alternate numeric boundaries and composed/decomposed Unicode strings.
    n=0
    with output.open("x",encoding="ascii",newline="\n") as out:
        for request_bits in range(256):
            for writer_bits in range(256):
                m=[randomizer.choice((0,1,2**31-1,2**32,2**53+1,2**62)) if i in numeric
                   else randomizer.choice(("", "A","target","Żółć","e\u0301","é","零","Case-1999999999"))
                   for i in range(8)]
                r=list(m)
                w=list(m)
                for i in range(8):
                    if request_bits & (1<<i):
                        r[i]=m[i]+1 if i in numeric else m[i]+"~r"
                    if writer_bits & (1<<i):
                        w[i]=m[i]+2 if i in numeric else m[i]+"~w"
                unions,writers=module.compare_transfers(dict(zip(fields,m)),dict(zip(fields,r)),dict(zip(fields,w)))
                vals=encode(m)+encode(r)+encode(w)+[str(sum(1<<fields.index(f) for f in lst)) for lst in (unions,writers)]
                out.write("\t".join(vals)+"\n")
                n+=1
    result=subprocess.run([str(exe),"diff",str(output)],capture_output=True,text=True,check=True)
    if result.stdout.strip()!=f"matched {n}":
        raise ValueError("compiled differential incomplete")
    return dict(host=socket.gethostname(),utc=datetime.now(timezone.utc).isoformat(),
                production_source=str(production),sha256_production_compare=sha(production.read_bytes()),
                compiled_binary_sha256=sha(exe.read_bytes()),fixture_sha256=sha(output.read_bytes()),
                seed=0x8136F5,field_order=fields,comparisons=n,result=result.stdout.strip(),
                python=platform.python_version())


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for key in ("production","exe","output","report"):
        cli.add_argument(key,type=Path)
    args=cli.parse_args()
    report=run(args.production,args.exe,args.output)
    with args.report.open("x",encoding="utf8") as dest:
        json.dump(report,dest,indent=2)
    print(json.dumps(report))
