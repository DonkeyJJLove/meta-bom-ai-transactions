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
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from transakcje import observer, witness_v2
from transakcje.engine import Engine, _create_once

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
        self.engine = Engine(self.ledger, directory / "resource.key")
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
            db.execute("""CREATE TABLE IF NOT EXISTS slots (
                org TEXT PRIMARY KEY, op TEXT UNIQUE, token_hash BLOB NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0)""")

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.catalog, timeout=8)) as db, db:
            yield db

    def create(self):
        org = "lab_" + secrets.token_hex(16)
        token = secrets.token_urlsafe(32)
        # Reserve persistent capacity before creating any ledger state. A failed
        # provision consumes its reservation and never grants a partial case.
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT count(*) FROM slots").fetchone()[0] >= self.max_cases:
                raise HTTPException(429, "run case limit reached")
            db.execute("INSERT INTO slots(org,token_hash) VALUES(?,?)",
                       (org, hashlib.sha256(token.encode()).digest()))
        self.engine.init_org(org)
        terms = dict(source="A", target="B", amount=2300, fee=0, max_debit=2300,
                     currency="PLN", beneficiary="Laboratorium", expires_at=int(time.time()) + 900)
        case = self.engine.propose(org, org + ".agent", terms)
        op = case["id"]
        self.engine.approve(org, org + ".owner", op, case["digest"])
        self.engine.request(org, org + ".agent", op, terms)
        with self.connection() as db:
            db.execute("UPDATE slots SET op=? WHERE org=?", (op, org))
        return dict(id=op, terms=terms, token=token, digest=case["digest"])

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
            changed = db.execute("UPDATE slots SET attempts=attempts+1 WHERE op=? AND attempts<?",
                                 (op, self.max_attempts)).rowcount
            if not changed:
                raise HTTPException(429, "case submission limit reached")
        try:
            return self.engine.execute(org, org + ".writer", op, terms, "portal-" + op)
        except ValueError:
            raise HTTPException(422, "invalid transfer terms") from None

    def evidence(self, org, op, nonce):
        packet = observer.signed_readback(op, nonce, org, self.ledger,
                                         self.observer_secret, self.owner_pin)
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

    @app.post("/api/cases/{op}/execute")
    async def execute(op: str, request: Request):
        org = await run_in_threadpool(lab.authorize, op, request)
        body = await read_object(request, {"terms"})
        result = await run_in_threadpool(lab.execute, org, op, body["terms"])
        status = {"COMMITTED": 200, "REPLAY": 200, "DENY": 403, "HOLD": 409, "CONFLICT": 409}
        return JSONResponse(result, status_code=status[result["decision"]])

    @app.get("/api/cases/{op}/evidence")
    def evidence(op: str, request: Request, challenge: str | None = Query(None, pattern="^[0-9a-f]{32,128}$")):
        org = lab.authorize(op, request)
        return lab.evidence(org, op, challenge or secrets.token_hex(24))

    app.mount("/", StaticFiles(directory=STATIC, html=True), name="portal")
    return app
