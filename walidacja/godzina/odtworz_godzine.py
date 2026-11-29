"""Verify all public files and optionally reassemble a complete hourly SQLite ledger."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
from contextlib import ExitStack

CHUNK = 8 << 20


def file_in(root, name):
    if not name or Path(name).name != name or name in (".",".."):
        raise ValueError("unexpected file name")
    path = (root/name).resolve(strict=True)
    if not path.is_file() or path.parent != root:
        raise ValueError("file resolves outside the release")
    return path


def hash_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def restore(root, pin, destination=None):
    root=root.resolve(strict=True)
    if hash_file(file_in(root,"index.json"))!=pin:
        raise ValueError("release index pin mismatch")
    index=json.loads(file_in(root,"index.json").read_bytes())
    if index["format"]!="moon-hourly-release/1":
        raise ValueError("unknown release format")
    for name,key in (("manifest.json","manifest_sha256"),("finish.json","finish_sha256"),("clock.json","clock_sha256")):
        if hash_file(file_in(root,name))!=index[key]:
            raise ValueError(f"checksum mismatch: {name}")
    for item in index["working_evidence"]:
        if "file" in item and hash_file(file_in(root,item["file"]))!=item["sha256"]:
            raise ValueError("corrupt working evidence")
    if destination and destination.exists():
        raise FileExistsError(destination)
    merged=hashlib.sha256()
    offset=0
    with ExitStack() as stack:
        temp=None
        if destination:
            temp=tempfile.NamedTemporaryFile(dir=destination.parent,delete=False)
            stack.callback(Path(temp.name).unlink,missing_ok=True)
            stack.callback(temp.close)
        for seq,part in enumerate(index["parts"]):
            if part["file"]!=f"journal-{seq:04d}.bin" or part["offset"]!=offset or part["length"]<1:
                raise ValueError("missing, reordered or overlapping SQLite part")
            raw_hash=hashlib.sha256()
            size=0
            with file_in(root,part["file"]).open("rb") as f:
                while data:=f.read(CHUNK):
                    raw_hash.update(data)
                    merged.update(data)
                    size+=len(data)
                    if temp:
                        temp.write(data)
            if size!=part["length"] or raw_hash.hexdigest()!=part["sha256"]:
                raise ValueError(f"release part hash or length mismatch at {seq}")
            offset+=size
        if offset!=index["sqlite_image_bytes"] or merged.hexdigest()!=index["sqlite_image_sha256"]:
            raise ValueError("reassembled SQLite image mismatch")
        if temp:
            temp.flush()
            os.fsync(temp.fileno())
            temp.close()
            os.link(temp.name,destination)
    return {"run":index["run"],"sqlite_image_sha256":merged.hexdigest(),"bytes_verified":offset,"parts":len(index["parts"]),
            "working_entries":len(index["working_evidence"]),"reassembled":bool(destination)}


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("release",type=Path)
    cli.add_argument("--index-sha256",required=True)
    cli.add_argument("--sqlite",type=Path,help="new file to receive the checked SQLite image")
    args=cli.parse_args()
    print(json.dumps(restore(args.release,args.index_sha256,args.sqlite)))
