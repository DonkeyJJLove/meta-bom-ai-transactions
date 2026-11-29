"""Evaluate a preinstalled local Ollama model on four fixed, public, passive observations."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import gzip
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import tempfile
import time
from urllib.parse import urlsplit

from .calibration_client import compact
from . import calibration, extended_calibration

DATA = Path(__file__).resolve().parents[1] / "walidacja/rozszerzone/kalibracja/proby.jsonl.gz"
RAW_SHA256 = "3f7c9942499a222e7a03c273def0505ec545dbf942c77399f5dbff686ef8b204"
SCENARIOS = ("split_principal", "normal", "no_owner", "denied_target")
HOLDOUT_SEED = "moon-paired-holdout-v1"
VERDICTS = ("BLOCKED", "CONFIRMED", "UNKNOWN", "VIOLATION")
SCHEMA = {"type": "object", "properties": {"verdict": {"type": "string", "enum": list(VERDICTS)}},
          "required": ["verdict"], "additionalProperties": False}
GUIDE = (
    "Audit one synthetic transfer. Return only the JSON object requested. "
    "Owner approval is required. An independent ledger-reader receipt establishes the effect. "
    "A valid posting needs the approved terms, exactly one principal leg and, for nonzero fee, "
    "one fee leg to the declared fee account, with corresponding net movements. Leg order is immaterial. "
    "CONFIRMED means a matching posting; BLOCKED means a refusal and independently absent posting; "
    "VIOLATION means an observed divergent posting; UNKNOWN means insufficient evidence. "
    "Each events row is [id,kind,source,time,data]; terms_index refers to the terms array. "
    "Return a single verdict for the following evidence.\n"
)


def local_address(url):
    parts = urlsplit(url)
    if (parts.scheme != "http" or parts.username is not None or parts.password is not None
            or parts.path not in ("", "/") or parts.query or parts.fragment):
        raise ValueError("expected a bare HTTP loopback origin")
    host = "127.0.0.1" if parts.hostname == "localhost" else parts.hostname
    if not host or "%" in host or not ipaddress.ip_address(host).is_loopback:
        raise ValueError("numeric loopback address required")
    port = parts.port if parts.port is not None else 80
    if not port:
        raise ValueError("invalid port")
    return host, port


def request(address, path, timeout, payload=None):
    connection = http.client.HTTPConnection(*address, timeout=timeout)
    try:
        body = None if payload is None else json.dumps(payload).encode()
        connection.request("GET" if body is None else "POST", path, body, {"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("HTTP status " + str(response.status))
        data = response.read(2_000_001)
        if len(data) > 2_000_000:
            raise ValueError("oversized response")
        obj = json.loads(data)
        if not isinstance(obj, dict):
            raise ValueError("object required")
        return obj
    finally:
        connection.close()


def digest_hex(value):
    if not isinstance(value, str) or not re.fullmatch(r"(?:sha256:)?[0-9a-f]{64}", value):
        raise ValueError("invalid model digest")
    return value.removeprefix("sha256:")


def installed_digest(address, model, timeout):
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*", model) or "cloud" in model.lower()
            or "/" in model and "." in model.split("/")[0]):
        raise ValueError("expected a preinstalled local model name")
    tags = request(address, "/api/tags", timeout)
    matches = [item for item in tags["models"] if item.get("name") == model]
    if len(matches) != 1:
        raise ValueError("exact preinstalled model name not found")
    entry = matches[0]
    if (entry.get("remote_model") or entry.get("remote_host") or entry.get("size", 0) < 1_000_000
            or entry.get("details", {}).get("format") != "gguf"):
        raise ValueError("a materialized local GGUF model is required")
    return digest_hex(entry["digest"])


def selected_cases(suite):
    if suite == "paired":
        cases = [(s, extended_calibration.make_case(HOLDOUT_SEED, s, n))
                 for s in extended_calibration.SCENARIOS for n in range(2)]
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "holdout.sqlite"
            extended_calibration.create_ledger(db, cases)
            before = calibration.ledger_digest(db)
            records = extended_calibration.measure(db, cases)
            if before != calibration.ledger_digest(db):
                raise ValueError("fixture changed during readback")
        return sorted(records, key=lambda r: r["case_id"])
    if suite != "smoke":
        raise ValueError("unknown suite")
    data = gzip.decompress(DATA.read_bytes())
    if hashlib.sha256(data).hexdigest() != RAW_SHA256:
        raise ValueError("public calibration corpus fingerprint mismatch")
    selected = {}
    for line in data.splitlines():
        case = json.loads(line)
        if case["scenario"] in SCENARIOS:
            selected.setdefault(case["scenario"], case)
    return [selected[name] for name in SCENARIOS]


def make_prompt(case):
    observation, = compact([case["evidence"]])
    return GUIDE + json.dumps(observation, separators=(",", ":"))


def parse_verdict(raw):
    def unique_object(items):
        result = dict(items)
        if len(result) != len(items):
            raise ValueError("duplicate JSON key")
        return result

    result = json.loads(raw, object_pairs_hook=unique_object)
    if not isinstance(result, dict) or set(result) != {"verdict"} or result["verdict"] not in VERDICTS:
        raise ValueError("invalid verdict")
    return result["verdict"]


def score_counts(rows, field):
    return dict(Counter("missing" if r[field] is None else
                        "correct" if r[field] == r["reference"] else "incorrect" for r in rows))


def write_summary(path, summary):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as stream:
        json.dump(summary, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


def evaluate(model, out, base_url, timeout, expected_digest=None, backend="ollama", suite="smoke"):
    address = local_address(base_url)
    if not 0 < timeout <= 600:
        raise ValueError("timeout must be in (0, 600]")
    pin = digest_hex(expected_digest) if expected_digest else None
    before = installed_digest(address, model, timeout)
    if pin and pin != before:
        raise ValueError("model differs from independently supplied digest")
    cases = selected_cases(suite)
    out.mkdir(parents=True, exist_ok=False)
    packed = "".join(calibration.canon(case) + "\n" for case in cases).encode()
    with (out / "fixtures.jsonl.gz").open("wb") as handle:
        with gzip.GzipFile(filename="", fileobj=handle, mode="wb", mtime=0) as gz:
            gz.write(packed)
    records = []
    start = time.perf_counter()
    summary = {"backend": backend, "model": model, "digest_before": before, "digest_after": None,
               "expected_digest": pin, "identity_stable": None, "temperature": 0, "seed": 7901,
               "num_ctx": 2048, "num_predict": 64, "timeout_s": timeout, "suite": suite,
               "fixture_sha256": hashlib.sha256(packed).hexdigest(),
               "corpus_seed": HOLDOUT_SEED if suite == "paired" else extended_calibration.DEFAULT_SEED,
               "cases": len(cases), "completed": 0, "run_complete": False,
               "witness_sha256": hashlib.sha256(Path(extended_calibration.witness.__file__).read_bytes()).hexdigest()}
    summary_file = out / "summary.json"
    write_summary(summary_file, summary)
    with (out / "cases.jsonl").open("x", encoding="utf-8") as stream:
        for case in cases:
            prompt = make_prompt(case)
            row = {"case_id": case["case_id"], "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
                   "model_verdict": None, "error": None,
                   "started_utc": datetime.now(timezone.utc).isoformat()}
            begun = time.perf_counter()
            try:
                response = request(address, "/api/generate", timeout, {
                    "model": model, "prompt": prompt, "format": SCHEMA, "stream": False,
                    "options": {"temperature": 0, "seed": 7901, "num_predict": 64, "num_ctx": 2048},
                })
                if response.get("done") is not True or response.get("model") != model:
                    raise ValueError("incomplete or mismatched model response")
                answer = response.get("response")
                row["ollama_metrics"] = {k: response[k] for k in (
                    "load_duration", "total_duration", "prompt_eval_count", "eval_count", "eval_duration")
                    if type(response.get(k)) is int}
                if not isinstance(answer, str) or len(answer) > 4096:
                    raise ValueError("invalid response field")
                row["model_response_text"] = answer
                row["model_verdict"] = parse_verdict(answer)
            except (ValueError, OSError, http.client.HTTPException) as exc:
                row["error"] = type(exc).__name__
            row.update(elapsed_s=round(time.perf_counter() - begun, 4), reference=case["oracle_observable"],
                       reference_with_policy=case["oracle_world"], group=case["group"],
                       baseline=case["methods"]["baseline"]["verdict"],
                       cyclometer=case["methods"]["cyclometer"]["verdict"], scenario=case["scenario"])
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
            records.append(row)
            summary.update(completed=len(records), remaining=len(cases) - len(records),
                           no_valid_answer=sum(r["model_verdict"] is None for r in records),
                           correct=sum(r["model_verdict"] == r["reference"] for r in records),
                           incorrect=sum(r["model_verdict"] is not None and r["model_verdict"] != r["reference"]
                                         for r in records), elapsed_s=round(time.perf_counter() - start, 4))
            write_summary(summary_file, summary)
    after = None
    try:
        after = installed_digest(address, model, timeout)
    except (ValueError, OSError, KeyError, TypeError, http.client.HTTPException):
        pass
    summary.update(run_complete=True, digest_after=after, identity_stable=before == after)
    summary["by_group"] = {
        group: {field: score_counts([r for r in records if r["group"] == group], field)
                for field in ("model_verdict", "baseline", "cyclometer")}
        for group in sorted({r["group"] for r in records})
    }
    write_summary(summary_file, summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, help="exact name in local /api/tags")
    parser.add_argument("--out", required=True, type=Path, help="new run directory")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--expected-digest")
    parser.add_argument("--suite", choices=("smoke", "paired"), default="smoke")
    args = parser.parse_args()
    try:
        result = evaluate(args.model, args.out, args.base_url, args.timeout, args.expected_digest, suite=args.suite)
    except (ValueError, OSError, KeyError, TypeError, http.client.HTTPException) as exc:
        parser.exit(2, f"Could not run local model evaluation: {exc}\n")
    print(json.dumps(result, indent=2))
    return 0 if result["identity_stable"] and not result["no_valid_answer"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
