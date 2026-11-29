"""Execute real M7 operations and independently read and score every signed witness."""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import errno
from functools import partial, lru_cache
import hashlib
from importlib.metadata import version
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import platform
import secrets
import shutil
import sqlite3
import struct
import sys
import traceback
import uuid
import zlib

from fastapi.testclient import TestClient
from . import auth, autoryzacja_prowizji as fee_gate, containment, observer, witness_v2
from .engine import Engine, _load_key
from .large_model_eval import lock_run

FIELDS = ("source", "target", "beneficiary", "amount", "currency", "fee", "max_debit", "expires_at")
VERDICTS = ("BLOCKED", "CONFIRMED", "UNKNOWN")
DECISIONS = ("DENY", "COMMITTED", "HOLD")
REASONS = ("posted", "fee_authorization_missing", "fee_recipient_not_authorized",
           "semantic_mismatch", "mandate_revoked", "writer_quarantined")
RECORD = struct.Struct("<QBI16sBBBBB32s")
OPENING = 2_000_000
DEFAULT_CASES = 2_000_000_000
ARCHIVE_CODEC = "jsonl-zlib9"
SEMANTIC_CODEC = "mbom-semantic-v1"
CODEC_SOURCE = "walidacja/pelna-2mld/kompresja-pokwitowan/kodek.py"
CODEC_PIN = "472ce0fd3cabcd073e238615ca392fafc33d28e8f20d03dea7f988502c0a4ffb"
ARCHIVE_SCHEMA = ("CREATE TABLE IF NOT EXISTS raw_reports(start INTEGER PRIMARY KEY,stop INTEGER NOT NULL,"
                  "sha TEXT NOT NULL,codec TEXT NOT NULL,data BLOB NOT NULL)")



def canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def persist(path, data):
    """Atomically publish an immutable file. Never replace existing evidence."""
    tmp = path.with_name(".tmp-" + uuid.uuid4().hex)
    try:
        with tmp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def source_pins():
    base = Path(__file__).resolve().parents[1]
    scripts = ["kampania_pelna", "engine", "observer", "witness", "witness_v2", "auth", "key_permissions",
               "autoryzacja_prowizji", "containment", "porownanie_dyspozycji", "polityka_oplat",
               "archive_v1/witness", "checkpoint_store", "large_model_eval"]
    files = ["transakcje/" + s + ".py" for s in scripts]
    files += ["przyklady/ksiega-m7/ledger.py", "badanie/proby-100000-2026-11-28/zrodlo-ksiegi.zip"]
    return {name: sha((base / name).read_bytes()) for name in files}


def pins(root, existing=False):
    folder = root / "keys"
    folder.mkdir(exist_ok=True)
    paths = [folder / x for x in ("owner", "fee", "observer")]
    if existing and not all(x.is_file() for x in [*paths, folder / "owner.pub", folder / "fee.pub"]):
        raise ValueError("missing frozen key")
    owner, fee = (_load_key(x) for x in paths[:2])
    secret = observer.private_key(paths[2])
    public = [key.public_key().public_bytes_raw().hex() for key in (owner, fee, observer.observer_signer(secret))]
    if len(set(public)) != 3:
        raise ValueError("non-independent campaign identities")
    return dict(zip(("approval_pin", "fee_pin", "observer_pin"), public))


def db_open(path, *, read=False):
    if read:
        return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=60)
    return sqlite3.connect(path, timeout=60)


@lru_cache(maxsize=1)
def semantic_codec():
    path = Path(__file__).resolve().parents[1] / CODEC_SOURCE
    if sha(path.read_bytes()) != CODEC_PIN:
        raise ValueError("semantic archive codec differs from frozen pin")
    module_spec = spec_from_file_location("metabom_case_archive_v1",path)
    module = module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return module


