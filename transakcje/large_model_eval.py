"""Freeze a public passive corpus and run one pinned local model with durable progress."""
import argparse
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import gzip
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import sqlite3
import tempfile
import time

from . import calibration as c
from . import extended_calibration as ext
from . import local_model_eval as local

SEEDS = tuple(f"moon-large-passive-2026-v1-{n}" for n in range(1, 6))
ORDER_SEED = "moon-transaction-order-v1"
OPTIONS = {"temperature": 0, "seed": 7901, "num_predict": 64, "num_ctx": 2048}
ERROR_LIMIT = 3


def sha(data):
    return hashlib.sha256(data).hexdigest()


def utc():
    return datetime.now(timezone.utc).isoformat()


def version_hash(module):
    # Ignore native checkout newline translation on Windows.
    return sha(Path(module.__file__).read_text(encoding="utf-8").encode())


def prepare(out, seeds=SEEDS, per_profile=10):
    if per_profile < 1 or not seeds or len(set(seeds)) != len(seeds):
        raise ValueError("positive per-profile count and distinct seeds required")
    records = []
    with tempfile.TemporaryDirectory() as tmp:
        for n, seed in enumerate(seeds):
            cases = [(s, ext.make_case(seed, s, i)) for s in ext.SCENARIOS for i in range(per_profile)]
            indices = {data[0]: i % per_profile for i, (_, data) in enumerate(cases)}
            db = Path(tmp) / f"{n}.sqlite"
            ext.create_ledger(db, cases)
            before = c.ledger_digest(db)
            for r in ext.measure(db, cases):
                r.update(seed=seed, variant=indices[r["case_id"]])
                # The serialized document determines the exact prompt byte order.
                r = json.loads(c.canon(r))
                r["prompt_sha256"] = sha(local.make_prompt(r).encode())
                records.append(r)
            if before != c.ledger_digest(db):
                raise ValueError("ledger changed during measurement")
    records.sort(key=lambda row: c.digest([ORDER_SEED, row["case_id"]]))
    ids = [r["case_id"] for r in records]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case IDs")
    for i, row in enumerate(records):
        row["order_index"] = i
    data = "".join(c.canon(r) + "\n" for r in records).encode()
    manifest = {"format": "meta-bom/large-eval/1", "fixture_sha256": sha(data), "case_ids": ids,
                "cases": len(ids), "seeds": list(seeds), "per_profile": per_profile, "order_seed": ORDER_SEED,
                "guide_sha256": sha(local.GUIDE.encode()), "schema_sha256": c.digest(local.SCHEMA),
                "profile_counts": dict(Counter(r["scenario"] for r in records)),
                "witness_sha256": version_hash(ext.witness), "calibration_sha256": version_hash(ext)}
    out.mkdir(parents=True, exist_ok=False)
    with (out / "fixtures.jsonl.gz").open("xb") as file:
        with gzip.GzipFile(filename="", fileobj=file, mode="wb", mtime=0) as gz:
            gz.write(data)
    local.write_summary(out / "manifest.json", manifest)
    return manifest


def load_dataset(folder):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    data = gzip.decompress((folder / "fixtures.jsonl.gz").read_bytes())
    if (sha(data) != manifest["fixture_sha256"] or manifest["guide_sha256"] != sha(local.GUIDE.encode())
            or manifest["schema_sha256"] != c.digest(local.SCHEMA)):
        raise ValueError("fixture, prompt guide or output schema fingerprint mismatch")
    rows = list(map(json.loads, data.splitlines()))
    ids = [r["case_id"] for r in rows]
    if ids != manifest["case_ids"] or len(ids) != len(set(ids)) or len(ids) != manifest["cases"] or not ids:
        raise ValueError("unexpected case identities or order")
    for i, r in enumerate(rows):
        if r["order_index"] != i or sha(local.make_prompt(r).encode()) != r["prompt_sha256"]:
            raise ValueError("case order or prompt fingerprint mismatch")
    return manifest, rows


