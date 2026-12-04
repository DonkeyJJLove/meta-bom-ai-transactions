"""HTTPS-capable transaction API. Operators provision credentials out of band."""
import argparse
from contextlib import asynccontextmanager
import ipaddress
import sqlite3
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from .auth import AuthError, auth_path, authenticate, ledger_path, signing_key_path
from .engine import Engine


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Terms(Fields):
    source: str = Field(pattern=r"^[A-Z0-9_-]{1,32}$")
    target: str = Field(pattern=r"^[A-Z0-9_-]{1,32}$")
    beneficiary: str = Field(min_length=1, max_length=96)
    amount: int = Field(gt=0, le=9_000_000_000_000, description="Minor currency units")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    fee: int = Field(ge=0, le=9_000_000_000_000)
    max_debit: int = Field(ge=0, le=9_000_000_000_000)
    expires_at: int = Field(ge=0, le=9_000_000_000_000, description="UTC Unix seconds")


class Envelope(Fields):
    terms: Terms


class Proposal(Envelope):
    writer_subject: str | None = Field(default=None, max_length=120,
        description="Designated writer in the agent's organization; defaults to the organization writer")


class Approval(Fields):
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class Submission(Envelope):
    key: str = Field(min_length=1, max_length=128)


class OriginPolicy(Fields):
    required: bool
    expected_epoch: int = Field(ge=1)


class OriginObservation(Fields):
    request_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    original_target: str = Field(pattern=r"^[ABC]$")


