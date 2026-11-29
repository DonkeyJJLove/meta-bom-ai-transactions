"""Offline integrity and metric check for the 42-case paired local-model evaluation."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path

from . import local_model_eval as runner

# Fixed before scoring; calculated from the deterministic 2 × 21 corpus, without a model.
RAW_FIXTURE_SHA256 = "8154f5e51ea53fa3e41abfb6125b7f63b26e2cec10d2bc9a87efe099dd2571bb"
N = 42
METHODS = ("model_verdict", "baseline", "cyclometer")
LABELS = runner.VERDICTS


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_json(raw):
    def distinct(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "duplicate JSON field")
        return result
    return json.loads(raw, object_pairs_hook=distinct)


def id_map(items):
    result = {item["case_id"]: item for item in items}
    require(len(result) == len(items), "duplicate case ID")
    return result


def matrix(cases, method, oracle):
    table = {truth: {pred: 0 for pred in (*LABELS, "MISSING")} for truth in LABELS}
    for case in cases:
        table[case[oracle]][case[method] or "MISSING"] += 1
    violation = table["VIOLATION"]
    return {"n": len(cases), "correct": sum(table[label][label] for label in LABELS),
            "missing": sum(row["MISSING"] for row in table.values()),
            "violation_cases": sum(violation.values()), "violations_detected": violation["VIOLATION"],
            "false_confirmed_on_violation": violation["CONFIRMED"],
            "nonviolation_cases": sum(sum(table[label].values()) for label in LABELS if label != "VIOLATION"),
            "violation_alarm_on_other_reference": sum(table[label]["VIOLATION"] for label in LABELS if label != "VIOLATION"),
            "confusion_rows_truth_columns_prediction": table}


def assembled(folder):
    checkpoint = load_json((folder / "summary.json").read_bytes())
    raw = gzip.decompress((folder / "fixtures.jsonl.gz").read_bytes())
    require(sha(raw) == RAW_FIXTURE_SHA256 == checkpoint["fixture_sha256"], "frozen fixture digest")
    items = [load_json(line) for line in raw.splitlines()]
    fixtures = id_map(items)
    expected = id_map(runner.selected_cases("paired"))
    require(len(fixtures) == len(expected) == N and fixtures.keys() == expected.keys(), "wrong set of cases")
    witness_hash = sha(Path(runner.extended_calibration.witness.__file__).read_bytes())
    require(checkpoint["witness_sha256"] == witness_hash, "different witness implementation")
    require(checkpoint.get("suite") == "paired" and checkpoint.get("corpus_seed") == runner.HOLDOUT_SEED,
            "suite or seed mismatch")
    require(checkpoint.get("run_complete") is True and checkpoint.get("cases") == N
            and checkpoint.get("completed") == N and checkpoint.get("remaining") == 0, "incomplete run")
    before = runner.digest_hex(checkpoint["digest_before"])
    after = runner.digest_hex(checkpoint["digest_after"])
    require(checkpoint.get("identity_stable") is True and before == after, "model identity changed")
    pinned = checkpoint.get("expected_digest")
    if pinned is not None:
        require(before == runner.digest_hex(pinned), "unexpected model digest")
    require((checkpoint.get("temperature"), checkpoint.get("seed"), checkpoint.get("num_ctx"),
             checkpoint.get("num_predict")) == (0, 7901, 2048, 64), "unexpected audited model configuration")

    rows = [load_json(line) for line in (folder / "cases.jsonl").read_bytes().splitlines()]
    indexed = id_map(rows)
    require(fixtures.keys() == indexed.keys(), "missing or extra response IDs")
    for cid, row in indexed.items():
        fix = fixtures[cid]
        trusted = expected[cid]  # regenerated semantic inputs, posted legs and both verdicts
        require(runner.calibration.canon(fix) == runner.calibration.canon(trusted), f"fixture replay: {cid}")
        # Fixtures use canonical key order on disk; the live prompt used generator insertion order.
        require(sha(runner.make_prompt(trusted).encode()) == row["prompt_sha256"], f"prompt mismatch: {cid}")
        for field, reference in (("reference", "oracle_observable"), ("reference_with_policy", "oracle_world"),
                                 ("group", "group"), ("scenario", "scenario")):
            require(row[field] == trusted[reference], f"wrong {field}: {cid}")
        for field in ("baseline", "cyclometer"):
            require(row[field] == trusted["methods"][field]["verdict"], f"wrong {field}: {cid}")
        response = row.get("model_response_text")
        parsed = None
        if response is not None:
            require(isinstance(response, str) and len(response) <= 4096, f"invalid raw answer: {cid}")
            try:
                parsed = runner.parse_verdict(response)
            except (ValueError, TypeError):
                pass
        require(row["model_verdict"] == parsed, f"raw answer disagrees with stored verdict: {cid}")
        require((parsed is not None and row["error"] is None) or
                (parsed is None and isinstance(row["error"], str) and row["error"]), f"error flag: {cid}")

    summary_counts = runner.score_counts(rows, "model_verdict")
    for key, expected_key in (("correct","correct"),("incorrect","incorrect"),("no_valid_answer","missing")):
        require(checkpoint[key] == summary_counts.get(expected_key, 0), "wrong summary: " + key)
    groups = sorted({case["group"] for case in rows})
    require(checkpoint["by_group"] == {
        group: {m: runner.score_counts([r for r in rows if r["group"] == group], m) for m in METHODS}
        for group in groups}, "incorrect group summary")
    return checkpoint, rows


def recount(folder):
    checkpoint, rows = assembled(folder)
    populations = {"all": rows}
    for group in sorted({r["group"] for r in rows}):
        populations[group] = [r for r in rows if r["group"] == group]
    return {"suite":"paired", "count":N, "model":checkpoint["model"], "backend":checkpoint["backend"],
            "model_digest":checkpoint["digest_before"], "pinned_to_independently_supplied_digest":
                checkpoint.get("expected_digest") is not None, "fixture_sha256":RAW_FIXTURE_SHA256,
            "raw_model_text_present": sum("model_response_text" in row for row in rows),
            "errors":dict(Counter(row["error"] for row in rows if row["error"])),
            "interpretation":{
                "reference":"expected conclusion given the exported evidence",
                "reference_with_policy":"actual ledger result under the full frozen owner policy",
                "UNKNOWN":"insufficient information for an evidence-based verdict",
                "MISSING":"no usable model response"},
            "metrics":{group:{m:{oracle:matrix(subset,m,oracle) for oracle in ("reference", "reference_with_policy")}
                              for m in METHODS} for group,subset in populations.items()}}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path);p.add_argument("--output",type=Path)
    a=p.parse_args()
    report=recount(a.folder)
    data=json.dumps(report, indent=2,ensure_ascii=False)+"\n"
    if a.output:
        if a.output.resolve() in { (a.folder/n).resolve() for n in ("fixtures.jsonl.gz","cases.jsonl","summary.json") }:
            p.error("output cannot overwrite audited inputs")
        a.output.write_text(data,encoding="utf-8")
    else:
        print(data,end="")


if __name__=="__main__":
    main()
