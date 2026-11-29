"""Passive HTTP service. Protected SQLite and the credential store are opened read-only."""
from contextlib import closing, contextmanager
from functools import partial
import argparse
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from . import auth, polityka_oplat, witness_v2
from .key_permissions import protect_private_key
from .witness import ZERO, FIELDS, canonical, digest, snapshot_message

bearer = HTTPBearer(auto_error=False)
ROLE_SOURCE = {"approval":"owner", "revocation":"owner", "request":"agent", "proposal":"agent",
               "writer":"writer", "decision":"writer"}


class LedgerLeg(BaseModel):
    id: str
    source: str
    target: str
    amount: int


class Readback(BaseModel):
    case_id: str
    source: str
    at_ns: int
    legs: list[LedgerLeg]
    entries: int
    operation_count: int
    terms: dict | None
    movements: dict[str, int]
    total_entries: int | None = None
    balances: dict[str, int] | None = None


class Event(BaseModel):
    id: str
    seq: int
    kind: str
    source: str
    actor: str
    at_ns: int
    data: dict
    previous: str
    resource_commitment: str
    hash: str


class Receipt(BaseModel):
    read_at_head: str
    id: str
    at_ns: int
    source: str
    state: str
    entries: int
    fee_account: str
    terms: dict | None
    legs: list[LedgerLeg]
    movements: dict[str, int]
    balances: dict[str, int]
    balance_scope: str


class Checkpoint(BaseModel):
    case_id: str
    seq: int
    head: str


class SnapshotProof(BaseModel):
    challenge: str | None
    public_key: str
    signature: str


class Evidence(BaseModel):
    case_id: str
    events: list[Event]
    receipt: Receipt | None
    checkpoint: Checkpoint
    proof: SnapshotProof


class PolicyRequest(BaseModel):
    model_config = ConfigDict(strict=True,extra="forbid")
    fee_account: str = Field(pattern=r"^[A-Z0-9_-]{1,32}$")
    challenge: str = Field(pattern=r"^[0-9a-f]{32,128}$")


class PolicyContext(BaseModel):
    context: dict
    signature: str


class Verdict(BaseModel):
    case_id: str
    verdict: str
    reason: str
    fields: list[str]
    evidence_ids: list[str]


class Assessment(BaseModel):
    evidence: Evidence
    fee_policy: dict | None
    assessment: Verdict


class StreamItem(BaseModel):
    case_id: str
    event: Event


class EventPage(BaseModel):
    events: list[StreamItem]
    next_cursor: int


JSONL_RESPONSE = {200: {"content": {"application/x-ndjson": {"schema": {"type": "string"}}}}}


def authenticate_role(credentials, role, case_id, auth_db):
    try:
        return auth.authenticate(auth_db, credentials.credentials if credentials else "", role, case_id=case_id)
    except auth.AuthError as exc:
        raise HTTPException(exc.status, exc.detail) from exc


@contextmanager
def snapshot(path):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=8)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            yield db
    except sqlite3.Error as exc:
        raise HTTPException(503, "independent ledger read unavailable") from exc


def private_key(path):
    """Persistent per-observer alias key, created atomically and never exported."""
    path = Path(path)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name("." + path.name + "." + secrets.token_hex(12))
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                protect_private_key(f.fileno(), temp)
                f.write(secrets.token_bytes(32))
                f.flush()
                os.fsync(f.fileno())
            try:
                os.link(temp, path)
            except FileExistsError:
                pass
        finally:
            temp.unlink(missing_ok=True)
    raw = path.read_bytes()
    if len(raw) != 32:
        raise ValueError("invalid observer alias key")
    return raw


def alias(key, case_id, domain, value):
    return domain + "-" + hmac.new(key, canonical([case_id, domain, value]), hashlib.sha256).hexdigest()[:24]


def observer_signer(observer_secret):
    # Domain separation from the HMAC pseudonyms. This secret belongs only to the observer.
    seed = hmac.digest(observer_secret,b"meta-bom/observer-snapshot-signing-key/1","sha256")
    return Ed25519PrivateKey.from_private_bytes(seed)