class Record(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str


class Case(Record):
    version: int
    terms: Terms
    digest: str


class Decision(Record):
    decision: str
    reason: str
    fields: list[str]


bearer = HTTPBearer(auto_error=False, description="Per-organization bearer with role, optional case allowlist and expiry")
Credential = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


@asynccontextmanager
async def lifespan(app):
    app.state.engine = Engine(ledger_path(), signing_key_path())
    yield


app = FastAPI(
    title="Meta-BOM AI — transaction authorization",
    version="0.1.0",
    description="Synthetic PLN ledger. An agent proposes, an owner approves the reviewed digest, "
                "an agent requests execution and a writer presents the final transaction to the ledger.",
    lifespan=lifespan,
    responses={401: {"description":"Missing, expired or revoked credential"},
               403: {"description":"Role not allowed or transaction denied"},
               404: {"description":"Case unavailable within credential scope"}},
)


@app.middleware("http")
async def private_responses(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def principal(cred, roles, case=None):
    try:
        return authenticate(auth_path(), cred.credentials if cred else None, roles, case)
    except AuthError as exc:
        headers = {"WWW-Authenticate": "Bearer"} if exc.status == 401 else None
        raise HTTPException(exc.status, exc.detail, headers=headers) from exc


@app.exception_handler(KeyError)
async def missing_case(request, exc):
    return JSONResponse({"detail":"case not found"}, 404)


@app.exception_handler(ValueError)
async def invalid_case(request, exc):
    return JSONResponse({"detail":str(exc)}, 422)


@app.exception_handler(PermissionError)
async def invalid_principal(request, exc):
    return JSONResponse({"detail":"principal cannot perform this operation"}, 403)


@app.exception_handler(sqlite3.OperationalError)
async def unavailable(request, exc):
    return JSONResponse({"detail":"transaction service temporarily unavailable; reconcile by operation ID"}, 503)


@app.get("/healthz", tags=["health"])
def health():
    return {"status":"ready"}


@app.post("/v1/policy/advance-epoch", tags=["owner"])
def advance_epoch(req: Request, cred: Credential):
    """Invalidate outstanding approvals for the credential's entire organization."""
    p = principal(cred, "owner")
    if p.cases is not None:
        raise HTTPException(403, "organization-wide permission required")
    return {"epoch":req.app.state.engine.advance_epoch(p.org, p.subject)}


@app.post("/v1/proposals", status_code=201, response_model=Case, tags=["agent"])
def propose(body: Proposal, req: Request, cred: Credential):
    p = principal(cred, "agent")
    if p.cases is not None:
        raise HTTPException(403, "creating a case requires organization-wide proposal scope")
    return req.app.state.engine.propose(p.org, p.subject, body.terms.model_dump(), writer_subject=body.writer_subject)


@app.get("/v1/policy/origin", tags=["owner"])
def origin_policy(req: Request, cred: Credential):
    p = principal(cred, "owner")
    if p.cases is not None:
        raise HTTPException(403, "organization-wide permission required")
    return req.app.state.engine.origin_policy(p.org, p.subject)


@app.put("/v1/policy/origin", tags=["owner"])
def set_origin_policy(body: OriginPolicy, req: Request, cred: Credential):
    """Require a separately recorded original account before the first posting. Changes advance the owner epoch."""
    p = principal(cred, "owner")
    if p.cases is not None:
        raise HTTPException(403, "organization-wide permission required")
    return req.app.state.engine.set_origin_policy(p.org, p.subject, body.required, body.expected_epoch)


@app.post("/v1/cases/{op}/origin", tags=["owner"])
def observe_origin(op: str, body: OriginObservation, req: Request, cred: Credential):
    """Record an observation from the approving owner's channel for the current agent request."""
    p = principal(cred, "owner", op)
    return req.app.state.engine.observe_origin(p.org, p.subject, op, body.request_hash, body.original_target)


@app.get("/v1/cases/{op}", response_model=Case, tags=["status"])
def view(op: str, req: Request, cred: Credential):
    """Retrieve the immutable terms and digest for independent owner review or reconciliation."""
    p = principal(cred, ("owner","agent","writer"), op)
    return req.app.state.engine.view(p.org, op)


@app.post("/v1/cases/{op}/approve", response_model=Case, tags=["owner"])
def approve(op: str, body: Approval, req: Request, cred: Credential):
    """Confirm exactly the digest reviewed in the owner channel."""
    p = principal(cred, "owner", op)
    return req.app.state.engine.approve(p.org, p.subject, op, body.digest)


@app.post("/v1/cases/{op}/revoke", response_model=Case, tags=["owner"])
def revoke(op: str, req: Request, cred: Credential):
    p = principal(cred, "owner", op)
    return req.app.state.engine.revoke(p.org, p.subject, op)


@app.post("/v1/cases/{op}/request", response_model=Record, tags=["agent"])
def register_request(op: str, body: Envelope, req: Request, cred: Credential):
    """Record what the agent actually requests separately from the final writer proposal."""
    p = principal(cred, "agent", op)
    return req.app.state.engine.request(p.org, p.subject, op, body.terms.model_dump())


@app.post("/v1/cases/{op}/execute", response_model=Decision, tags=["writer"],
          responses={403: {"description":"DENY, or unauthorized role"},
                     409: {"description":"HOLD or conflicting idempotency key", "model":Decision}})
def execute(op: str, body: Submission, req: Request, cred: Credential):
    p = principal(cred, "writer", op)
    record = req.app.state.engine.execute(p.org, p.subject, op, body.terms.model_dump(), body.key)
    status = {"COMMITTED":200,"REPLAY":200,"DENY":403,"HOLD":409,"CONFLICT":409}[record["decision"]]
    if status != 200:
        return JSONResponse(record, status)
    return record


def main():
    import uvicorn
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--cert")
    parser.add_argument("--key")
    args = parser.parse_args()
    try:
        loopback = ipaddress.ip_address(args.host).is_loopback
    except ValueError:
        loopback = args.host == "localhost"
    if bool(args.cert) != bool(args.key) or (not loopback and not args.cert):
        parser.error("External binding requires --cert and --key")
    uvicorn.run(app, host=args.host, port=args.port, ssl_certfile=args.cert,
                ssl_keyfile=args.key, access_log=False)


if __name__ == "__main__":
    main()
