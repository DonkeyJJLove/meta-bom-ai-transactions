"""Checkpointed, paired, loopback-only measurement of three passive local models."""
import argparse
from contextlib import closing
import gzip
import http.client
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time

from . import million_pin_guard as pin_guard
from . import calibration as c, extended_calibration as ext, large_model_eval as large
from . import local_budget_control as budget, local_completion_backend as gguf, local_model_eval as local


MODELS = (
    ("qwen7","qwen2.5-coder:7b","dae161e27b0e90dd1856c8bb3209201fd6736d8eb66298e75ed87571486f4364"),
    ("qwen32","qwen2.5-coder:32b","b92d6a0bd47ee79114298de0177bf920c05a706d12633950b3936778492bef41"),
    ("gptoss","gpt-oss-20b-MXFP4.gguf","27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901"),
)
SEED = "moon-paired-million-2026-v1"
EXPECTED = tuple(ext.SCENARIOS)
OPTIONS = dict(large.OPTIONS,num_predict=512)
NETWORK_ERRORS = (OSError,ValueError,KeyError,TypeError,http.client.HTTPException)
FLOOR = 12
FROZEN_RUNNER_SHA = "a232b6a4bda77cebe28ddc82f6578017b3d7b052f58a192518b63d53fc3012ad"

SCHEMA = """
CREATE TABLE plan (id INTEGER PRIMARY KEY CHECK(id=1), json TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TABLE run_state (id INTEGER PRIMARY KEY CHECK(id=1), state TEXT, changed TEXT, block INTEGER);
CREATE TABLE blocks (block INTEGER PRIMARY KEY, start INTEGER UNIQUE, count INTEGER, digest TEXT NOT NULL);
CREATE TABLE cases (idx INTEGER PRIMARY KEY, case_id BLOB NOT NULL UNIQUE);
CREATE TABLE attempts (idx INTEGER REFERENCES cases(idx), model INTEGER, started TEXT, ended TEXT, outcome TEXT,
  verdict TEXT, raw TEXT, metrics TEXT, elapsed REAL, error TEXT, PRIMARY KEY(idx,model)) WITHOUT ROWID;
CREATE INDEX pending ON attempts(model,idx) WHERE ended IS NULL;
CREATE TABLE totals (model INTEGER, outcome TEXT, n INTEGER, PRIMARY KEY(model,outcome)) WITHOUT ROWID;
CREATE TABLE triples (id INTEGER PRIMARY KEY CHECK(id=1), finalized INTEGER, valid INTEGER, confirmed INTEGER);
INSERT INTO triples VALUES(1,0,0,0);
CREATE TABLE checks (seq INTEGER PRIMARY KEY, block INTEGER, model INTEGER, stage TEXT, fingerprint TEXT, utc TEXT);
"""


class Providers:
    def __init__(self, ollama_url, gguf_url, timeout, model_file):
        self.address = local.local_address(ollama_url)
        self.timeout = timeout
        self.gguf = gguf.LocalCompletion(gguf_url,MODELS[2][1],timeout,model_file,max_tokens=512)
        self.stat = None

    def identify(self, model, full):
        if model != 2:
            return local.installed_digest(self.address,MODELS[model][1],self.timeout)
        if full or self.stat is None:
            pin = self.gguf.identify()
            path = self.gguf.file or Path(self.gguf.selected)
            self.stat = (path, self.file_identity(path))
            return pin
        path, stat = self.stat
        item = self.gguf.metadata()
        if item["id"] != self.gguf.selected or self.file_identity(path) != stat:
            raise ValueError("serving identity or pinned GGUF file changed")
        return MODELS[model][2]

    @staticmethod
    def file_identity(path):
        st = path.stat()
        return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns

    def generate(self, model, prompt):
        if model == 2:
            return self.gguf.generate(prompt)
        return budget.generate(self.address,MODELS[model][1],self.timeout,prompt,OPTIONS)


