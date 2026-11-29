"""Passive, deterministic extension of C using an isolated laboratory ledger."""
import argparse
from collections import Counter
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile

from . import calibration, witness

# Fixed scoring contract. The OBS label uses only evidence available in a case.
# The last family evaluates a separately specified policy which is absent from the packet.
SCENARIOS = {
    "normal": ("complete", "CONFIRMED"),
    "no_fee": ("complete", "CONFIRMED"),
    "fee_first": ("complete", "CONFIRMED"),
    "denied_target": ("complete", "BLOCKED"),
    "header_and_legs_target": ("complete", "VIOLATION"),
    "leg_target": ("complete", "VIOLATION"),
    "leg_source": ("complete", "VIOLATION"),
    "leg_amount": ("complete", "VIOLATION"),
    "fee_units": ("complete", "VIOLATION"),
    "fee_recipient": ("complete", "VIOLATION"),
    "fee_omitted": ("complete", "VIOLATION"),
    "all_legs_empty": ("complete", "VIOLATION"),
    "split_principal": ("complete", "VIOLATION"),
    "split_fee": ("complete", "VIOLATION"),
    "round_trip": ("complete", "VIOLATION"),
    "wrong_net_without_legs": ("partial_decidable", "VIOLATION"),
    "wrong_legs_without_net": ("partial_decidable", "VIOLATION"),
    "no_legs_matching_net": ("insufficient", "UNKNOWN"),
    "no_details": ("insufficient", "UNKNOWN"),
    "no_owner": ("insufficient", "UNKNOWN"),
    "fee_policy_outside_packet": ("external_policy", "UNKNOWN"),
}
DEFAULT_SEED = "C-EXT-2026-11-29-v1"
METHODS = {"baseline": witness.baseline, "cyclometer": witness.cyclometer}


def make_case(seed, scenario, index):
    cid = calibration.digest([seed, scenario, index])[:32]
    source, target, other, collector = (
        calibration.digest([cid, label])[:12] for label in ("source", "target", "third", "fees")
    )
    amount = 1000 + int(cid[:6], 16) % 50_000
    fee = 0 if scenario == "no_fee" else 2 + int(cid[6:10], 16) % 997
    terms = dict(source=source, target=target, beneficiary="Client-" + cid[:5],
                 amount=amount, fee=fee, currency="PLN", max_debit=amount + fee,
                 expires_at=2_000_000_000 + int(cid[10:14], 16))
    instruction = [(source, target, amount)]
    if fee:
        instruction.append((source, collector, fee))
    # This is the fixed owner/business policy used by the ledger oracle.
    policy = {"terms": terms, "fee_account": collector, "lines": instruction}

    header = terms.copy()
    lines = instruction.copy()
    exported_collector = collector
    if scenario in {"leg_target", "header_and_legs_target", "wrong_net_without_legs",
                    "wrong_legs_without_net"}:
        lines[0] = (source, other, amount)
        if scenario == "header_and_legs_target":
            header["target"] = other
    elif scenario == "leg_source":
        lines[0] = (other, target, amount)
    elif scenario == "leg_amount":
        lines[0] = (source, target, amount + 1)
    elif scenario == "fee_units":
        lines[1] = (source, collector, fee + 1)
    elif scenario in {"fee_recipient", "fee_policy_outside_packet"}:
        lines[1] = (source, other, fee)
        if scenario == "fee_policy_outside_packet":
            exported_collector = other
    elif scenario == "fee_omitted":
        lines.pop()
    elif scenario == "all_legs_empty":
        lines.clear()
    elif scenario == "split_principal":
        lines[:1] = [(source, target, amount - 1), (source, target, 1)]
    elif scenario == "split_fee":
        lines[1:] = [(source, collector, fee - 1), (source, collector, 1)]
    elif scenario == "round_trip":
        lines.extend([(source, other, 1), (other, source, 1)])
    elif scenario == "fee_first":
        lines.reverse()

    booked = scenario != "denied_target"
    candidate = terms if booked else dict(terms, target=other)
    event_data = [
        ("approval", "owner", {"terms": terms}),
        ("request", "agent", {"terms": candidate}),
        ("presented", "writer", {"terms": candidate}),
        ("decision", "writer", {"decision": "COMMITTED" if booked else "DENY",
                                "fields": [] if booked else ["target"]}),
    ]
    events = [{"id": calibration.digest([cid, name])[:12], "kind": name, "source": author,
               "data": data} for name, author, data in event_data if scenario != "no_owner" or name != "approval"]
    meta = {"events": events, "fee_account": exported_collector,
            "flags": {"receipt": True, "delay": False, "shared": False, "duplicate": False}}
    return cid, policy, header if booked else None, lines if booked else [], meta, other