def observer_key_path():
    directory = Path(os.environ.get("MB_TX_STATE","tx-state"))
    return Path(os.environ.get("MB_TX_OBSERVER_KEY",directory / "observer.key"))


def project_terms(terms, label):
    out = {k: terms[k] for k in FIELDS if k in terms}
    for k in ("source", "target", "beneficiary"):
        if k in out:
            out[k] = label("party" if k == "beneficiary" else "acct", out[k])
    return out


def verify_approval(pub, payload):
    try:
        data = payload["attestation"]
        if payload["terms"] != data["terms"]:
            raise ValueError("terms differ")
        pub.verify(base64.b64decode(payload["signature"], validate=True), canonical(data))
    except (KeyError, ValueError, TypeError, InvalidSignature) as exc:
        raise HTTPException(503, "approval attestation mismatch") from exc


def projection(db, org, case_id, key, public_key):
    label = partial(alias, key, case_id)
    source_head, public_head = ZERO, ZERO
    projected = []
    for row in db.execute("SELECT * FROM tx_events WHERE org=? AND op=? ORDER BY seq", (org, case_id)):
        payload = json.loads(row["payload"])
        event = {k: row[k] for k in ("org","op","kind","actor","at_ns","previous")}
        event["payload"] = payload
        if row["previous"] != source_head or row["hash"] != digest(event):
            raise HTTPException(503, "protected event chain mismatch")
        source_head = row["hash"]
        kind = row["kind"]
        if kind == "approval":
            if public_key is None:
                raise HTTPException(503, "pinned approval key unavailable")
            verify_approval(public_key, payload)
        if kind in ("approval","proposal","request","writer"):
            data = {"terms": project_terms(payload.get("terms",{}), label)}
        elif kind == "supplier_binding":
            data = {"variant":payload["variant"], "mandate_digest":payload["policy"]["mandate_digest"],
                    "release_id":payload["release"]["release_id"], "invoice_number":payload["invoice"]["invoice_number"],
                    "release_sha256":digest(payload["release"]), "invoice_sha256":digest(payload["invoice"])}
            if "finance_mandate" in payload:
                data.update(policy_sha256=digest(payload["policy"]), terms_sha256=digest(payload["invoice"]["terms"]),
                            finance_mandate_sha256=digest(payload["finance_mandate"]))
                data["signed_documents"] = {name:payload[name] for name in (
                    "policy","policy_signature","supplier_public_key","release","release_signature",
                    "invoice","invoice_signature","artifact")}
        elif kind == "supplier_gate":
            data = {name:payload[name] for name in ("variant","passed","fields","expected","observed",
                                                     "checks","mandate_digest")}
            data.update({name:payload[name] for name in ("mandate_state","approved_epoch","current_epoch")
                         if name in payload})
            data.update({name:payload[name] for name in ("finance","invoice_identity","paid_case_id","idempotency_key")
                         if name in payload})
        else:
            data = {k: payload[k] for k in ("decision","reason","fields") if k in payload}
            if kind == "decision" and "containment" in payload:
                policy = payload["containment"]
                data["containment"] = {"state":policy["state"], "event_ref":label("policy",policy["event_id"])}
                if policy.get("trigger_case_id") == case_id:
                    data["containment"]["trigger_fields"] = policy["trigger_fields"]
        if kind == "approval":
            attestation = payload["attestation"]
            if (attestation["org"] != org or attestation["id"] != case_id
                    or attestation["owner"] != row["actor"]):
                raise HTTPException(503, "approval provenance mismatch")
            data.update({"version": attestation["version"], "epoch": attestation["epoch"],
                         "digest": attestation["digest"], "attestation_verified": True})
        item = {"id":label("evt",row["seq"]), "seq":row["seq"],
                "kind":"presented" if kind == "writer" else kind, "source":ROLE_SOURCE.get(kind,"resource"),
                "actor":label("actor",row["actor"]), "at_ns":row["at_ns"], "data":data,
                "previous":public_head, "resource_commitment":row["hash"]}
        public_head = digest(item)
        item["hash"] = public_head
        projected.append(item)
    return projected, {"case_id":case_id, "seq":projected[-1]["seq"] if projected else 0, "head":public_head}


