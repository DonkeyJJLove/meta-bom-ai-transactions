"""Collect already recorded Moon evidence into a new file. No model or application calls."""
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
import argparse
import gzip
import hashlib
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import sys
import zipfile
import zlib

A = Path(r"E:\MetaBOM\pelna-2mld-20261129")
B = Path(r"E:\MetaBOM\pelna-2mld-pelne-dowody-20261129")
H = Path(r"E:\MetaBOM\godzina-m7-20261129\do-publikacji")
P = Path(r"C:\Users\d2j3\PycharmProjects\ARTEX\metabom-lab\million-passive-20261129")
EXPECTED = {
    "pilot": "ff77c531e8b71cc5ecb301aea033cd50db07ea70feb7aee424375e6538cd5b74",
    "campaign": "3ed01b0332e6975ec7cdde0d3329a01b1ba2026ec55d93618765a2d8fd9572df",
    "campaign-v2": "b5a4214d40dcd9fb4db53c1fb7330df29b3dc2aecb3a6b6a63a62195d59674d7",
}
JOURNAL = {"raw_reports", "done", "progress", "attempts"}
LEDGER = {"policy", "opening", "mandates", "transactions", "tx_orgs", "tx_cases", "tx_events",
          "tx_keys", "tx_writer_events", "m7_fee_non_authority_keys", "m7_fee_profiles", "m7_fee_claims"}
MODEL = {"plan","run_state","blocks","cases","attempts","totals","triples","checks","guarded_resumes"}
TOKENS = re.compile(rb"mbtx2?_[A-Za-z0-9_-]{40,}|-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{30,}")
sha = lambda d: hashlib.sha256(d).hexdigest()


def dump(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2)+"\n").encode()


def validate_bytes(data):
    if TOKENS.search(data):
        raise ValueError("sensitive credential pattern")


def tables(conn):
    return {x[0] for x in conn.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")}


def snapshot(path):
    con = sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)
    try:
        con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN")
        con.execute("SELECT count(*) FROM sqlite_master").fetchone()
        copy = sqlite3.connect(":memory:")
        con.backup(copy)
    finally:
        con.close()
    if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity error: " + path.name)
    return copy


