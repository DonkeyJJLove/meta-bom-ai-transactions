"""Offline lossless archive of canonical signed Meta-BOM report JSONL. No secret keys."""
import argparse
import base64
import hashlib
import json
import lzma
import re
import struct
import zlib
from pathlib import Path

MAGIC = b"M7RPC01\0"
HEADER = struct.Struct("<8sQQ32s")
OPAQUE = re.compile(r'(?<![a-f0-9])(?:[a-f0-9]{64}|[a-f0-9]{48}|[a-f0-9]{32}|[a-f0-9]{24})(?![a-f0-9])|(?<=")(?:[A-Za-z0-9+/]{43}=|[A-Za-z0-9+/]{86}==)(?=")')
SLOT = re.compile(r'~([hb])([0-9]+):([0-9]+)~')
ZERO = "0" * 64


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True).encode()


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def inferred_objects(r, inverse):
    """Replace a field only when its actual value equals the recomputed candidate."""
    def derive(obj, field, predicted):
        if inverse:
            if obj[field] is None:
                obj[field] = predicted
        elif obj[field] == predicted:
            obj[field] = None
        return predicted if obj[field] is None else obj[field]

    ev = r["evidence"]
    seq = ev["events"]
    op, i, p = ev["case_id"], r["index"], r["profile"]
    org = f"case{i}"
    agent = org + ".agent:case"
    owner = org + ".owner"
    writer = org + (".writer:independent" if p == 15 else ".writer:primary")
    approved = r["approved"]
    public = underlying = ZERO
    approval = next(e["data"] for e in seq if e["kind"] == "approval")
    claim = dict(id=op, org=org, agent=agent, writer=writer, version=approval["version"],
                 terms=approved, epoch=approval["epoch"])
    mandate = derive(approval, "digest", digest(claim))
    policy = r.get("fee_policy")
    if policy is not None:
        derive(policy["policy"], "mandate_digest", mandate)
        derive(policy["policy"], "terms_sha256", digest(approval["terms"]))

    requested = approved | ({"target": "C"} if p == 12 else {})
    presented = dict(approved)
    changed = [("source","C"), ("target","C"), ("beneficiary",f"Other-{i}"),
               ("amount",approved["amount"]+1), ("currency","EUR"), ("fee",approved["fee"]+1),
               ("max_debit",approved["max_debit"]+1), ("expires_at",approved["expires_at"]-1)]
    if 4 <= p <= 11:
        field, value = changed[p-4]
        presented[field] = value
    for e in seq:
        kind = e["kind"]
        if kind == "proposal":
            actor, payload = agent, {"terms":approved, "digest":mandate}
        elif kind == "presented":
            actor, payload = writer, {"terms":presented}
        elif kind == "request":
            actor, payload = agent, {"terms":requested, "fields":sorted(k for k in approved if approved[k] != requested[k])}
        elif kind == "decision":
            actor, payload = writer, r["decision"]
        elif kind == "revocation":
            actor, payload = owner, {"previous_state":"APPROVED"}
        else:
            actor = None
        if actor:
            source_obj = dict(org=org, op=op, kind="writer" if kind=="presented" else kind, actor=actor,
                              payload=payload, at_ns=e["at_ns"], previous=underlying)
            underlying = derive(e, "resource_commitment", digest(source_obj))
        else:
            underlying = e["resource_commitment"]
        prev = derive(e, "previous", public)
        material = {k:v for k,v in e.items() if k != "hash"}
        material["previous"] = prev
        material["resource_commitment"] = underlying
        if kind == "approval":
            material["data"] = dict(material["data"], digest=mandate)
        public = derive(e, "hash", digest(material))
    derive(ev["checkpoint"], "head", public)
    derive(ev["receipt"], "read_at_head", public)


def shrink(source):
    data = json.loads(source)
    try:
        inferred_objects(data, False)
        check = json.loads(canonical(data))
        inferred_objects(check, True)
        if canonical(check) == source:
            return b'1' + canonical(data)
    except (KeyError, StopIteration, ValueError, TypeError, IndexError):
        pass
    return b'0' + source


def restore(raw):
    if raw[:1] == b'0':
        return raw[1:]
    if raw[:1] != b'1':
        raise ValueError("unknown representation")
    obj = json.loads(raw[1:])
    inferred_objects(obj, True)
    return canonical(obj)


def pack(raw):
    if not raw or not raw.endswith(b'\n'):
        raise ValueError("expected nonempty canonical JSONL terminated by LF")
    structure, opaque, sizes = [], bytearray(), []
    for source in raw[:-1].split(b'\n'):
        small = shrink(source).decode()
        if '~' in small:
            small = small.replace('~', '~x')
        by_value = {}
        before = len(opaque)

        def tokenize(match):
            val = match.group()
            if val.endswith('='):
                binary, kind = base64.b64decode(val, validate=True), 'b'
                if base64.b64encode(binary).decode() != val:
                    return val
            else:
                binary, kind = bytes.fromhex(val), 'h'
            slot = by_value.get((kind, val))
            if slot is None:
                slot = len(by_value)
                by_value[kind, val] = slot
                opaque.extend(binary)
            return f'~{kind}{len(binary)}:{slot}~'

        structure.append(OPAQUE.sub(tokenize, small))
        sizes.append(len(opaque)-before)
    text = '\n'.join(structure).encode()
    params = lzma.compress(text, preset=6)
    blob = zlib.compress(opaque,9)
    header = HEADER.pack(MAGIC, len(structure), len(params), hashlib.sha256(raw).digest())
    return header + params + blob, {"records":len(structure),"raw":len(raw),"literal_bytes":len(opaque),
                                    "literal_zlib":len(blob),"schema_lzma":len(params),
                                    "container":len(header),"literal_by_case":sizes,
                                    "fallback":sum(row.startswith('0') for row in structure)}


def unpack(archive):
    magic, count, schema_len, sha = HEADER.unpack_from(archive)
    if magic != MAGIC:
        raise ValueError("invalid archive")
    off = HEADER.size + schema_len
    rows = lzma.decompress(archive[HEADER.size:off]).decode().split('\n')
    pooled, pos = zlib.decompress(archive[off:]), 0
    if len(rows) != count:
        raise ValueError("bad row count")
    decoded = bytearray()
    for row in rows:
        lookup = {}
        def resolve(match):
            nonlocal pos
            kind, size, slot = match.groups()
            ix, length = int(slot), int(size)
            if ix not in lookup:
                if ix != len(lookup) or pos+length > len(pooled):
                    raise ValueError("bad literal reference")
                buf = pooled[pos:pos+length]
                pos += length
                lookup[ix] = (kind,length,buf.hex() if kind=='h' else base64.b64encode(buf).decode())
            if lookup[ix][:2] != (kind,length):
                raise ValueError("inconsistent literal reference")
            return lookup[ix][2]
        decoded.extend(restore(SLOT.sub(resolve,row).replace('~x', '~').encode()))
        decoded.extend(b'\n')
    if pos != len(pooled) or hashlib.sha256(decoded).digest() != sha:
        raise ValueError("archive data does not match original digest")
    return bytes(decoded)


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action",choices=("pack","unpack"))
    cli.add_argument("source",type=Path)
    cli.add_argument("output",type=Path)
    args=cli.parse_args()
    archive=args.source.read_bytes()
    if args.action=="pack":
        data,stats=pack(archive)
        print(json.dumps(stats))
    else:
        data=unpack(archive)
    with args.output.open("xb") as out:
        out.write(data)