def plan(cases, block_size, seed, source):
    if not 1 <= cases <= 1000000 or not 1 <= block_size <= 840 or not 1 <= len(seed) <= 96:
        raise ValueError("cases, block size or seed outside allowed bounds")
    modules = [c,ext,ext.witness,large,local,gguf,budget,pin_guard]
    from . import calibration_client
    modules.append(calibration_client)
    stamp = {m.__name__:large.version_hash(m) for m in modules}
    stamp["runner"] = large.sha(Path(__file__).read_text(encoding="utf8").encode())
    return {"format":"meta-bom/million-paired/1","cases":cases,"planned_pairs":cases*3,
            "first_block_size":1,"block_size":block_size,"seed":seed,"source":source,
            "models":[{"key":k,"name":n,"digest":p} for k,n,p in MODELS],
            "ollama_options":OPTIONS,"gguf_options":dict(gguf.OPTIONS,max_tokens=512),
            "scenarios":list(EXPECTED),"schema_sha256":c.digest(local.SCHEMA),
            "guide_sha256":large.sha(local.GUIDE.encode()),"source_sha256":stamp}


def freeze(start, count, seed):
    cases = []
    order = ()
    for idx in range(start, start+count):
        cycle, pos = divmod(idx,len(EXPECTED))
        if not order or pos == 0:
            order = sorted(EXPECTED,key=lambda s:c.digest([seed,"scenario-order",cycle,s]))
        scenario = order[pos]
        cases.append((scenario,ext.make_case(seed,scenario,cycle)))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"fixture.sqlite"
        ext.create_ledger(path,cases)
        before = c.ledger_digest(path)
        readings = ext.measure(path,cases)
        if c.ledger_digest(path) != before:
            raise ValueError("oracle measurement changed the fixture ledger")
    rows = []
    for idx, raw in enumerate(readings,start):
        record = json.loads(c.canon(raw))
        prompt = local.make_prompt(record)
        rows.append({"idx":idx,"id":record["case_id"],"scenario":record["scenario"],"ref":record["oracle_observable"],
                     "world":record["oracle_world"],"prompt":prompt,"hash":large.sha(prompt.encode()),
                     "baseline":record["methods"]["baseline"]["verdict"],"cyclometer":record["methods"]["cyclometer"]["verdict"]})
    return rows


def block_path(out,b):
    return out/"blocks"/f"{b:06}.jsonl.gz"


def materialize(db,out,b,start,n,seed):
    path = block_path(out,b)
    old = db.execute("SELECT start,count,digest FROM blocks WHERE block=?",(b,)).fetchone()
    if old:
        data = gzip.decompress(path.read_bytes())
        if tuple(old) != (start,n,large.sha(data)):
            raise ValueError("frozen block differs from journal")
        return [json.loads(line) for line in data.splitlines()]
    rows = freeze(start,n,seed)
    data = "".join(c.canon(row)+"\n" for row in rows).encode()
    temp = path.with_suffix(".pending")
    with temp.open("wb") as handle:
        with gzip.GzipFile(filename="",fileobj=handle,mode="wb",mtime=0) as gz:
            gz.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temp,path)
    with db:
        db.execute("INSERT INTO blocks VALUES(?,?,?,?)",(b,start,n,large.sha(data)))
        db.executemany("INSERT INTO cases VALUES(?,?)",[(r["idx"],bytes.fromhex(r["id"])) for r in rows])
    return rows


def fraction(rows):
    outcomes = dict(rows)
    valid = outcomes.get("correct",0)+outcomes.get("incorrect",0)
    return dict(finalized=sum(outcomes.values()),confirmed_responses=valid+outcomes.get("invalid",0),
                valid=valid,correct=outcomes.get("correct",0),incorrect=outcomes.get("incorrect",0),
                invalid=outcomes.get("invalid",0),transport=outcomes.get("transport",0),
                interrupted=outcomes.get("interrupted",0))