def main(out):
    if socket.gethostname().lower() != "moon" or shutil.disk_usage(out.parent).free < 12*2**30 + 128*2**20:
        raise RuntimeError("required Moon host and disk reserve")
    sys.dont_write_bytecode = True
    guard_path = P/"operacje/project/transakcje/million_pin_guard.py"
    if sha(guard_path.read_bytes().replace(b"\r\n",b"\n")) != "8766dda6a08844c5d2cd561a49e364d546b64550ec592b450bbb6ae4c52ccea9":
        raise ValueError("guard source pin")
    sys.path.insert(0,str(P/"operacje/project"))
    from transakcje.million_pin_guard import assess
    entries = {}
    models = {}
    pilots = {}
    scanned_sql = {}
    out.mkdir(exist_ok=True)
    target = out/"moon-materialy-uzupelniajace-20261129.zip"
    if target.exists() or (out/"materialy-uzupelniajace.json").exists():
        raise FileExistsError("export already exists")
    with TemporaryDirectory(prefix="audyt-",dir=out) as temp:
        tmp = Path(temp)
        zpath = tmp/"archive.zip"
        with zipfile.ZipFile(zpath,"x",zipfile.ZIP_DEFLATED,compresslevel=6) as arc:
            def put(name, data):
                if name in entries:
                    raise ValueError("duplicate file " + name)
                validate_bytes(data)
                arc.writestr(name,data)
                entries[name] = {"sha256":sha(data),"bytes":len(data)}

            def original(name,path):
                put(name,path.read_bytes())

            def put_nested(name,path,allowed):
                data = path.read_bytes()
                with zipfile.ZipFile(io.BytesIO(data)) as nested:
                    if nested.testzip() is not None:
                        raise ValueError("corrupt nested ZIP")
                    for n in nested.namelist():
                        if not allowed.fullmatch(n):
                            raise ValueError("unexpected nested archive member " + n)
                        validate_bytes(nested.read(n))
                put(name,data)

            def put_db(name, con, permitted):
                actual = tables(con)
                if not actual <= permitted:
                    raise ValueError("unexpected DB table(s) "+str(actual-permitted))
                for table in sorted(actual):
                    for row in con.execute('SELECT * FROM "'+table+'"'):
                        for value in row:
                            if isinstance(value,(str,bytes)):
                                validate_bytes(value.encode() if isinstance(value,str) else value)
                con.execute("VACUUM")
                put(name,con.serialize())
                scanned_sql[name] = sorted(actual)

            first = A/"do-publikacji/pierwsza-kohorta-v1"
            for path in sorted(first.iterdir()):
                if re.fullmatch(r"manifest\.json|index\.json|journal-v1\.sqlite|otwarte-.*\.jsonl\.gz",path.name):
                    if path.suffix == ".gz":
                        validate_bytes(gzip.decompress(path.read_bytes()))
                    if path.suffix == ".sqlite":
                        with snapshot(path) as db:
                            if tables(db) != JOURNAL-{"raw_reports"}:
                                raise ValueError("v1 table whitelist")
                    original("m7/sampling-v1/"+path.name,path)
            for path in sorted((A/"do-publikacji").glob("audyt-*.json")):
                original("m7/sampling-v1/"+path.name,path)
            stop = B/"zachowana-kohorta-stop"
            orig = (stop/"stan-publiczny-stop.zip").read_bytes()
            if sha(orig) != "370d080d7fbaf4620c3577c7a2c66304d5fe962bc7002ab111b484d694e79878":
                raise ValueError("frozen STOP archive hash mismatch")
            with zipfile.ZipFile(io.BytesIO(orig)) as old:
                if old.testzip() is not None:
                    raise ValueError("STOP ZIP CRC")
                for item in old.namelist():
                    path = PurePosixPath(item)
                    data = old.read(item)
                    prefix = "m7/full-v3-stop/"
                    if item in ("STOP","manifest.json"):
                        put(prefix+item,data)
                        continue
                    if not re.fullmatch(r"journal\.sqlite|lanes/[0-9]+/active-[0-9]+/(cases|ledger)\.sqlite",item):
                        raise ValueError("unknown STOP member " + item)
                    f = tmp/"historical.sqlite"
                    f.write_bytes(data)
                    db = snapshot(f)
                    if path.name == "ledger.sqlite":
                        if tables(db) != LEDGER:
                            raise ValueError("unexpected ledger schema")
                        # These lab nonces and idempotency keys are not required to read effects.
                        for table, column in (("mandates","nonce"),("tx_keys","key")):
                            for rid,value in db.execute('SELECT rowid,"'+column+'" FROM '+table).fetchall():
                                db.execute('UPDATE '+table+' SET "'+column+'"=? WHERE rowid=?',
                                           ("sha256:"+sha(value.encode()),rid))
                        db.commit()
                        put_db(prefix+item,db,LEDGER)
                    else:
                        if not tables(db) <= (JOURNAL if item == "journal.sqlite" else {"info","cases"}):
                            raise ValueError("unexpected frozen table")
                        put(prefix+item,data)
                    db.close()
            original("m7/full-v3-stop/stan-stop.json",stop/"stan-stop.json")

            for root,label,runs in [(A,"sampling",["pilot","pilot-v2"]),
                                    (B,"full",["pilot","pilot-kodek","pomiar-4","pomiar-8"])]:
                for run in runs:
                    base = root/run
                    prefix = f"piloty/{label}/{run}/"
                    original(prefix+"manifest.json",base/"manifest.json")
                    db = snapshot(base/"journal.sqlite")
                    pilots[prefix] = {"closed":db.execute("SELECT coalesce(sum(stop-start),0) FROM done").fetchone()[0],
                                      "attempts":dict(db.execute("select status,count(*) from attempts group by status")),
                                      "open_reports":0}
                    put_db(prefix+"journal.sqlite",db,JOURNAL)
                    db.close()
                    for single in sorted(base.glob("lanes/*/active-*/cases.sqlite")):
                        db = snapshot(single)
                        for idx,val,digest in db.execute("select idx,val,sha from cases"):
                            raw = zlib.decompress(val)
                            if sha(raw) != digest or json.loads(raw)["index"] != idx:
                                raise ValueError("open pilot case integrity")
                            validate_bytes(raw)
                            pilots[prefix]["open_reports"] += 1
                        put_db(prefix+single.relative_to(base).as_posix(),db,{"info","cases"})
                        db.close()
            for root,pattern,label in [(A,"pilot-*.json","sampling"),(A,"audyt-*.json","sampling"),
                                       (B,"pilot*.json","full"),(B,"pomiar-4.json","full"),
                                       (B,"native-checks*.json","full"),(A,"baseline*.json","sampling"),
                                       (B/"test-archiwum","*.json","archiwum"),(B/"test-archiwum-v3","*.json","archiwum"),
                                       (A/"obserwator-lokalny-v1","wynik-*.json","obserwator")]:
                for path in sorted(root.glob(pattern)):
                    original("kontrole/"+label+"/"+path.name,path)
            for path in sorted((A/"laboratorium-kodeka").glob("*")):
                if path.name.endswith((".original.jsonl",".original.m7",".original.decoded")) or path.name=="regression.json":
                    original("kodek/"+path.name,path)
            for path in sorted((H/"walidacja/pelna-2mld/pilot-dysk-moon").glob("*512-pelne.zip")):
                put_nested("piloty/wal/"+path.name,path,re.compile(r"(?:pilot-(?:result|manifest)|round-[1-4]-(?:baseline|writer|both|auth_wal))\.json|round-[1-4]-(?:baseline|writer|both|auth_wal)/(?:reports\.jsonl|records\.bin)"))
            original("piloty/wal/v2-niedomkniety/manifest.json",A/"pilot-dysk-wal-v2/run/pilot-manifest.json")
            db = snapshot(A/"pilot-dysk-wal-v2/run/regression.sqlite")
            put_db("piloty/wal/v2-niedomkniety/regression.sqlite",db,LEDGER)
            db.close()

            for run,pin in EXPECTED.items():
                base = P/run
                prefix = "modele/"+run+"/"
                db = snapshot(base/"progress.sqlite")
                plan = json.loads((base/"plan.json").read_bytes())
                recorded,dbpin = db.execute("select json,hash from plan").fetchone()
                if json.loads(recorded)!=plan or sha(recorded.encode())!=pin or dbpin!=pin:
                    raise ValueError("frozen model plan "+run)
                original(prefix+"plan.json",base/"plan.json")
                keys=[(v["key"],v["name"],v["digest"]) for v in plan["models"]]
                if len(keys)!=3:
                    raise ValueError("model cohort size")
                identities = {}
                for block,start,count,digest in db.execute("select block,start,count,digest from blocks order by block"):
                    f = base/"blocks"/f"{block:06}.jsonl.gz"
                    packed = f.read_bytes()
                    raw = gzip.decompress(packed)
                    validate_bytes(raw)
                    rows = [json.loads(s) for s in raw.splitlines()]
                    if sha(raw)!=digest or len(rows)!=count:
                        raise ValueError("block integrity")
                    for offset,row in enumerate(rows):
                        idx = start+offset
                        if idx in identities or row["idx"]!=idx or sha(row["prompt"].encode())!=row["hash"]:
                            raise ValueError("prompt integrity")
                        identities[idx] = row["id"]
                    put(prefix+"blocks/"+f.name,packed)
                journal_cases = {idx:val.hex() for idx,val in db.execute("select idx,case_id from cases")}
                if journal_cases!=identities or len(set(identities.values()))!=len(identities):
                    raise ValueError("frozen identities mismatch")
                if db.execute("select count(*) from (select idx,model from attempts group by idx,model having count(*)<>1)").fetchone()[0]:
                    raise ValueError("duplicate model calls")
                grade = assess(db,keys)
                state,when,block = db.execute("select state,changed,block from run_state").fetchone()
                by_model = {}
                for i,(key,model,digest) in enumerate(keys):
                    cnt = dict(db.execute("select outcome,count(*) from attempts where model=? group by outcome",(i,)))
                    by_model[key] = {"model":model,"digest":digest,"outcomes":cnt,
                                     "raw_responses":db.execute("select count(raw) from attempts where model=?",(i,)).fetchone()[0]}
                finalized,valid,confirmed=db.execute("select finalized,valid,confirmed from triples").fetchone()
                triplets = db.execute("select count(*) from (select idx from attempts group by idx having count(raw)=3)").fetchone()[0]
                models[run]={"plan_pin":pin,"state":state,"state_utc":when,"materialized_inputs":len(identities),
                             "block":block,"per_model":by_model,"full_raw_triplets":triplets,"finalized":finalized,
                             "valid":valid,"confirmed":confirmed,"identity":grade,
                             "without_end":db.execute("select count(*) from attempts where ended is null").fetchone()[0],
                             "sources":{}}
                for module,hashval in plan["source_sha256"].items():
                    name = "million_passive.py" if module=="runner" else module.rsplit(".",1)[-1]+".py"
                    found = False
                    for root in [P/"operacje/project/transakcje",P/"project/transakcje",A/"src/transakcje",B/"src/transakcje"]:
                        f = root/name
                        if not f.exists():
                            continue
                        data=f.read_bytes().replace(b"\r\n",b"\n")
                        if sha(data)!=hashval:
                            continue
                        member="modele/kod/"+hashval+"/"+name
                        if member not in entries:
                            put(member,data)
                        models[run]["sources"][module]=member
                        found=True
                        break
                    if not found:
                        models[run]["sources"][module]={"pin":hashval,"archive":"source already listed by model plan; not found on host"}
                put_db(prefix+"progress.sqlite",db,MODEL)
                db.close()
            index = {"host":"MOON","snapshot_utc":datetime.now(timezone.utc).isoformat(),"models":models,
                     "pilots":pilots,"files":entries,"schemas_reviewed":scanned_sql}
            index_bytes = dump(index)
            arc.writestr("INDEKS.json",index_bytes)
        with zipfile.ZipFile(zpath) as check:
            if check.testzip() is not None or set(check.namelist())!=set(entries)|{"INDEKS.json"}:
                raise ValueError("archive readback or member list")
            for member,meta in entries.items():
                if sha(check.read(member))!=meta["sha256"]:
                    raise ValueError("readback hash "+member)
            if check.read("INDEKS.json")!=index_bytes:
                raise ValueError("index readback")
        zpath.rename(target)
        outside = {**index,"archive":{"name":target.name,"bytes":target.stat().st_size,"sha256":sha(target.read_bytes()),
                                     "members_including_index":len(entries)+1,"index_sha256":sha(index_bytes)}}
        (out/"materialy-uzupelniajace.json").write_bytes(dump(outside))
        print(json.dumps({"archive":outside["archive"],"utc":index["snapshot_utc"],
                          "states":{k:v["state"] for k,v in models.items()}}))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    main(parser.parse_args().destination)
