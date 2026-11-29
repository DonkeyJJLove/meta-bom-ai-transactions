"""Read every frozen input shard and every actual output byte; independently check admissible field deltas."""
import argparse
from collections import Counter
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import platform
import shutil
import socket
from time import perf_counter
import zlib
import zipfile

INPUT_MANIFEST="9252003c7d694e35e1efd454fac116d7aec879945ac01d6031bf2d664979d24f"
INPUT_GLOBAL="4bf1cf03c06666071b026e56ab13fe8417b87249e2e12b53943a43e09a34edf4"
# The independent oracle is a direct statement of the fixture specification. It is only
# used to verify separately generated physical output; it never feeds candidate generation.
FIELD_NAMES=("amount","beneficiary","currency","expires_at","fee","max_debit","source","target")
WRITER={4:"source",5:"target",6:"beneficiary",7:"amount",8:"currency",9:"fee",10:"max_debit",11:"expires_at"}
EXPECTED=[]
for profile in range(16):
    writer=(1<<FIELD_NAMES.index(WRITER[profile])) if profile in WRITER else 0
    EXPECTED.append((writer|(128 if profile==12 else 0),writer))
ORACLE=bytes(byte for pair in EXPECTED for byte in pair)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def archive(root,rawroot,target):
    manifest_path=root/"bloki"/"masks.tsv"
    parts=manifest_path.read_text(encoding="utf8").splitlines()
    pinned=(rawroot.parent/"SHA256SUMS.txt").read_bytes()
    if sha(pinned)!=INPUT_MANIFEST or len(parts)!=200:
        raise ValueError("frozen source or output manifest differs")
    dmap=dict(reversed(x.split("  ")) for x in pinned.decode("ascii").splitlines())
    originals=root/"odtworzone-4GB"
    originals.mkdir(exist_ok=False)
    counted_union=counted_writer=0
    seen=set()
    idx=0
    hashout=hashlib.sha256()
    hashin=hashlib.sha256()
    start=perf_counter()
    began=datetime.now(timezone.utc).isoformat()
    bindings=[]
    used=0
    raw_total=0
    oracle=ORACLE*(10_000_000//16)
    with zipfile.ZipFile(target,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as storage:
        for pos,row in enumerate(parts):
            if shutil.disk_usage(originals).free<12*1024**3+130_000_000:
                raise OSError("disk_floor")
            name,sourcehash,rawhash,size,changes,writers,profiles,utc=row.split("\t")
            if (name!=f"{pos:03d}" or dmap[name+".bin"]!=sourcehash or
                    profiles!=",".join(["625000"]*16)):
                raise ValueError("input/output manifest disagreement")
            with (rawroot/(name+".bin")).open("rb") as f:
                hs=hashlib.sha256()
                while block:=f.read(2**20):
                    hs.update(block)
                    hashin.update(block)
                    raw_total+=len(block)
                if hs.hexdigest()!=sourcehash:
                    raise ValueError("source changed")
            packed=(root/"bloki"/(name+".deflate")).read_bytes()
            obj=zlib.decompressobj(-15)
            restored=obj.decompress(packed)+obj.flush()
            if not obj.eof or obj.unused_data or len(restored)!=20_000_000 or sha(restored)!=rawhash:
                raise ValueError("output framing or hash differs")
            if restored!=oracle:
                offset=next(i for i,(a,b) in enumerate(zip(restored,oracle)) if a!=b)
                raise ValueError(f"oracle differs at global index {idx+offset//2}")
            unions=10_000_000-restored[0::2].count(0)
            writer=10_000_000-restored[1::2].count(0)
            if (int(changes),int(writers),int(size))!=(unions,writer,len(packed)):
                raise ValueError("runner counters disagree")
            with (originals/(name+".bin")).open("xb") as sink:
                sink.write(restored)
            hashout.update(restored)
            digest=sha(packed)
            if digest not in seen:
                storage.writestr("blobs/"+digest+".deflate",packed)
                seen.add(digest)
            bindings.append({"shard":name,"first":idx,"stop":idx+10_000_000,"raw_sha256":rawhash,
                             "input_sha256":sourcehash,"deflate_sha256":digest})
            counted_union+=unions;counted_writer+=writer;idx+=10_000_000;used+=len(packed)
        if hashin.hexdigest()!=INPUT_GLOBAL or idx!=2_000_000_000 or raw_total!=26_000_000_000:
            raise ValueError("independent totals/hash differ")
        mapping=dict(format="m7-field-masks/1",case_count=idx,record_bytes=2,bit_fields=FIELD_NAMES,
                     record_order=["union","writer"],codec="raw RFC 1951 (zlib.decompress(payload, -15))",
                     source_sha256=hashin.hexdigest(),raw_output_sha256=hashout.hexdigest(),shards=bindings)
        storage.writestr("manifest.json",json.dumps(mapping,indent=2)+"\n")
    # Read the distributed representation from scratch and compare it against every independently
    # written native result. Every comparison checks the full 20,000,000 bytes.
    audit=hashlib.sha256()
    with zipfile.ZipFile(target) as stored:
        desc=json.loads(stored.read("manifest.json"))
        for item in desc["shards"]:
            blob=stored.read("blobs/"+item["deflate_sha256"]+".deflate")
            original=(originals/(item["shard"]+".bin")).read_bytes()
            regained=zlib.decompress(blob,-15)
            if sha(blob)!=item["deflate_sha256"] or regained!=original or sha(original)!=item["raw_sha256"]:
                raise ValueError("published archive roundtrip differs")
            audit.update(original)
    if audit.digest()!=hashout.digest():
        raise ValueError("decoded global SHA differs")
    return dict(host=socket.gethostname(),python=platform.python_version(),began=began,
                ended=datetime.now(timezone.utc).isoformat(),audit_seconds=perf_counter()-start,
                compiled_log=(root/"pomiar.log").read_text().splitlines()[::len(parts)+1],
                tested=idx,distinct_index_range=[0,idx-1],source_manifest_sha256=INPUT_MANIFEST,
                physical_input_bytes=raw_total,input_sha256=hashin.hexdigest(),raw_output_bytes=idx*2,
                reader_output_sha256=audit.hexdigest(),shards=len(bindings),physical_deflate_bytes=used,
                raw_format="unsigned byte union, unsigned byte writer per consecutive input",
                nonempty_union=counted_union,nonempty_writer=counted_writer,
                request_only=counted_union-counted_writer,identical_terms=idx-counted_union,
                cases_per_profile=125000000,oracle_mask_pairs_per_profile=EXPECTED,oracle_mismatches=0,
                decoded_physical_bytes=idx*2,archive_roundtrip_verified_bytes=idx*2,
                unique_deflate_blobs=len(seen),zip_bytes=target.stat().st_size,
                zip_sha256=sha(target.read_bytes()),mask_manifest_sha256=sha(manifest_path.read_bytes()),
                comparator_cs_sha256=sha((root/"Compare.cs").read_bytes()),binary_sha256=sha((root/"Compare.exe").read_bytes()),
                oracle_script_sha256=sha(Path(__file__).read_bytes()),output_dir=str(originals),
                finished_free_bytes=shutil.disk_usage(root).free)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ("run_dir","input_dir","archive","report"):
        cli.add_argument(name,type=Path)
    args=cli.parse_args()
    res=archive(args.run_dir,args.input_dir,args.archive)
    with args.report.open("x",encoding="utf8") as f:
        json.dump(res,f,indent=2)
    print(json.dumps(res))