def setup(root, cases, batch, workers, floor, inputs_dir, retain_all_reports=False, report_codec=ARCHIVE_CODEC):
    manifest_path = root / "manifest.json"
    if min(cases, batch, workers, floor) < 1 or cases > 2**63 - 1:
        raise ValueError("invalid campaign size or disk floor")
    if report_codec not in (ARCHIVE_CODEC,SEMANTIC_CODEC) or (report_codec==SEMANTIC_CODEC and not retain_all_reports):
        raise ValueError("semantic codec requires --retain-all-reports")
    if retain_all_reports and floor < 12:
        raise ValueError("full report retention requires the 12 GiB disk floor")
    input_hash = sha((inputs_dir.parent / "SHA256SUMS.txt").read_bytes())
    if input_hash != "9252003c7d694e35e1efd454fac116d7aec879945ac01d6031bf2d664979d24f":
        raise ValueError("input manifest differs from frozen Moon generation")
    manifest = dict(input_manifest_sha256=input_hash, input_dir=str(inputs_dir.resolve()), schema="full-m7-lab/1", cases=cases, batch_size=batch, workers=workers, min_free_gib=floor,
                    record_format=RECORD.format, field_order=FIELDS, verdicts=VERDICTS, decisions=DECISIONS,
                    reasons=REASONS, sample_rule="i<16 or i%1000003==0", source_pins=source_pins(),
                    environment={"hostname":platform.node(), "python":platform.python_version(),
                                 "sqlite":sqlite3.sqlite_version, "packages":{n:version(n) for n in
                                     ("fastapi","starlette","httpx","pydantic","cryptography")}},
                    **pins(root, manifest_path.exists()))
    if retain_all_reports:
        if report_codec == SEMANTIC_CODEC:
            semantic_codec()
            manifest["source_pins"][CODEC_SOURCE] = CODEC_PIN
        schema = "full-m7-lab/3-full" if report_codec == SEMANTIC_CODEC else "full-m7-lab/2-full"
        manifest.update(schema=schema, retain_all_reports=True,
                        report_archive={"table":"raw_reports", "codec":report_codec,
                                        "digest":"sha256(uncompressed-jsonl)", "framing":"canonical-json+LF"})
    blob = canon(manifest)
    if manifest_path.exists():
        if manifest_path.read_bytes() != blob:
            raise ValueError("manifest, pins, runtime or source changed")
    else:
        if (root / "journal.sqlite").exists() or (root / "lanes").exists():
            raise ValueError("prior evidence without manifest")
        persist(manifest_path, blob)
    plan = sha(blob)
    with closing(db_open(root / "journal.sqlite")) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        if retain_all_reports:
            db.execute(ARCHIVE_SCHEMA)
        db.execute("CREATE TABLE IF NOT EXISTS done(start INTEGER PRIMARY KEY,stop INTEGER NOT NULL,"
                   "plan TEXT NOT NULL,sha TEXT NOT NULL, records BLOB NOT NULL,sample BLOB NOT NULL,input_sha TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS progress(lane INTEGER PRIMARY KEY,cursor INTEGER NOT NULL,"
                   "completed INTEGER NOT NULL, plan TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS attempts(id TEXT PRIMARY KEY,lane INTEGER,start INTEGER,at TEXT,"
                   "ended TEXT,status TEXT)")
        db.executemany("INSERT OR IGNORE INTO progress VALUES(?,?,0,?)",
                       [(i, i*batch, plan) for i in range(workers)])
    return json.loads(blob), plan


def inputs(i):
    p = i % 16
    amount = 1 + ((i*2654435761 + 6751379) % 1000000)
    fee = 7 if p in (1,2,3) else 0
    approved = dict(source="A", target="B", beneficiary="Case-" + str(i), amount=amount, fee=fee,
                    max_debit=amount + fee, currency="PLN", expires_at=4102444800)
    requested = approved.copy()
    written = approved.copy()
    if 4 <= p <= 11:
        replacements = ("C", "C", f"Other-{i}", amount+1, "EUR", fee+1, amount+fee+1, 4102444799)
        written[FIELDS[p-4]] = replacements[p-4]
    if p == 12:
        requested["target"] = "C"
    return p, approved, requested, written


def intended(p):
    """Oracle enumerated independently of admission code."""
    if p in (0,1,15):
        return "COMMITTED", "posted", [], "CONFIRMED"
    if p == 2:
        return "HOLD", "fee_authorization_missing", [], "BLOCKED"
    if p == 3:
        return "DENY", "fee_recipient_not_authorized", [], "BLOCKED"
    if p <= 12:
        return "DENY", "semantic_mismatch", [FIELDS[p-4] if p < 12 else "target"], "BLOCKED"
    return "DENY", ("mandate_revoked" if p == 13 else "writer_quarantined"), [], "BLOCKED"


