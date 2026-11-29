"""Web laboratory for the existing M7 resource and its signed ledger readback."""
import base64
from contextlib import closing, contextmanager
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from portal import supplier
from portal.effect_lab import add_effect_routes
from portal.relation_lab import add_relation_routes
from transakcje import observer, witness_v2
from transakcje.engine import _create_once

MAX_BODY = 4096
STATIC = Path(__file__).resolve().parent / "static"


def unique_members(pairs):
    value = {}
    for name, item in pairs:
        if name in value:
            raise ValueError("duplicate JSON member")
        value[name] = item
    return value


async def read_object(request, expected_keys):
    media = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if media != "application/json":
        raise HTTPException(415, "application/json required")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BODY:
            raise HTTPException(413, "request too large")
        data.extend(chunk)
    try:
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique_members)
    except (ValueError, RecursionError):
        raise HTTPException(400, "invalid JSON") from None
    if type(obj) is not dict or obj.keys() != expected_keys:
        raise HTTPException(422, "unexpected request fields")
    return obj


class Laboratory:
    def __init__(self, directory, max_cases, max_attempts):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.catalog = directory / "portal.sqlite"
        self.ledger = directory / "ledger.sqlite"
        self.max_cases = max_cases
        self.max_attempts = max_attempts
        self.engine = supplier.SupplierEngine(self.ledger, directory / "resource.key")
        self.owner_pin = Ed25519PublicKey.from_public_bytes((directory / "resource.key.pub").read_bytes())
        self.observer_secret = observer.private_key(directory / "observer.key")
        signer = observer.observer_signer(self.observer_secret)
        expected = signer.public_key().public_bytes_raw()
        public_file = directory / "observer.pub"
        _create_once(public_file, expected, 0o644)
        self.observer_pin = public_file.read_bytes()
        if self.observer_pin != expected:
            raise ValueError("observer key differs from stored pin")
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            schema = """(org TEXT NOT NULL, op TEXT UNIQUE, token_hash BLOB PRIMARY KEY NOT NULL,
                         attempts INTEGER NOT NULL DEFAULT 0, scenario TEXT)"""
            db.execute("CREATE TABLE IF NOT EXISTS slots " + schema)
            columns = {row[1]: row for row in db.execute("PRAGMA table_info(slots)")}
            if "scenario" not in columns:
                db.execute("ALTER TABLE slots ADD COLUMN scenario TEXT")
            if columns["org"][5]:
                # Old catalogs allowed just one case per synthetic organization.
                db.execute("CREATE TABLE slots_multi " + schema)
                db.execute("""INSERT INTO slots_multi(org,op,token_hash,attempts,scenario)
                              SELECT org,op,token_hash,attempts,scenario FROM slots""")
                db.execute("DROP TABLE slots")
                db.execute("ALTER TABLE slots_multi RENAME TO slots")
            db.execute("CREATE INDEX IF NOT EXISTS portal_slots_org ON slots(org)")

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.catalog, timeout=8)) as db, db:
            yield db

    def reserve(self, scenario=None, attempts=0, count=1):
        if attempts > self.max_attempts:
            raise HTTPException(429, "case submission limit reached")
        org = "lab_" + secrets.token_hex(16)
        tokens = [secrets.token_urlsafe(32) for _ in range(count)]
        # Reserve persistent capacity before creating any ledger state. A failed
        # provision consumes its reservation and never grants a partial case.
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT count(*) FROM slots").fetchone()[0] + count > self.max_cases:
                raise HTTPException(429, "run case limit reached")
            db.executemany("INSERT INTO slots(org,token_hash,scenario,attempts) VALUES(?,?,?,?)",
                           [(org, hashlib.sha256(token.encode()).digest(), scenario, attempts) for token in tokens])
        return org, tokens

    def provision(self, org, terms):
        self.engine.init_org(org)
        case = self.engine.propose(org, org + ".agent", terms)
        return self.engine.approve(org, org + ".owner", case["id"], case["digest"])

    def publish(self, case, token):
        with self.connection() as db:
            db.execute("UPDATE slots SET op=? WHERE org=? AND token_hash=?", (case["id"], case["org"],
                       hashlib.sha256(token.encode()).digest()))
        return dict(id=case["id"], terms=case["terms"], token=token, digest=case["digest"])

    def create(self):
        org, (token,) = self.reserve()
        terms = dict(source="A", target="B", amount=2300, fee=0, max_debit=2300,
                     currency="PLN", beneficiary="Laboratorium", expires_at=int(time.time()) + 900)
        case = self.provision(org, terms)
        self.engine.request(org, org + ".agent", case["id"], terms)
        return self.publish(case, token)

    def run_supplier(self, variant, challenge):
        if not supplier.valid_run(variant, challenge):
            raise HTTPException(422, "invalid variant or challenge")
        attempts = 2 if variant == "replay" else 1
        count = 2 if variant == "duplicate-invoice" else 1
        org, tokens = self.reserve(supplier.SCENARIO, attempts, count)
        self.engine.init_supplier_org(org)
        terms = supplier.supplier_terms(int(time.time()) + 900)
        cases, results = [], []
        for token in tokens:
            case, decisions = self.attempt_supplier(org, terms, variant, attempts)
            cases.append(self.publish(case, token))
            results.extend(decisions)
        for case in cases:
            case.update(self.evidence(org, case["id"], challenge))
        report = dict(cases[-1], scenario=supplier.SCENARIO, variant=variant, results=results)
        if count == 2:
            report["prior"] = cases[0]
        return report

    def attempt_supplier(self, org, terms, variant, attempts):
        case = self.provision(org, terms)
        op = case["id"]
        invoice_terms = self.engine.bind_supply(case, variant)
        self.engine.request(org, case["agent"], op, invoice_terms)
        if variant == "revoked":
            self.engine.revoke(org, case["owner"], op)
        elif variant == "stale-epoch":
            self.engine.advance_epoch(org, case["owner"])
        candidate = supplier.writer_terms(terms, variant)
        results = [self.engine.execute(org, case["writer"], op, candidate, "portal-" + op)
                   for _ in range(attempts)]
        return case, results

    def authorize(self, op, request):
        authorization = request.headers.get("authorization", "")
        bearer = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", authorization, flags=re.ASCII | re.IGNORECASE)
        if bearer and re.fullmatch(r"[0-9a-f]{32}", op):
            supplied = hashlib.sha256(bearer[1].encode()).digest()
            with self.connection() as db:
                row = db.execute("SELECT org,token_hash FROM slots WHERE op=?", (op,)).fetchone()
            if row and hmac.compare_digest(row[1], supplied):
                return row[0]
        raise HTTPException(401, "case credential required", headers={"WWW-Authenticate": "Bearer"})

    def execute(self, org, op, terms):
        with self.connection() as db:
            changed = db.execute("""UPDATE slots SET attempts=attempts+1
                                  WHERE op=? AND scenario IS NULL AND attempts<?""",
                                 (op, self.max_attempts)).rowcount
            if not changed:
                kind = db.execute("SELECT scenario FROM slots WHERE op=?", (op,)).fetchone()
                if kind and kind[0] is not None:
                    raise HTTPException(409, "scenario completed; evidence is available")
                raise HTTPException(429, "case submission limit reached")
        try:
            return self.engine.execute(org, org + ".writer", op, terms, "portal-" + op)
        except ValueError:
            raise HTTPException(422, "invalid transfer terms") from None

    def evidence(self, org, op, nonce):
        with self.connection() as db:
            fixed_run = db.execute("SELECT scenario FROM slots WHERE org=? AND op=?", (org, op)).fetchone()
            include_org = fixed_run is not None and fixed_run[0] == supplier.SCENARIO
        packet = observer.signed_readback(op, nonce, org, self.ledger,
                                         self.observer_secret, self.owner_pin, include_balances=include_org,
                                         include_org_entries=include_org)
        assessment = witness_v2.cyclometer(packet, expected_case=op, challenge=nonce,
                                           observer_public_key=self.observer_pin)
        accounts = {name: observer.alias(self.observer_secret, op, "acct", name)
                    for name in ("A", "B", "C", "FEE")}
        return dict(evidence=packet, assessment=assessment, accounts=accounts)


