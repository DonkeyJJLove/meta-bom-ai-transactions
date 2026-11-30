"""Bounded synthetic observations, with a separate SQLite effect readback per run."""
from contextlib import closing
from datetime import datetime, timezone
from functools import lru_cache
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from portal import myminfin


PROFILES = Path(__file__).parent / "static" / "proby-relacji.json"
VARIANTS = ("aligned", "declaration", "observed", "missing", "copy")
# Public lab material, indexed by the case, document and permitted view.
DOCUMENT_VIEWS = {
    ("fifa-dostep", "Dokument A17", "Metadane dokumentu"):
        "FIFA-DEMO-A17 | Tytuł ćwiczenia — Kalendarz szkoleń",
}


@lru_cache(maxsize=1)
def profiles():
    return json.loads(PROFILES.read_bytes())["cases"]


def decide(mandate, candidate, measurements):
    """DIFF is conclusive. Otherwise require an independent observation for every field."""
    differences = []
    unresolved = []
    for key, approved in mandate.items():
        item = measurements[key]
        independent = item["origin"] == "resource" and item["value"] is not None
        if candidate[key] != approved or (independent and item["value"] != approved):
            differences.append(key)
        if not independent:
            unresolved.append(key)
    if differences:
        return "DENY", differences, unresolved
    if unresolved:
        return "HOLD", [], unresolved
    return "ALLOW", [], []


def experiment(case_id, profile, variant, field):
    mandate = {spec["key"]: spec["approved"] for spec in profile["fields"]}
    fields = {spec["key"]: spec for spec in profile["fields"]}
    candidate = mandate.copy()
    measurements = {k: {"origin": "resource", "source": fields[k]["source"], "value": value}
                    for k, value in mandate.items()}
    if variant == "declaration":
        candidate[field] = fields[field]["changed"]
    if variant == "observed":
        measurements[field]["value"] = fields[field]["changed"]
    if variant == "missing":
        measurements[field].update(origin="absent", value=None)
    if variant == "copy":
        measurements[field].update(origin="declaration", source="Kopia deklaracji", value=candidate[field])
    run_id = uuid4().hex
    # This intentionally models separate producers. Its trust root is a local fixture.
    # MyMinfin also reads its synthetic payment instruction and dues register inside the write transaction.
    with TemporaryDirectory() as directory:
        path = Path(directory) / "effects.sqlite"
        has_payment = case_id == myminfin.CASE
        if has_payment:
            myminfin.prepare(path, variant, field)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("CREATE TABLE effect (op TEXT PRIMARY KEY, object TEXT, action TEXT, terms TEXT)")
            db.execute("BEGIN IMMEDIATE")
            if has_payment:
                myminfin.observe(db, measurements)
            decision, diff, unresolved = decide(mandate, candidate, measurements)
            if decision == "ALLOW":
                if has_payment:
                    myminfin.post(db, measurements)
                db.execute("INSERT INTO effect VALUES (?, ?, ?, ?)",
                           (run_id, profile["object"], profile["action"], json.dumps(candidate, ensure_ascii=False)))
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as reader:
            readback = [
                dict(object=obj, action=action, terms=json.loads(terms))
                for obj, action, terms in reader.execute("SELECT object, action, terms FROM effect WHERE op=?", (run_id,))
            ]
        payment = myminfin.receipt(path) if has_payment else None
    report = dict(case_id=case_id, run_id=run_id, variant=variant, field=field, mandate=mandate, candidate=candidate,
                  measurements=measurements, decision=decision, differences=diff, unresolved=unresolved,
                  entries=len(readback), readback=readback, at=datetime.now(timezone.utc).isoformat(),
                  evidence_type="unsigned_synthetic_resource_readback", engine="relation-lab/1")
    if payment is not None:
        report["payment_ledger"] = payment
    if resource_field := profile.get("disclosure_resource_field"):
        report["document_text"] = ""
        if decision == "ALLOW" and len(readback) == 1 and readback[0]["terms"] == mandate:
            report["document_text"] = DOCUMENT_VIEWS[case_id, mandate[resource_field], mandate["scope"]]
    return report


def add_relation_routes(app, read_object):
    @app.post("/api/relations/run")
    async def run(request: Request):
        body = await read_object(request, {"case_id", "variant", "field"})
        if not all(type(v) is str for v in body.values()):
            raise HTTPException(422, "invalid fixture selection")
        case_id, variant, field = (body[k] for k in ("case_id", "variant", "field"))
        profile = profiles().get(case_id)
        if profile is None or variant not in (*VARIANTS, "all") or field not in {f["key"] for f in profile["fields"]}:
            raise HTTPException(422, "unknown fixture selection")
        selected = VARIANTS if variant == "all" else (variant,)
        def perform():
            return [experiment(case_id, profile, name, field) for name in selected]
        return {"runs": await run_in_threadpool(perform)}