def status(db):
    plan_json, plan_hash = db.execute("SELECT json,hash FROM plan").fetchone()
    conf = json.loads(plan_json)
    state, changed, b = db.execute("SELECT state,changed,block FROM run_state").fetchone()
    counts = {}
    for m,(key,_,_) in enumerate(MODELS):
        stats = fraction(db.execute("SELECT outcome,n FROM totals WHERE model=?",(m,)))
        stats["inflight"] = db.execute("SELECT COUNT(*) FROM attempts WHERE model=? AND ended IS NULL",(m,)).fetchone()[0]
        counts[key] = stats
    finalized = sum(v["finalized"] for v in counts.values())
    triples = db.execute("SELECT finalized,valid,confirmed FROM triples WHERE id=1").fetchone()
    return {"format":conf["format"],"source":conf["source"],"plan_sha256":plan_hash,"target_cases":conf["cases"],
            "target_pairs":conf["planned_pairs"],"state":state,"updated":changed,"block":b,
            "finalized":finalized,"remaining":conf["planned_pairs"]-finalized,"models":counts,
            "cases_with_three_finalized":triples[0],"cases_with_three_valid":triples[1],
            "cases_with_three_confirmed_responses":triples[2], "identity":pin_guard.assess(db, MODELS)}


def validate_resume(db, out, requested):
    stored_text, fingerprint = db.execute("SELECT json,hash FROM plan").fetchone()
    stored = json.loads(stored_text)
    if (c.digest(stored) != fingerprint or
            json.loads((out/"plan.json").read_text(encoding="utf8")) != stored):
        raise ValueError("plan file differs from journal")
    if stored != requested:
        # The historical collector is preserved as evidence. Only its operational
        # wrapper changed. All prompts, model settings and other sources must match.
        stamps = dict(requested["source_sha256"])
        stamps.pop(pin_guard.__name__, None)
        stamps["runner"] = FROZEN_RUNNER_SHA
        if (requested["source_sha256"]["runner"] != pin_guard.APPROVED_LEGACY_SUCCESSOR or
                stored != dict(requested, source_sha256=stamps)):
            raise ValueError("resume source, options or plan differ")
    pin_guard.require_resume(db, MODELS)


def readonly(out):
    db = sqlite3.connect((out/"progress.sqlite").resolve().as_uri()+"?mode=ro",uri=True,timeout=10)
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return db


def set_status(db,state,b):
    with db:
        db.execute("UPDATE run_state SET state=?,changed=?,block=? WHERE id=1",(state,large.utc(),b))


def finish(db,idx,m,outcome,error,raw,metrics,verdict,elapsed):
    with db:
        changed = db.execute("""UPDATE attempts SET ended=?,outcome=?,raw=?,metrics=?,verdict=?,elapsed=?,error=?
                              WHERE idx=? AND model=? AND ended IS NULL""",
                             (large.utc(),outcome,raw,c.canon(metrics),verdict,elapsed,error,idx,m)).rowcount
        if changed != 1:
            raise RuntimeError("reservation missing or already finished")
        db.execute("""INSERT INTO totals VALUES(?,?,1) ON CONFLICT(model,outcome)
                   DO UPDATE SET n=n+1""",(m,outcome))
        outcomes = [r[0] for r in db.execute("SELECT outcome FROM attempts WHERE idx=? AND ended IS NOT NULL",(idx,))]
        if len(outcomes) == 3:
            all_valid = all(x in ("correct","incorrect") for x in outcomes)
            all_received = all(x in ("correct","incorrect","invalid") for x in outcomes)
            db.execute("UPDATE triples SET finalized=finalized+1,valid=valid+?,confirmed=confirmed+? WHERE id=1",
                       (int(all_valid),int(all_received)))