def create_app(state_dir=None, *, max_cases=1000, max_attempts=16):
    folder = Path(state_dir or os.environ.get("METABOM_PORTAL_STATE", "portal-state"))
    folder = folder.resolve()
    if folder.is_relative_to(STATIC):
        raise ValueError("state directory must be outside public assets")
    lab = Laboratory(folder, max_cases, max_attempts)
    app = FastAPI(title="Meta-BOM · Laboratorium procesów", docs_url=None, redoc_url=None,
                  openapi_url=None)

    @app.middleware("http")
    async def response_headers(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
        )
        return response

    @app.get("/healthz")
    def health():
        return {"ok": True}

    @app.get("/api/observer-key")
    def public_key():
        return {"public_key": base64.b64encode(lab.observer_pin).decode(), "algorithm": "Ed25519"}

    @app.post("/api/cases", status_code=201)
    async def create(request: Request):
        await read_object(request, set())
        return await run_in_threadpool(lab.create)

    @app.get("/api/scenarios/supplier-release")
    def supplier_catalog():
        return supplier.variant_catalog()

    @app.post("/api/scenarios/supplier-release/run", status_code=201)
    async def run_supplier(request: Request):
        body = await read_object(request, {"variant", "challenge"})
        return await run_in_threadpool(lab.run_supplier, body["variant"], body["challenge"])

    @app.post("/api/cases/{op}/execute")
    async def execute(op: str, request: Request):
        org = await run_in_threadpool(lab.authorize, op, request)
        body = await read_object(request, {"terms"})
        result = await run_in_threadpool(lab.execute, org, op, body["terms"])
        status = {"COMMITTED": 200, "REPLAY": 200, "DENY": 403, "HOLD": 409, "CONFLICT": 409}
        return JSONResponse(result, status_code=status[result["decision"]])

    def signed_response(packet, status=200):
        response = JSONResponse(packet, status_code=status)
        # Web clients verify the original bytes, including integer nanosecond
        # timestamps and the computed assessment. The inner witness is unchanged.
        message = b"meta-bom/portal-http-readback/1\x00" + response.body
        signature = observer.observer_signer(lab.observer_secret).sign(message)
        response.headers["X-MetaBOM-Readback-Signature"] = base64.b64encode(signature).decode("ascii")
        return response

    @app.get("/api/cases/{op}/evidence")
    def evidence(op: str, request: Request, challenge: str | None = Query(None, pattern="^[0-9a-f]{32,128}$")):
        org = lab.authorize(op, request)
        packet = lab.evidence(org, op, challenge or secrets.token_hex(24))
        return signed_response(packet)

    @app.api_route("/incydenty", methods=["GET", "HEAD"])
    @app.api_route("/incydenty/", methods=["GET", "HEAD"])
    @app.api_route("/relacje", methods=["GET", "HEAD"])
    @app.api_route("/relacje/", methods=["GET", "HEAD"])
    @app.api_route("/zasoby", methods=["GET", "HEAD"])
    @app.api_route("/zasoby/", methods=["GET", "HEAD"])
    async def short_page(request: Request):
        page = request.scope["route"].path.rstrip("/") + ".html"
        query = request.scope["query_string"].decode("latin-1")
        return RedirectResponse(page + ("?" + query if query else ""), status_code=308)

    add_relation_routes(app, read_object)
    add_effect_routes(app, lab, read_object, signed_response)
    app.mount("/", StaticFiles(directory=STATIC, html=True), name="portal")
    return app
