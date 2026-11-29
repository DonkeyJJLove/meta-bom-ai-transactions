"""Porównanie utrwalonych wyników dwóch komparatorów dla tych samych indeksów."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import platform
import zlib
from pathlib import Path


ROWS = 10_000_000
SHARDS = 200
FIELDS = ("amount", "beneficiary", "currency", "expires_at", "fee", "max_debit", "source", "target")
# Wzorzec badania przypisuje wykonawcy pojedynczą zmianę w profilach 4–11.
# W profilu 12 zmianę celu wprowadza wyłącznie agent składający wniosek.
WRITER_CHANGE = {4:"source", 5:"target", 6:"beneficiary", 7:"amount", 8:"currency",
                 9:"fee", 10:"max_debit", 11:"expires_at"}
BASELINE = bytes(value for i in range(16) for value in (
    1 << FIELDS.index("target" if i == 12 else WRITER_CHANGE[i]) if i in WRITER_CHANGE or i == 12 else 0,
    1 << FIELDS.index(WRITER_CHANGE[i]) if i in WRITER_CHANGE else 0))


def mask_bytes(path, compressed):
    if not path.is_file():
        return b""
    if compressed:
        decoder = zlib.decompressobj(-zlib.MAX_WBITS)
        result = decoder.decompress(path.read_bytes(), 2 * ROWS + 1)
        if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail or len(result) != 2 * ROWS:
            raise ValueError(f"niepełna lub nadmiarowa część {path.name}")
    else:
        if path.stat().st_size > 2 * ROWS:
            raise ValueError(f"nadmiarowe bajty w {path.name}")
        result = path.read_bytes()
    if len(result) % 2:
        raise ValueError(f"niepełna maska w {path.name}")
    return result


def differences(a, b, size, first):
    if size == 0 or (len(a) == len(b) == size and a == b):
        return 0, None
    if (len(a) != size or len(b) != size) and memoryview(a)[:size] == memoryview(b)[:size]:
        return 0, None
    wrong, first_wrong = 0, None
    for j in range(0, size, 2):
        if a[j:j+2] != b[j:j+2]:
            wrong += 1
            if first_wrong is None:
                first_wrong = first + j // 2
    return wrong, first_wrong


def compare(native, python):
    if not native.is_dir() or not python.is_dir():
        raise ValueError("brak katalogu danych jednego z przebiegów")
    oracle = BASELINE * (ROWS // 16)
    rows = []
    native_hash, python_hash = hashlib.sha256(), hashlib.sha256()
    counts = dict(native=0, python=0, both=0, disagreements=0, native_oracle_errors=0, python_oracle_errors=0)
    for s in range(SHARDS):
        a = mask_bytes(native / f"{s:03d}.deflate", True)
        b = mask_bytes(python / f"{s:03d}.bin", False)
        if not (a or b):
            continue
        native_hash.update(a)
        python_hash.update(b)
        n = min(len(a), len(b))
        delta, k = differences(a,b,n,ROWS*s)
        da, ka = differences(a,oracle,len(a),ROWS*s)
        db, kb = differences(b,oracle,len(b),ROWS*s)
        part = dict(shard=s, native=len(a)//2, python=len(b)//2, both=n//2, disagreements=delta,
                    native_oracle_errors=da, python_oracle_errors=db)
        for name in counts:
            counts[name] += part[name]
        rows.append(dict(**part, first_difference=k, first_native_oracle_error=ka,
                         first_python_oracle_error=kb, native_sha256=hashlib.sha256(a).hexdigest() if a else None,
                         python_sha256=hashlib.sha256(b).hexdigest() if b else None))
    return dict(host=platform.node(), utc=datetime.now(timezone.utc).isoformat(), fields=FIELDS, counts=counts,
                native_only=counts['native']-counts['both'], python_only=counts['python']-counts['both'],
                uncovered=ROWS*SHARDS-(counts['native']+counts['python']-counts['both']), shards=rows,
                native_full_sha256=native_hash.hexdigest() if counts["native"]==ROWS*SHARDS else None,
                python_full_sha256=python_hash.hexdigest() if counts["python"]==ROWS*SHARDS else None)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("native", type=Path)
    cli.add_argument("python", type=Path)
    cli.add_argument("out", type=Path)
    args = cli.parse_args()
    result = compare(args.native,args.python)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps(result["counts"]))