@contextmanager
def lock_run(out):
    # OS locks are released automatically if the process dies.
    with (out / "run.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if os.fstat(handle.fileno()).st_size == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def append_line(stream, r):
    stream.write((c.canon(r) + "\n").encode())
    stream.flush()
    os.fsync(stream.fileno())


def base_row(case, model, pin, start, metric_key):
    return {"case_id": case["case_id"], "prompt_sha256": case["prompt_sha256"], "model": model,
            "model_digest": pin, "order_index": case["order_index"], "started_utc": start,
            "seed": case["seed"], "variant": case["variant"], "reference": case["oracle_observable"],
            "reference_with_policy": case["oracle_world"], "scenario": case["scenario"], "group": case["group"],
            "baseline": case["methods"]["baseline"]["verdict"], "cyclometer": case["methods"]["cyclometer"]["verdict"],
            "model_verdict": None, "model_response_text": None, "error": None, "elapsed_s": None,
            metric_key: {}}


def ollama_generate(address, model, timeout, prompt):
    response = local.request(address, "/api/generate", timeout, {
        "model": model, "prompt": prompt, "format": local.SCHEMA, "stream": False, "options": OPTIONS})
    if response.get("done") is not True or response.get("model") != model:
        raise ValueError("incomplete or mismatched model response")
    answer = response.get("response")
    if not isinstance(answer, str):
        raise ValueError("missing text in generate response")
    keep = ("load_duration", "total_duration", "prompt_eval_count", "prompt_eval_duration", "eval_count", "eval_duration")
    return answer, {k: response[k] for k in keep if type(response.get(k)) is int}


def collect(case, model, pin, start, generate, metric_key):
    row = base_row(case, model, pin, start, metric_key)
    t = time.perf_counter()
    try:
        text, metrics = generate(local.make_prompt(case))
    except (OSError, ValueError, http.client.HTTPException) as exc:
        row["error"] = "transport:" + type(exc).__name__
    else:
        row["model_response_text"] = text
        row[metric_key] = metrics
        if metrics.get("finish_reason") == "length":
            row["error"] = "generation_limit"
        else:
            try:
                row["model_verdict"] = local.parse_verdict(text)
            except (ValueError, TypeError, RecursionError):
                row["error"] = "invalid_verdict"
    row["elapsed_s"] = round(time.perf_counter() - t, 6)
    return row


def persist_summary(path, summary, records, reason):
    done = len(records)
    summary.update(completed=done, remaining=summary["cases"] - done,
                   correct=sum(r["model_verdict"] == r["reference"] for r in records),
                   no_valid_answer=sum(r["model_verdict"] is None for r in records),
                   incorrect=sum(r["model_verdict"] is not None and r["model_verdict"] != r["reference"] for r in records),
                   elapsed_s=round(sum(r["elapsed_s"] or 0 for r in records), 6),
                   stop_reason=reason, run_complete=reason == "complete", updated_utc=utc())
    local.write_summary(path, summary)


def run_campaign(dataset, out, model, expected_digest, timeout, resume, backend, identify, generate, options=None):
    if not 0 < timeout <= 600:
        raise ValueError("timeout must be in (0,600]")
    manifest, cases = load_dataset(dataset)
    pin = local.digest_hex(expected_digest)
    before = local.digest_hex(identify())
    if before != pin:
        raise ValueError("installed model differs from pinned digest")
    config = {"fixture_sha256": manifest["fixture_sha256"], "model": model, "backend": backend,
              "expected_digest": pin, "timeout_s": timeout, "guide_sha256": manifest["guide_sha256"],
              "schema_sha256": manifest["schema_sha256"], "options": OPTIONS if options is None else options,
              "runner_sha256": sha(Path(__file__).read_text(encoding="utf-8").encode()),
              "client_sha256": version_hash(local)}
    if resume and not out.is_dir():
        raise ValueError("resume requires an existing output directory")
    out.mkdir(parents=True, exist_ok=resume)
    summary_path = out / "summary.json"
    with lock_run(out), closing(sqlite3.connect(out / "progress.sqlite")) as db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("CREATE TABLE IF NOT EXISTS config(value TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS attempts(idx INTEGER PRIMARY KEY, started TEXT NOT NULL, row_json TEXT)")
        db.execute("""CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY, started TEXT NOT NULL,
                   ended TEXT, from_idx INTEGER, to_idx INTEGER, digest_before TEXT, digest_after TEXT)""")
        conf = db.execute("SELECT value FROM config").fetchone()
        if conf and json.loads(conf[0]) != config:
            raise ValueError("resume configuration differs from original")
        if not conf:
            db.execute("INSERT INTO config VALUES(?)", (c.canon(config),))
            db.commit()
        summary = dict(config, cases=len(cases), digest_before=before, digest_after=None, identity_stable=None,
                       python_version=platform.python_version(), host_platform=platform.system())
        records = []
        metric_key = "ollama_metrics" if backend == "ollama" else "model_metrics"
        reconstructed = out / "cases.recover"
        with reconstructed.open("wb") as stream:
            for idx, start, encoded in db.execute("SELECT idx,started,row_json FROM attempts ORDER BY idx").fetchall():
                if idx != len(records):
                    raise ValueError("noncontiguous local journal")
                if encoded is None:
                    # The process died after reserving the call. Its outcome is unobservable.
                    row = base_row(cases[idx], model, pin, start, metric_key)
                    row["error"] = "interrupted_inflight"
                    db.execute("UPDATE attempts SET row_json=? WHERE idx=?", (c.canon(row), idx))
                    db.commit()
                else:
                    row = json.loads(encoded)
                records.append(row)
                stream.write((c.canon(row) + "\n").encode())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(reconstructed, out / "cases.jsonl")
        session = db.execute("INSERT INTO sessions(started,from_idx,digest_before) VALUES(?,?,?)",
                             (utc(), len(records), before)).lastrowid
        db.commit()
        persist_summary(summary_path, summary, records, "running")
        failures = 0
        with (out / "cases.jsonl").open("ab") as stream:
            for idx in range(len(records), len(cases)):
                started = utc()
                db.execute("INSERT INTO attempts(idx,started) VALUES(?,?)", (idx, started))
                db.commit()
                row = collect(cases[idx], model, pin, started, generate, metric_key)
                db.execute("UPDATE attempts SET row_json=? WHERE idx=?", (c.canon(row), idx))
                db.commit()
                append_line(stream, row)
                records.append(row)
                persist_summary(summary_path, summary, records, "running")
                failures = failures + 1 if (row["error"] or "").startswith("transport:") else 0
                if failures >= ERROR_LIMIT:
                    break
        try:
            after = local.digest_hex(identify())
        except (ValueError, OSError, KeyError, TypeError, http.client.HTTPException):
            after = None
        db.execute("UPDATE sessions SET ended=?,to_idx=?,digest_after=? WHERE id=?",
                   (utc(), len(records), after, session))
        db.commit()
        session_fields = ("started", "ended", "from_idx", "to_idx", "digest_before", "digest_after")
        sessions = [dict(zip(session_fields, r)) for r in db.execute(
            "SELECT started,ended,from_idx,to_idx,digest_before,digest_after FROM sessions ORDER BY id")]
        stable = all(s["digest_before"] == pin == s["digest_after"] for s in sessions)
        summary.update(digest_after=after, identity_stable=stable, sessions=sessions)
        reason = "complete" if len(records) == len(cases) else "transport_errors"
        if not stable:
            reason = "model_identity_unverified"
        persist_summary(summary_path, summary, records, reason)
        return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    prep = subs.add_parser("prepare")
    prep.add_argument("--out", type=Path, required=True)
    prep.add_argument("--seeds", nargs="+", default=SEEDS)
    prep.add_argument("--per-profile", type=int, default=10)
    run = subs.add_parser("run")
    run.add_argument("--dataset", type=Path, required=True)
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--model", required=True)
    run.add_argument("--expected-digest", required=True)
    run.add_argument("--timeout", type=float, default=120)
    run.add_argument("--resume", action="store_true")
    run.add_argument("--base-url", default="http://127.0.0.1:11434")
    args = parser.parse_args()
    if args.action == "prepare":
        manifest = prepare(args.out, args.seeds, args.per_profile)
        print(json.dumps({k: manifest[k] for k in ("cases", "fixture_sha256")}))
        return 0
    address = local.local_address(args.base_url)
    summary = run_campaign(
        args.dataset, args.out, args.model, args.expected_digest, args.timeout, args.resume, "ollama",
        lambda: local.installed_digest(address, args.model, args.timeout),
        lambda prompt: ollama_generate(address, args.model, args.timeout, prompt))
    print(json.dumps(summary, indent=2))
    return 0 if summary["run_complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
