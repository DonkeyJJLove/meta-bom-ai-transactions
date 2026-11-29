"""Verify or restore all 2-byte-per-case comparator outputs by index from the distributed archive."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import zipfile
import zlib


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main(path,directory):
    if directory is not None:
        directory.mkdir(exist_ok=False)
    count=0
    overall=hashlib.sha256()
    with zipfile.ZipFile(path) as package:
        table=json.loads(package.read("manifest.json"))
        if table["format"]!="m7-field-masks/1" or table["record_bytes"]!=2 or len(table["shards"])!=200:
            raise ValueError("unknown layout")
        for j,shard in enumerate(table["shards"]):
            if (shard["first"],shard["stop"],shard["shard"])!=(count,count+10_000_000,f"{j:03d}"):
                raise ValueError("shard sequence differs")
            blob=package.read("blobs/"+shard["deflate_sha256"]+".deflate")
            if sha(blob)!=shard["deflate_sha256"]:
                raise ValueError("damaged compressed block")
            dec=zlib.decompressobj(-15)
            raw=dec.decompress(blob,20_000_001)
            if not dec.eof or dec.unused_data or dec.unconsumed_tail or len(raw)!=20_000_000 or sha(raw)!=shard["raw_sha256"]:
                raise ValueError("damaged original block")
            if directory is not None:
                if shutil.disk_usage(directory).free < 12*1024**3+len(raw):
                    raise OSError("disk_floor")
                with (directory/(str(shard["shard"])+".bin")).open("xb") as output:
                    output.write(raw)
            overall.update(raw)
            count=shard["stop"]
    if count!=2_000_000_000 or overall.hexdigest()!=table["raw_output_sha256"]:
        raise ValueError("full count or hash differs")
    print(json.dumps(dict(cases=count,bytes=2*count,sha256=overall.hexdigest())))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("archive",type=Path)
    cli.add_argument("--katalog",type=Path)
    args=cli.parse_args()
    main(args.archive,args.katalog)