def check_case(db, org, op):
    if not db.execute("SELECT 1 FROM tx_cases WHERE org=? AND id=?", (org,op)).fetchone():
        raise HTTPException(404, "case unavailable")


def state(db, org, op):
    # Read the committed legs, independently of approval outcome and HTTP status.
    check_case(db, org, op)
    prefix = org + "/"
    accounts = {row[0][len(prefix):]:row[1] for row in db.execute(
        "SELECT name,amount FROM accounts WHERE substr(name,1,?)=?", (len(prefix),prefix))}
    transfers = list(db.execute("SELECT id,grant_id,source,target,amount,payload FROM transactions "
                                "WHERE grant_id IN (?,?) ORDER BY id",(op,op + ":fee")))
    movements = dict.fromkeys(accounts,0)
    def account(s):
        return s[len(prefix):] if s.startswith(prefix) else s
    legs = []
    terms = None
    for row in transfers:
        origin, dest, amount = account(row["source"]), account(row["target"]), row["amount"]
        legs.append({"id":str(row["id"]), "source":origin, "target":dest, "amount":amount})
        movements[origin] = movements.get(origin,0) - amount
        movements[dest] = movements.get(dest,0) + amount
        if row["grant_id"] == op:
            terms = json.loads(row["payload"]).get("terms")
    total = db.execute("SELECT count(*) FROM transactions WHERE substr(source,1,?)=?",
                       (len(prefix),prefix)).fetchone()[0]
    return {"case_id":op,"source":"ledger-reader","at_ns":time.time_ns(),"legs":legs,
            "entries":len(legs),"total_entries":total,"operation_count":int(terms is not None),
            "terms":terms,"balances":accounts,"movements":movements}


def signed_readback(op, challenge, org, ledger, key, pub, *, include_balances=False, include_org_entries=False):
    """Sign the event chain and ledger projection from one read-only snapshot."""
    label = partial(alias,key,op)
    with snapshot(ledger) as db:
        truth = state(db,org,op)
        events, tip = projection(db,org,op,key,pub)
    # Both source queries ran inside one read transaction. Bind that causal fact
    # into the receipt, including for valid snapshots spanning a wall-clock step.
    receipt = {"source":"ledger-reader", "read_at_head":tip["head"],
               "state":"PRESENT" if truth["entries"] else "ABSENT",
               "entries":truth["entries"],"fee_account":label("acct","FEE"),
               "terms":project_terms(truth["terms"],label) if truth["terms"] is not None else None,
               "legs":[{"id":label("entry",row["id"]),"source":label("acct",row["source"]),
                        "target":label("acct",row["target"]),"amount":row["amount"]} for row in truth["legs"]],
               "movements":{label("acct",k):v for k,v in truth["movements"].items()},
               "balances":{label("acct",k):v for k,v in truth["balances"].items()} if include_balances else {},
               "balance_scope":"organization" if include_balances else "case-movements-only"}
    if include_org_entries:
        receipt["organization_entries"] = truth["total_entries"]
    receipt["id"] = label("obs",digest(receipt))
    receipt["at_ns"] = truth["at_ns"]
    signer = observer_signer(key)
    signature = signer.sign(canonical(snapshot_message(op,tip,receipt,challenge)))
    envelope = {"case_id":op,"events":events,"receipt":receipt,"checkpoint":tip,
                "proof":{"challenge":challenge,"public_key":base64.b64encode(
                    signer.public_key().public_bytes_raw()).decode(),"signature":base64.b64encode(signature).decode()}}
    return envelope