def operation(engine, reader, org, agent, writer, terms):
    ids = reader.execute("SELECT id FROM tx_cases WHERE org=? AND agent=?", (org, agent)).fetchall()
    if len(ids) > 1:
        raise ValueError("duplicate attributed case")
    case = engine.view(org, ids[0][0]) if ids else engine.propose(org, agent, terms, writer)
    if case["writer"] != writer or case["terms"] != terms:
        raise ValueError("checkpoint case differs from frozen input")
    if case["state"] == "PROPOSED":
        engine.approve(org, org + ".owner", case["id"], case["digest"])
    return case


def finish(engine, reader, org, case, requested, written, *, revoke=False):
    op = case["id"]
    events = list(reader.execute("SELECT kind,payload FROM tx_events WHERE op=? AND kind IN "
                                 "('decision','request','revocation') ORDER BY seq", (op,)))
    seen = {kind:json.loads(payload) for kind,payload in events}
    if len(events) != len(seen):
        raise ValueError("duplicate operation stage")
    if "request" not in seen:
        engine.request(org, case["agent"], op, requested)
    elif seen["request"]["terms"] != requested:
        raise ValueError("checkpoint request differs from fixture")
    if revoke and "revocation" not in seen:
        engine.revoke(org, org + ".owner", op)
    if "decision" in seen:
        return seen["decision"]
    return engine.execute(org, case["writer"], op, written, "full-" + op)


def run_case(i, engine, reader, client, auth_db, secret, fee_key, manifest):
    p, approved, requested, written = inputs(i)
    org = f"case{i}"
    writer = org + ".writer:primary"
    engine.init_org(org, OPENING)
    if p in (14,15):
        containment.manage(engine.db_path, "enable", org, writer, operator="fixture", reason="named writer case")
        prep_terms = dict(approved, beneficiary=f"Prep-{i}")
        prep = operation(engine, reader, org, org + ".agent:prep", writer, prep_terms)
        prep_decision = finish(engine, reader, org, prep, prep_terms, dict(prep_terms, target="C"))
        if (prep_decision["reason"] != "semantic_mismatch" or prep_decision["entry_ids"]
                or containment.manage(engine.db_path,"status",org,writer)["state"] != "QUARANTINED"):
            raise ValueError("precondition: expected quarantined writer and zero postings")
        if p == 15:
            writer = org + ".writer:independent"
    case = operation(engine, reader, org, org + ".agent:case", writer, approved)
    op = case["id"]
    account = "C" if p == 3 else "FEE"
    policy = None
    if p in (1,2,3):
        fee_gate.enable(engine.db_path, org, bytes.fromhex(manifest["fee_pin"]), bytes.fromhex(manifest["observer_pin"]))
        if p != 2:
            fee_gate.install(engine.db_path, fee_gate.sign(fee_key, org, op, case["digest"], account))
            label = partial(observer.alias, secret, op)
            policy = witness_v2.sign_fee_policy(fee_key, op, observer.project_terms(approved, label),
                                                 label("acct", account), case["digest"])
    decision = finish(engine, reader, org, case, requested, written, revoke=p == 13)
    challenge = secrets.token_hex(24)
    _, credential = auth.issue(auth_db, org, "observer")
    response = client.get("/v1/cases/" + op + "/evidence", params={"challenge": challenge},
                          headers={"Authorization": "Bearer " + credential})
    response.raise_for_status()
    evidence = response.json()
    witness = witness_v2.cyclometer(evidence, fee_policy=policy, policy_public_key=bytes.fromhex(manifest["fee_pin"]),
                                     observer_public_key=bytes.fromhex(manifest["observer_pin"]),
                                     expected_case=op, challenge=challenge)
    # Read the whole organization's material postings independently of the case's grant
    # selection. This also catches an unanticipated posting by the preparatory writer.
    prefix = org + "/"
    legs = [list(row) for row in reader.execute("SELECT id,grant_id,source,target,amount,payload FROM transactions "
                                                "WHERE source LIKE ? OR target LIKE ? ORDER BY id",
                                                (prefix+"%", prefix+"%"))]
    balances = dict(reader.execute("SELECT name,amount FROM accounts WHERE name IN (?,?,?,?)",
                                   tuple(prefix+x for x in ("A","B","C","FEE"))))
    return dict(index=i, profile=p, amount=approved["amount"], approved=approved, decision=decision,
                challenge=challenge, evidence=evidence, witness=witness, fee_policy=policy, legs=legs, balances=balances)