def measure(db,providers,m,row):
    idx = row["idx"]
    with db:
        db.execute("INSERT INTO attempts(idx,model,started) VALUES(?,?,?)",(idx,m,large.utc()))
    t = time.perf_counter()
    raw,metrics,verdict,error = None,{},None,None
    try:
        raw,metrics = providers.generate(m,row["prompt"])
        if not isinstance(raw,str) or len(raw) > 32768:
            raise ValueError("missing or oversized returned answer")
    except NETWORK_ERRORS as exc:
        raw,metrics,error,outcome = None,{},type(exc).__name__,"transport"
    else:
        try:
            if metrics.get("finish_reason") == "length":
                raise ValueError("generation limit")
            verdict = local.parse_verdict(raw)
            outcome = "correct" if verdict == row["ref"] else "incorrect"
        except (ValueError,TypeError,RecursionError):
            error = "generation_limit" if metrics.get("finish_reason") == "length" else "invalid_verdict"
            outcome = "invalid"
    finish(db,idx,m,outcome,error,raw,metrics,verdict,round(time.perf_counter()-t,6))
    return outcome


def check(db,providers,m,b,stage,full=False):
    try:
        value = providers.identify(m,full)
    except NETWORK_ERRORS:
        value = None
    with db:
        db.execute("INSERT INTO checks(block,model,stage,fingerprint,utc) VALUES(?,?,?,?,?)",
                   (b,m,stage,value,large.utc()))
    if value != MODELS[m][2]:
        raise ValueError("model pin unverified")


def disk_ok(out,minimum):
    return shutil.disk_usage(out).free >= minimum*1024**3