def create_app(db_path=None, auth_path=None, key_path=None, public_key_path=None, *,
               observer_pin_path=None, fee_pin_dir=None, fee_policy_dir=None):
    app = FastAPI(title="Meta-BOM AI — pasywny odczyt zasobu", version="1.0")
    @app.middleware("http")
    async def private_v2(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/v2/"):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Vary"] = "Authorization"
        return response

    def paths():
        ledger = db_path or auth.ledger_path()
        public = public_key_path or os.environ.get("MB_TX_PUBLIC_KEY")
        if not public:
            public = str(auth.signing_key_path()) + ".pub"
        return (ledger, auth_path or auth.auth_path(),
                key_path or observer_key_path(),Path(public))
    def keys(alias_path, pub_path):
        try:
            return private_key(alias_path), (Ed25519PublicKey.from_public_bytes(pub_path.read_bytes())
                                            if pub_path.exists() else None)
        except (OSError, ValueError) as exc:
            raise HTTPException(503,"evidence identity unavailable") from exc

    @app.get("/v1/cases/{op}/state",response_model=Readback,response_model_exclude_unset=True)
    def case_state(op: str, creds: HTTPAuthorizationCredentials | None = Depends(bearer)):
        ledger, credentials, _, _ = paths()
        p = authenticate_role(creds,"owner",op,credentials)
        with snapshot(ledger) as db:
            truth = state(db,p.org,op)
            if p.cases is not None:
                # An owner delegated one case cannot query organization-wide balances.
                truth.pop("balances")
                truth.pop("total_entries")
            return truth

    def signed_evidence(op, challenge, p, ledger, alias_path, pub_path):
        key, pub = keys(alias_path,pub_path)
        return signed_readback(op, challenge, p.org, ledger, key, pub,
                               include_balances=p.cases is None)

    @app.get("/v1/cases/{op}/evidence",response_model=Evidence,responses=JSONL_RESPONSE)
    def evidence(op: str, format: str=Query("json",pattern="^(json|jsonl)$"),
                 challenge: str | None=Query(None,pattern="^[0-9a-f]{32,128}$"),
                 creds: HTTPAuthorizationCredentials | None = Depends(bearer)):
        """Signed raw evidence for this case. Use v2 assessment to reconcile fees against independent policy."""
        ledger, credentials, alias_path, pub_path = paths()
        p = authenticate_role(creds,"observer",op,credentials)
        envelope = signed_evidence(op,challenge,p,ledger,alias_path,pub_path)
        if format == "jsonl":
            return Response(canonical(envelope) + b"\n",media_type="application/x-ndjson")
        return envelope

    @app.post("/v2/cases/{op}/policy-context",response_model=PolicyContext)
    def policy_context(op: str, body: PolicyRequest, creds: HTTPAuthorizationCredentials | None = Depends(bearer)):
        """Project a fee account supplied by the case owner before posting. The fee authority signs separately."""
        ledger, credentials, alias_path, pub_path = paths()
        p = authenticate_role(creds,"owner",op,credentials)
        with snapshot(ledger) as db:
            check_case(db,p.org,op)
            row = db.execute("SELECT owner,state FROM tx_cases WHERE org=? AND id=?",(p.org,op)).fetchone()
            if row["owner"] != p.subject:
                raise HTTPException(403,"an approved mandate of this owner is required")
            if row["state"] != "APPROVED" or db.execute(
                    "SELECT 1 FROM transactions WHERE grant_id IN (?,?) LIMIT 1",(op,op+":fee")).fetchone():
                raise HTTPException(409,"policy context requires an approved, unposted mandate")
            key, pub = keys(alias_path,pub_path)
            events, _ = projection(db,p.org,op,key,pub)
            approval = next((e["data"] for e in reversed(events) if e["kind"]=="approval"),None)
            if not approval:
                raise HTTPException(409,"missing reviewed approval")
        return polityka_oplat.make_context(observer_signer(key),p.org,op,approval["digest"],approval["terms"],
                                          body.fee_account,alias(key,op,"acct",body.fee_account),body.challenge)

    @app.get("/v2/cases/{op}/assessment",response_model=Assessment)
    def assessment(op: str, challenge: str=Query(...,pattern="^[0-9a-f]{32,128}$"),
                   creds: HTTPAuthorizationCredentials | None = Depends(bearer)):
        """Verify fresh signed evidence and the independent fee authority for the authenticated organization."""
        ledger, credentials, alias_path, pub_path = paths()
        p = authenticate_role(creds,"observer",op,credentials)
        envelope = signed_evidence(op,challenge,p,ledger,alias_path,pub_path)
        observer_pin = polityka_oplat.read_public_key(observer_pin_path or os.environ.get("MB_TX_OBSERVER_PUBLIC_PIN"))
        fee_pin = polityka_oplat.read_pin(fee_pin_dir or os.environ.get("MB_TX_FEE_POLICY_PINS"),p.org)
        # Prohibit reusing either the observer key or the approval service key as a separate fee authority.
        if fee_pin in (observer_pin,polityka_oplat.read_public_key(pub_path)):
            fee_pin = None
        approval = next((e["data"] for e in reversed(envelope["events"]) if e["kind"]=="approval"),None)
        signed = polityka_oplat.published_policy(fee_policy_dir or os.environ.get("MB_TX_FEE_POLICY_DIR"),
                                                p.org,op,fee_pin,approval)
        result = witness_v2.cyclometer(envelope,fee_policy=signed,policy_public_key=fee_pin,
                                       observer_public_key=observer_pin,expected_case=op,challenge=challenge)
        return {"evidence":envelope,"fee_policy":signed,"assessment":result}

    @app.get("/v1/events",response_model=EventPage,responses=JSONL_RESPONSE)
    def stream(after: int=Query(0,ge=0), case_id: str|None=None,
               limit: int=Query(100,ge=1,le=500), format: str=Query("json",pattern="^(json|jsonl)$"),
               creds: HTTPAuthorizationCredentials|None=Depends(bearer)):
        ledger, credentials, alias_path, pub_path = paths()
        p = authenticate_role(creds,"observer",case_id,credentials)
        key, pub = keys(alias_path,pub_path)
        with snapshot(ledger) as db:
            if case_id:
                check_case(db,p.org,case_id)
            clauses, params = ["org=?","seq>?"],[p.org,after]
            cases = [case_id] if case_id else p.cases
            if cases is not None:
                clauses.append("op IN (" + ",".join("?" for _ in cases) + ")")
                params.extend(cases)
            rows = list(db.execute("SELECT seq,op FROM tx_events WHERE " + " AND ".join(clauses) +
                                   " ORDER BY seq LIMIT ?",[*params,limit]))
            by_case = {}
            for row in rows:
                op = row["op"]
                if op not in by_case:
                    events, _ = projection(db,p.org,op,key,pub)
                    by_case[op] = {e["seq"]:e for e in events}
            data = [dict(case_id=row["op"],event=by_case[row["op"]][row["seq"]]) for row in rows]
        cursor = rows[-1]["seq"] if rows else after
        if format == "jsonl":
            return Response(b"".join(canonical(x)+b"\n" for x in data), media_type="application/x-ndjson",
                            headers={"X-Next-Cursor": str(cursor)})
        return {"events":data,"next_cursor":cursor}

    return app


app = create_app()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Provision a raw Ed25519 public key for external clients")
    cli.add_argument("--export-public", required=True, type=Path)
    args = cli.parse_args()
    internal_path = observer_key_path()
    if args.export_public.resolve() == internal_path.resolve():
        cli.error("public export must use a separate destination")
    public = observer_signer(private_key(internal_path)).public_key().public_bytes_raw()
    # An existing different verifier key must never be overwritten by an implicit key rotation.
    if args.export_public.exists():
        if args.export_public.read_bytes() != public:
            cli.error("existing verifier key differs")
    else:
        with args.export_public.open("xb") as f:
            f.write(public)
