"""Preserve anomalous report values and reject incorrect integrity checks on decoding."""
import copy
import hashlib
import json
from pathlib import Path
import sys
from kodek import canonical, pack, unpack

doc=json.loads(Path(sys.argv[1]).read_bytes().splitlines()[0])
mutations = [
    (("evidence","events",0,"hash"), "1"*64),
    (("evidence","events",1,"previous"), "7"*64),
    (("evidence","events",2,"resource_commitment"), "5"*64),
    (("evidence","checkpoint","head"), None),
    (("evidence","receipt","read_at_head"), "0"*64),
    (("evidence","events",1,"at_ns"), doc["evidence"]["events"][1]["at_ns"]+1),
    (("evidence","events",0,"kind"), "~h12:9~"),
    (("evidence","proof","signature"), "unavailable ~x"),
    (("witness","reason"), "⚑~h16:0~ witamy"),
    (("index",), 987654321),
    (("legs",), []),
]
rows=[]
for path,value in mutations:
    row=copy.deepcopy(doc)
    parent=row
    for key in path[:-1]:
        parent=parent[key]
    parent[path[-1]]=value
    rows.append(canonical(row))
raw=b'\n'.join(rows)+b'\n'
enc, stats=pack(raw)
if unpack(enc)!=raw:
    raise ValueError("altered evidence lost during roundtrip")
corrupt=bytearray(enc)
corrupt[25] ^= 1
try:
    unpack(corrupt)
except ValueError:
    rejected=True
else:
    raise ValueError("invalid digest accepted")
print(json.dumps(dict(cases=len(rows),fallback=stats["fallback"],bytes_equal=True,
                      sha256=hashlib.sha256(raw).hexdigest(),corrupt_digest_rejected=rejected)))