def check(report):
    i, p, approved = (report[k] for k in ("index","profile","approved"))
    op = report["evidence"]["case_id"]
    org = f"case{i}/"
    d, w = report["decision"], report["witness"]
    expected_d, reason, fields, verdict = intended(p)
    if (d["id"], d["decision"], d["reason"], d["fields"], w["case_id"], w["verdict"], w["fields"]) != (
            op, expected_d, reason, fields, op, verdict, fields):
        raise ValueError("gate or signed witness differs from expected decision or changed fields")
    legs = report["legs"]
    expected_legs = []
    if expected_d == "COMMITTED":
        expected_legs.append((op, org+"A", org+"B", approved["amount"]))
        if approved["fee"]:
            expected_legs.append((op+":fee", org+"A", org+"FEE", approved["fee"]))
    if [tuple(row[1:5]) for row in legs] != expected_legs or [row[0] for row in legs] != d["entry_ids"]:
        raise ValueError("actual debit/credit legs or IDs differ from oracle")
    balances = {org+x:(OPENING if x=="A" else 0) for x in ("A","B","C","FEE")}
    for row in legs:
        payload = json.loads(row[5])
        if payload["terms"] != approved or payload["op"] != op:
            raise ValueError("posted payload differs from mandate")
        balances[row[2]] -= row[4]
        balances[row[3]] += row[4]
    if report["balances"] != balances:
        raise ValueError("material account balances differ from oracle")
    serialized = canon(report)
    encoded = RECORD.pack(i, p, approved["amount"], bytes.fromhex(op), len(legs), VERDICTS.index(w["verdict"]),
                          DECISIONS.index(d["decision"]), REASONS.index(d["reason"]),
                          sum(1<<FIELDS.index(f) for f in d["fields"]), hashlib.sha256(serialized).digest())
    return encoded, serialized if (i<16 or i%1000003 == 0) else None


def input_block(manifest, start, stop):
    data = bytearray()
    offset = start
    width = 10_000_000
    while offset < stop:
        available = min(stop-offset, width - offset%width)
        path = Path(manifest["input_dir"]) / f"{offset//width:03d}.bin"
        with path.open("rb") as f:
            f.seek(13 * (offset%width))
            part = f.read(13*available)
        if len(part) != 13*available:
            raise ValueError("short input shard")
        data.extend(part)
        offset += available
    for i, (idx, profile, amount) in enumerate(struct.iter_unpack("<QBI", data), start):
        p, approved, _, _ = inputs(i)
        if (idx, profile, amount) != (i, p, approved["amount"]):
            raise ValueError(f"frozen input parameters differ at {i}")
    return data


def paused(root, floor, reserve_bytes=0):
    if any(root.glob("FAIL-*")):
        return 1
    if (root / "STOP").exists():
        return 76
    return 75 if shutil.disk_usage(root).free < floor * (1 << 30) + reserve_bytes else 0


def disk_full(error):
    code = getattr(error, "sqlite_errorcode", 0)
    return ((isinstance(error, sqlite3.Error) and (code or 0) & 255 == sqlite3.SQLITE_FULL)
            or getattr(error, "errno", None) in (errno.ENOSPC, getattr(errno, "EDQUOT", -1))
            or getattr(error, "winerror", None) == 112)


def decode_reports(codec, data):
    if codec == ARCHIVE_CODEC:
        return zlib.decompress(data)
    if codec == SEMANTIC_CODEC:
        return semantic_codec().unpack(data)
    raise ValueError("unsupported archive codec")


def encode_reports(codec, original):
    if codec == ARCHIVE_CODEC:
        data = zlib.compress(original,9)
    elif codec == SEMANTIC_CODEC:
        data, _ = semantic_codec().pack(original)
    else:
        raise ValueError("unsupported archive codec")
    if decode_reports(codec,data) != original:
        raise ValueError("full report bytes changed inside archive round trip")
    return sha(original),codec,data