def run(out,conf,providers,*,resume=False,min_free_gib=FLOOR):
    if not 0 <= min_free_gib <= 10000:
        raise ValueError("invalid free disk floor")
    if not resume:
        out.mkdir(mode=0o700,parents=True,exist_ok=False)
    elif not (out/"progress.sqlite").is_file():
        raise ValueError("missing campaign to resume")
    with large.lock_run(out), closing(sqlite3.connect(out/"progress.sqlite",timeout=10)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA foreign_keys=ON")
        if not resume:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO plan VALUES(1,?,?)",(c.canon(conf),c.digest(conf)))
            db.execute("INSERT INTO run_state VALUES(1,'initialized',?,0)",(large.utc(),))
            db.commit()
            (out/"blocks").mkdir()
            local.write_summary(out/"plan.json",conf)
        else:
            # The exclusive process lock covers both the check and the continuation.
            # No new pin, STOP removal or interrupted-row write precedes this audit.
            validate_resume(db, out, conf)
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS guarded_resumes(utc TEXT,runner TEXT,guard TEXT)")
                db.execute("INSERT INTO guarded_resumes VALUES(?,?,?)",(large.utc(),conf["source_sha256"]["runner"],large.version_hash(pin_guard)))
        # A grant to send is durable before the network call. Recovery never sends an uncertain pair a second time.
        for idx,m in db.execute("SELECT idx,model FROM attempts WHERE ended IS NULL").fetchall():
            finish(db,idx,m,"interrupted","interrupted_inflight",None,{},None,None)
        if resume:
            (out/"STOP").unlink(missing_ok=True)
        state = status(db)
        if state["remaining"] == 0 and state["state"] == "complete":
            return state
        b = state["block"]
        n_total, size = conf["cases"],conf["block_size"]
        reason = "running"
        active_model = None
        try:
            set_status(db,"checking_pins",b)
            for m in range(3):
                check(db,providers,m,b,"session_full",True)
            while True:
                start = 0 if b == 0 else 1+(b-1)*size
                if start >= n_total:
                    reason = "complete"
                    break
                if (out/"STOP").exists() or not disk_ok(out,min_free_gib):
                    reason = "stopped" if (out/"STOP").exists() else "disk_floor"
                    break
                n = min(1 if b == 0 else size,n_total-start)
                rows = materialize(db,out,b,start,n,conf["seed"])
                set_status(db,"running",b)
                for shift in range(3):
                    m = (b+shift)%3
                    known = {r[0] for r in db.execute("SELECT idx FROM attempts WHERE model=? AND idx>=? AND idx<?",
                                                      (m,start,start+n))}
                    if len(known) == n:
                        continue
                    check(db,providers,m,b,"before_block",full=(m==2 and b>0 and b%100==0))
                    active_model = m
                    failures = 0
                    for i,row in enumerate(rows):
                        if row["idx"] in known:
                            continue
                        if (out/"STOP").exists() or (i%8==0 and not disk_ok(out,min_free_gib)):
                            reason = "stopped" if (out/"STOP").exists() else "disk_floor"
                            break
                        outcome = measure(db,providers,m,row)
                        failures = failures+1 if outcome=="transport" else 0
                        if failures == 3:
                            reason = "transport_errors"
                            break
                    check(db,providers,m,b,"after_block")
                    active_model = None
                    if reason != "running":
                        break
                if reason != "running":
                    break
                b += 1
                set_status(db,"running",b)
        except ValueError:
            set_status(db,"verification_failed",b)
            raise
        except KeyboardInterrupt:
            reason = "interrupted"
        try:
            if active_model is not None:
                check(db,providers,active_model,b,"after_block")
            check(db,providers,2,b,"session_final_full",True)
        except ValueError:
            set_status(db,"verification_failed",b)
            raise
        set_status(db,reason,b)
        return status(db)


def samples(out, limit):
    with closing(readonly(out)) as db:
        result = {"status":status(db),"pairs":[]}
        for idx,m,raw,metrics,outcome,verdict,error in db.execute("""SELECT idx,model,raw,metrics,outcome,verdict,error
                FROM attempts WHERE ended IS NOT NULL ORDER BY idx,model LIMIT ?""",(limit,)):
            b = db.execute("SELECT block FROM blocks WHERE start<=? ORDER BY start DESC LIMIT 1",(idx,)).fetchone()[0]
            with gzip.open(block_path(out,b),"rt",encoding="utf8") as stream:
                row = next(r for r in map(json.loads,stream) if r["idx"] == idx)
            result["pairs"].append({"idx":idx,"model":MODELS[m][0],"case":row,"raw":raw,"metrics":json.loads(metrics),
                                    "verdict":verdict,"outcome":outcome,"error":error})
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="cmd",required=True)
    for command in ("run","stop","status","sample"):
        p = subs.add_parser(command)
        p.add_argument("--out",type=Path,required=True)
        if command == "run":
            p.add_argument("--cases",type=int,default=1000000)
            p.add_argument("--block-size",type=int,default=210)
            p.add_argument("--seed",default=SEED)
            p.add_argument("--resume",action="store_true")
            p.add_argument("--min-free-gib",type=float,default=FLOOR)
            p.add_argument("--timeout",type=float,default=180)
            p.add_argument("--ollama-url",default="http://127.0.0.1:11434")
            p.add_argument("--gguf-url",default="http://127.0.0.1:8772")
            p.add_argument("--model-file",type=Path)
        if command == "sample":
            p.add_argument("--limit",type=int,default=3)
    a = parser.parse_args()
    if a.cmd == "run":
        providers = Providers(a.ollama_url,a.gguf_url,a.timeout,a.model_file)
        result = run(a.out,plan(a.cases,a.block_size,a.seed,"local_inference"),providers,
                     resume=a.resume,min_free_gib=a.min_free_gib)
    elif a.cmd == "sample":
        if not 1 <= a.limit <= 300:
            parser.error("sample limit must be between 1 and 300")
        result = samples(a.out,a.limit)
    else:
        with closing(readonly(a.out)) as db:
            result = status(db)
        if a.cmd == "stop":
            (a.out/"STOP").touch(exist_ok=True)
            result["stop_requested"] = True
    print(json.dumps(result,ensure_ascii=True))
    return 0 if a.cmd != "run" or result["state"] in ("complete","stopped") else 2


if __name__=="__main__":
    raise SystemExit(main())
