"""Measure the production Python comparator on physical sampled inputs and actual native result rows."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import socket
import struct
import sys


def main(source,inputs,outputs):
    sys.path.insert(0,str(source))
    from transakcje.kampania_pelna import inputs as production_inputs
    from transakcje.porownanie_dyspozycji import BUSINESS_FIELDS, compare_transfers
    rng=random.Random(721304)
    count=0
    lowest=1_000_001
    highest=0
    transcript=hashlib.sha256()
    inverse=pow(2654435761,-1,1000000)
    for part in range(200):
        start=10_000_000*part
        offsets=set(range(16))|set(range(10_000_000-16,10_000_000))
        offsets.update(rng.sample(range(16,10_000_000-16),32))
        for amt in (1,1_000_000):
            offsets.add(((amt-1-6751379)*inverse)%1_000_000)
        with (inputs/f"{part:03d}.bin").open("rb") as raw, (outputs/f"{part:03d}.bin").open("rb") as result:
            for local in sorted(offsets):
                i=start+local
                raw.seek(13*local)
                original=raw.read(13)
                ordinal,profile,amount=struct.unpack("<QBI",original)
                p,mandate,request,presented=production_inputs(i)
                if (ordinal,profile,amount)!=(i,p,mandate["amount"]):
                    raise ValueError(f"input mismatch {i}")
                left,right=compare_transfers(mandate,request,presented)
                expected=bytes(sum(1<<BUSINESS_FIELDS.index(v) for v in mask) for mask in (left,right))
                result.seek(2*local)
                actual=result.read(2)
                if actual!=expected:
                    raise ValueError(f"production and native results differ at {i}")
                count+=1
                lowest=min(lowest,amount)
                highest=max(highest,amount)
                transcript.update(original+actual)
    sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
    return dict(utc=datetime.now(timezone.utc).isoformat(),host=socket.gethostname(),seed=721304,
                cases=count,mismatches=0,shards=200,min_amount=lowest,max_amount=highest,
                matching_row_transcript_sha256=transcript.hexdigest(),production_source=str(source),
                production_fixture_module_sha256=sha(source/"transakcje"/"kampania_pelna.py"),
                production_comparator_sha256=sha(source/"transakcje"/"porownanie_dyspozycji.py"))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ("production","inputs","outputs","report"):
        cli.add_argument(name,type=Path)
    args=cli.parse_args()
    data=main(args.production,args.inputs,args.outputs)
    with args.report.open("x",encoding="utf8") as f:
        json.dump(data,f,indent=2)
    print(json.dumps(data))