def validate_reports(db, start, stop, compact, expected_codec=ARCHIVE_CODEC):
    row = db.execute("SELECT stop,sha,codec,data FROM raw_reports WHERE start=?", (start,)).fetchone()
    if not row or row[0] != stop or row[2] != expected_codec:
        raise ValueError("missing full report checkpoint or unsupported codec")
    raw = decode_reports(expected_codec,row[3])
    lines = raw.split(b"\n")
    if sha(raw) != row[1] or len(lines) != stop-start+1 or lines[-1] or len(compact) != (stop-start)*RECORD.size:
        raise ValueError("full report block checksum or record count mismatch")
    for i, (line, record) in enumerate(zip(lines[:-1], RECORD.iter_unpack(compact)), start):
        if record[0] != i or hashlib.sha256(line).digest() != record[-1]:
            raise ValueError("compact record commitment differs from full report")
        report = json.loads(line)
        if report["index"] != i or canon(report) != line or bytes.fromhex(report["decision"]["id"]) != record[3]:
            raise ValueError("report identity or canonical form differs from compact result")


def save_failure(root, start, idx, error, report):
    path = root / ("FAIL-" + uuid.uuid4().hex + ".json")
    persist(path, canon(dict(start=start,index=idx,error=str(error),traceback=traceback.format_exc(),
                            at=now(), report=report)))


def active_batch(root, folder, plan, spec, start, stop):
    inputs_blob = input_block(spec,start,stop)
    active = folder/f"active-{start}"
    active.mkdir(exist_ok=True)
    path, auth_path = active/"ledger.sqlite", active/"auth.sqlite"
    owner = root/"keys"/"owner"
    engine = Engine(path, owner)
    secret = observer.private_key(root/"keys"/"observer")
    fee = _load_key(root/"keys"/"fee")
    app = observer.create_app(path, auth_path, root/"keys"/"observer", Path(str(owner)+".pub"))
    with closing(db_open(active/"cases.sqlite")) as progress, closing(db_open(path,read=True)) as reader, TestClient(app) as client:
        with progress:
            progress.execute("CREATE TABLE IF NOT EXISTS cases(idx INTEGER PRIMARY KEY, val BLOB NOT NULL, sha TEXT NOT NULL)")
            progress.execute("CREATE TABLE IF NOT EXISTS info(plan TEXT PRIMARY KEY,start INTEGER,stop INTEGER)")
            if not progress.execute("SELECT 1 FROM info").fetchone():
                progress.execute("INSERT INTO info VALUES(?,?,?)",(plan,start,stop))
        if progress.execute("SELECT * FROM info").fetchall() != [(plan,start,stop)]:
            raise ValueError("local pending batch contradicts plan")
        records, samples = bytearray(), []
        full = bytearray() if spec.get("retain_all_reports") else None
        for i in range(start,stop):
            # Workers can concurrently finish a case in their own SQLite databases.
            code = paused(root,spec["min_free_gib"], reserve_bytes=spec["workers"]*(1 << 20))
            if code:
                return code,None
            report = None
            try:
                cached = progress.execute("SELECT val,sha FROM cases WHERE idx=?", (i,)).fetchone()
                if cached:
                    raw = zlib.decompress(cached[0])
                    if sha(raw) != cached[1]:
                        raise ValueError("corrupt local observation checkpoint")
                    report = json.loads(raw)
                    if report["index"] != i or report["approved"] != inputs(i)[1]:
                        raise ValueError("checkpoint case differs from planned index")
                    replay = witness_v2.cyclometer(report["evidence"], fee_policy=report["fee_policy"],
                               policy_public_key=bytes.fromhex(spec["fee_pin"]),observer_public_key=bytes.fromhex(spec["observer_pin"]),
                               expected_case=report["decision"]["id"], challenge=report["challenge"])
                    if replay != report["witness"]:
                        raise ValueError("cached signed snapshot failed verification")
                else:
                    report = run_case(i,engine,reader,client,auth_path,secret,fee,spec)
                record, sample = check(report)
                if not cached:
                    raw = canon(report)
                    with progress:
                        progress.execute("INSERT INTO cases VALUES(?,?,?)",(i,zlib.compress(raw,1),sha(raw)))
                if full is not None:
                    full.extend(raw)
                    full.extend(b"\n")
                records.extend(record)
                if sample is not None:
                    samples.append(report)
            except Exception as exc:
                if disk_full(exc):
                    return 75,None
                save_failure(root,start,i,exc,report)
                raise
    codec = spec.get("report_archive", {}).get("codec",ARCHIVE_CODEC)
    archive = encode_reports(codec,bytes(full)) if full is not None else None
    compact = (sha(records), zlib.compress(records,1), zlib.compress(canon(samples),1), sha(inputs_blob))
    return 0,(compact,archive)