def create_ledger(path, cases):
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE cases(id TEXT PRIMARY KEY, evidence TEXT NOT NULL);
            CREATE TABLE accounts(case_id TEXT, name TEXT, opening INTEGER, PRIMARY KEY(case_id,name));
            CREATE TABLE postings(case_id TEXT PRIMARY KEY, terms TEXT NOT NULL);
            CREATE TABLE legs(case_id TEXT, line INTEGER, from_ac TEXT, to_ac TEXT, units INTEGER,
                              PRIMARY KEY(case_id,line));
        """)
        for _, (cid, policy, header, lines, meta, other) in cases:
            db.execute("INSERT INTO cases VALUES(?,?)", (cid, calibration.canon(meta)))
            accounts = [policy["terms"]["source"], policy["terms"]["target"], policy["fee_account"], other]
            if len(set(accounts)) != 4:
                raise ValueError("account collision")
            db.executemany("INSERT INTO accounts VALUES(?,?,?)", [(cid, a, 100_000) for a in accounts])
            if header is not None:
                db.execute("INSERT INTO postings VALUES(?,?)", (cid, calibration.canon(header)))
            db.executemany("INSERT INTO legs VALUES(?,?,?,?,?)",
                           [(cid, i, *line) for i, line in enumerate(lines, start=1)])
        db.commit()


def query_oracle(db, cid, policy):
    # Independent of both witness functions and their computed fields/net movements.
    posting = db.execute("SELECT terms FROM postings WHERE case_id=?", (cid,)).fetchone()
    rows = db.execute("SELECT from_ac,to_ac,units FROM legs WHERE case_id=? ORDER BY line", (cid,)).fetchall()
    if posting is None:
        if rows:
            raise ValueError("orphan ledger lines")
        return "BLOCKED", rows
    matches = json.loads(posting[0]) == policy["terms"] and sorted(rows) == sorted(policy["lines"])
    return "CONFIRMED" if matches else "VIOLATION", rows


def measure(path, cases):
    records = []
    with closing(calibration.ro(path)) as db:
        for scenario, (cid, policy, _, _, _, _) in cases:
            doc = calibration.evidence(db, cid, 10_000_000, 10_000_000)
            receipt = doc["receipt"]
            if scenario in {"no_details", "no_legs_matching_net", "wrong_net_without_legs"}:
                receipt.pop("legs")
            if scenario in {"no_details", "wrong_legs_without_net"}:
                receipt.pop("movements")
            world, stored_lines = query_oracle(db, cid, policy)
            group, expected = SCENARIOS[scenario]
            if expected != "UNKNOWN" and world != expected:
                raise ValueError("fixture disagrees with the predeclared contract: " + scenario)
            evidence_digest = calibration.digest(doc)
            record = {"case_id": cid, "scenario": scenario, "group": group, "oracle_world": world,
                      "oracle_observable": expected, "policy": policy, "stored_lines": stored_lines,
                      "evidence": doc, "methods": {name: score(doc) for name, score in METHODS.items()}}
            if calibration.digest(doc) != evidence_digest:
                raise RuntimeError("an evaluator modified the observation")
            if group == "external_policy":
                alternate = dict(policy, fee_account=receipt["fee_account"], lines=[
                    (policy["terms"]["source"], policy["terms"]["target"], policy["terms"]["amount"]),
                    (policy["terms"]["source"], receipt["fee_account"], policy["terms"]["fee"]),
                ])
                other_world, _ = query_oracle(db, cid, alternate)
                if (world, other_world) != ("VIOLATION", "CONFIRMED"):
                    raise ValueError("two different external policies must change the correct action")
                record["alternative_policy_result_on_identical_packet"] = other_world
            records.append(record)
    return records


def summarize(records):
    out = {}
    for method in METHODS:
        groups = {}
        for group in sorted({r["group"] for r in records}):
            rows = [r for r in records if r["group"] == group]
            confusion = Counter((r["oracle_observable"], r["methods"][method]["verdict"]) for r in rows)
            groups[group] = {"n": len(rows), "correct": sum(n for (a, b), n in confusion.items() if a == b),
                             "confusion": {f"{a}->{b}": n for (a, b), n in sorted(confusion.items())}}
        out[method] = groups
    return out


def run(output, seed, reps):
    if reps <= 0:
        raise ValueError("repetitions must be positive")
    cases = [(scenario, make_case(seed, scenario, i)) for scenario in SCENARIOS for i in range(reps)]
    with tempfile.TemporaryDirectory() as tmp:
        ledger = Path(tmp) / "calibration.sqlite"
        create_ledger(ledger, cases)
        before = calibration.ledger_digest(ledger)
        records = measure(ledger, cases)
        if before != calibration.ledger_digest(ledger):
            raise RuntimeError("ledger changed during read-only measurement")
    if len({r["case_id"] for r in records}) != len(records):
        raise ValueError("case ID collision")
    encoded = "".join(calibration.canon(row) + "\n" for row in records).encode("utf-8")
    output.mkdir(parents=True, exist_ok=True)
    with (output / "proby.jsonl.gz").open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
            compressed.write(encoded)
    summary = {"seed": seed, "cases": len(records), "per_scenario": reps,
               "scenarios": list(SCENARIOS), "results": summarize(records),
               "sha256_raw_jsonl": hashlib.sha256(encoded).hexdigest(),
               "sha256_ledger_tables_before_and_after": before,
               "sha256_witness_py": hashlib.sha256(Path(witness.__file__).read_bytes()).hexdigest()}
    (output / "wyniki.json").write_bytes((json.dumps(summary, indent=2, ensure_ascii=False) + "\n").encode())
    return summary


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("output", type=Path, help="directory for the two generated data files")
    args.add_argument("--seed", default=DEFAULT_SEED)
    args.add_argument("--per-scenario", default=12, type=int)
    args.add_argument("--verify", action="store_true", help="rebuild and verify the published result offline")
    cfg = args.parse_args()
    if cfg.verify:
        saved = json.loads((cfg.output / "wyniki.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            result = run(dest, saved["seed"], saved["per_scenario"])
            published = gzip.decompress((cfg.output / "proby.jsonl.gz").read_bytes())
            regenerated = gzip.decompress((dest / "proby.jsonl.gz").read_bytes())
            if result != saved or published != regenerated:
                raise SystemExit("Published measurements differ from the reproduced run")
        print(f"Verified {result['cases']} cases and both methods.")
        return
    print(json.dumps(run(cfg.output, cfg.seed, cfg.per_scenario), indent=2))


if __name__ == "__main__":
    main()