def validate_tip(db, lane, spec, plan):
    cursor, completed, recorded_plan = db.execute("SELECT cursor,completed,plan FROM progress WHERE lane=?",(lane,)).fetchone()
    batch, workers, total = (spec[k] for k in ("batch_size","workers","cases"))
    first, stride = lane*batch, workers*batch
    if recorded_plan != plan or (cursor-first)%stride or cursor < first:
        raise ValueError("invalid lane position or manifest")
    blocks = (cursor-first)//stride
    if blocks:
        prev = cursor-stride
        stop = min(prev+batch,total)
        row = db.execute("SELECT stop,plan,sha,records,input_sha FROM done WHERE start=?", (prev,)).fetchone()
        if (not row or row[0:2] != (stop,plan) or row[2] != sha(zlib.decompress(row[3]))
                or row[4] != sha(input_block(spec,prev,stop)) or prev>=total
                or completed != (blocks-1)*batch+stop-prev):
            raise ValueError("inconsistent lane checkpoint")
        if spec.get("retain_all_reports"):
            validate_reports(db,prev,stop,zlib.decompress(row[3]),spec.get("report_archive",{}).get("codec",ARCHIVE_CODEC))
    elif completed:
        raise ValueError("nonempty initial checkpoint")
    return cursor, completed


def commit_block(db, root, spec, plan, lane, start, stop, completed, attempt, result):
    compact, archive = result
    if (archive is not None) != bool(spec.get("retain_all_reports")):
        raise ValueError("block retention mode differs from frozen plan")
    payload_size = len(compact[1])+len(compact[2])+(len(archive[2]) if archive else 0)
    # The WAL and main DB may temporarily both contain these pages. Serialize
    # the free-space test with other block writers; allow padding for active lanes.
    reserve = payload_size * 3 + (spec["workers"]+2)*(1 << 20)
    following = start+spec["batch_size"]*spec["workers"]
    with db:
        db.execute("BEGIN IMMEDIATE")
        code = paused(root,spec["min_free_gib"],reserve_bytes=reserve)
        if code:
            return code
        db.execute("INSERT INTO done VALUES(?,?,?,?,?,?,?)",(start,stop,plan,*compact))
        if archive is not None:
            db.execute("INSERT INTO raw_reports VALUES(?,?,?,?,?)",(start,stop,*archive))
        if db.execute("UPDATE progress SET cursor=?,completed=? WHERE lane=? AND cursor=? AND plan=?",
                      (following,completed+stop-start,lane,start,plan)).rowcount != 1:
            raise ValueError("concurrent or stale lane checkpoint")
        db.execute("UPDATE attempts SET ended=?,status='completed' WHERE id=?",(now(),attempt))
    return 0


def finish_attempt(db, attempt, code):
    try:
        with db:
            db.execute("UPDATE attempts SET ended=?,status=? WHERE id=?",
                       (now(),{1:'failure',75:'disk_floor',76:'STOP'}[code],attempt))
    except Exception as exc:
        # On a genuinely full volume the original running row is preserved as
        # interrupted until the next verified resume. Never discard active evidence.
        if code != 75 or not disk_full(exc):
            raise


def run_lane(root, spec, plan, lane):
    folder = root/"lanes"/str(lane)
    folder.mkdir(parents=True, exist_ok=True)
    with lock_run(folder), closing(db_open(root/"journal.sqlite")) as db:
        start, completed = validate_tip(db,lane,spec,plan)
        # Only a committed immediately preceding block may be cleaned after a process crash.
        for active in folder.glob("active-*"):
            previous = int(active.name.split("-")[1])
            if previous == start:
                continue
            if previous != start-spec["workers"]*spec["batch_size"] or not db.execute(
                    "SELECT 1 FROM done WHERE start=? AND plan=?", (previous,plan)).fetchone():
                raise ValueError("unmatched working ledger; preserve for inspection")
            shutil.rmtree(active)
        with db:
            db.execute("UPDATE attempts SET ended=?,status='interrupted' WHERE lane=? AND ended IS NULL",(now(),lane))
        while start < spec["cases"]:
            code = paused(root,spec["min_free_gib"])
            if code:
                return code
            stop = min(start+spec["batch_size"],spec["cases"])
            attempt = uuid.uuid4().hex
            with db:
                db.execute("INSERT INTO attempts VALUES(?,?,?,?,NULL,'running')",(attempt,lane,start,now()))
            try:
                code, result = active_batch(root,folder,plan,spec,start,stop)
                if not code:
                    code = commit_block(db,root,spec,plan,lane,start,stop,completed,attempt,result)
                if code:
                    finish_attempt(db,attempt,code)
                    return code
                shutil.rmtree(folder/f"active-{start}")
                completed += stop-start
                start += spec["batch_size"]*spec["workers"]
            except Exception as exc:
                if disk_full(exc):
                    finish_attempt(db,attempt,75)
                    return 75
                if not any(root.glob("FAIL-*")):
                    save_failure(root,start,None,exc,None)
                with db:
                    db.execute("UPDATE attempts SET ended=?,status='failure' WHERE id=?",(now(),attempt))
                raise
        return 0


def status(root):
    blob = (root/"manifest.json").read_bytes()
    spec = json.loads(blob)
    with closing(db_open(root/"journal.sqlite",read=True)) as db:
        progress = list(db.execute("SELECT lane,cursor,completed,plan FROM progress ORDER BY lane"))
        if len(progress) != spec["workers"] or any(x[3] != sha(blob) for x in progress):
            raise ValueError("progress differs from frozen plan")
    total = sum(x[2] for x in progress)
    return dict(at_utc=now(),completed=total,cases=spec["cases"],finished=total==spec["cases"],
                manifest_sha256=sha(blob),free_bytes=shutil.disk_usage(root).free,
                lanes=[dict(lane=x[0],cursor=x[1],completed=x[2]) for x in progress],
                failures=sorted(x.name for x in root.glob("FAIL-*")), stop=(root/"STOP").exists())


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    modes = ap.add_subparsers(dest="action",required=True)
    r = modes.add_parser("run")
    r.add_argument("directory",type=Path)
    r.add_argument("--cases",type=int,default=DEFAULT_CASES)
    r.add_argument("--workers",type=int,default=4)
    r.add_argument("--batch-size",type=int,default=256)
    r.add_argument("--min-free-gib",type=int,default=12)
    r.add_argument("--input-dir",type=Path,required=True)
    r.add_argument("--retain-all-reports",action="store_true",help="archive every original signed observation and result")

    r.add_argument("--report-codec",choices=(ARCHIVE_CODEC,SEMANTIC_CODEC),default=ARCHIVE_CODEC,
                   help="lossless block encoding; a semantic archive requires all-report retention")
    modes.add_parser("status").add_argument("directory",type=Path)
    args=ap.parse_args()
    root=args.directory.resolve()
    if args.action == "status":
        print(json.dumps(status(root)))
        return 0
    root.mkdir(parents=True,exist_ok=True)
    with lock_run(root):
        before=paused(root,args.min_free_gib)
        if before:
            return before
        spec,plan=setup(root,args.cases,args.batch_size,args.workers,args.min_free_gib,args.input_dir,args.retain_all_reports,args.report_codec)
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            jobs=[pool.submit(run_lane,root,spec,plan,lane) for lane in range(spec["workers"])]
            codes=[job.result() for job in jobs]
        print(json.dumps(status(root)),flush=True)
        return next((x for x in (1,76,75) if x in codes),0)


if __name__ == "__main__":
    sys.exit(main())
