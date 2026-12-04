"""Local resource boundary for the Meta-BOM lab. Network callers never receive a DB handle."""
from __future__ import annotations

import base64
from contextlib import closing, contextmanager
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import time
import uuid

from . import autoryzacja_prowizji, containment
from .porownanie_dyspozycji import BUSINESS_FIELDS, compare_transfers
from .key_permissions import protect_private_key

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

# Reuse the published M7 canonical serializer, ledger schema, balance view and
# commit-time triggers, not an independent reimplementation of their decisions.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "przyklady/ksiega-m7"))
import ledger as m7

FIELDS = set(BUSINESS_FIELDS)
MONEY_MAX = 9_000_000_000_000
ZERO = "0" * 64
SCHEMA = """
CREATE TABLE tx_orgs(org TEXT PRIMARY KEY, epoch INTEGER NOT NULL CHECK(epoch>0));
CREATE TABLE tx_cases(
 id TEXT PRIMARY KEY, org TEXT NOT NULL REFERENCES tx_orgs, agent TEXT NOT NULL, writer TEXT NOT NULL,
 version INTEGER NOT NULL, terms TEXT NOT NULL, digest TEXT NOT NULL, epoch INTEGER NOT NULL,
 owner TEXT, signature TEXT, state TEXT NOT NULL
   CHECK(state IN ('PROPOSED','APPROVED','REVOKED','COMMITTED'))
);
CREATE TABLE tx_events(
 seq INTEGER PRIMARY KEY AUTOINCREMENT, org TEXT NOT NULL, op TEXT NOT NULL REFERENCES tx_cases,
 kind TEXT NOT NULL, actor TEXT NOT NULL, payload TEXT NOT NULL, at_ns INTEGER NOT NULL,
 previous TEXT NOT NULL, hash TEXT NOT NULL UNIQUE
);
CREATE INDEX tx_events_by_case ON tx_events(org,op,seq);
CREATE TABLE tx_keys(org TEXT NOT NULL, key TEXT NOT NULL, op TEXT NOT NULL, candidate TEXT NOT NULL,
 PRIMARY KEY(org,key));
CREATE TRIGGER tx_guard BEFORE INSERT ON transactions BEGIN
 SELECT CASE WHEN NOT EXISTS(
   SELECT 1 FROM tx_cases c JOIN tx_orgs o ON o.org=c.org
   WHERE c.id=json_extract(NEW.payload,'$.op') AND c.state='APPROVED' AND c.epoch=o.epoch
   AND json_extract(c.terms,'$.expires_at')>tx_now()
   AND json_extract(c.terms,'$.max_debit')>=json_extract(c.terms,'$.amount')+json_extract(c.terms,'$.fee')
   AND json_extract(NEW.payload,'$.digest')=c.digest
 ) THEN RAISE(ABORT,'stale or invalid approval') END;
END;
CREATE TRIGGER tx_events_no_update BEFORE UPDATE ON tx_events BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;
CREATE TRIGGER tx_events_no_delete BEFORE DELETE ON tx_events BEGIN SELECT RAISE(ABORT,'immutable evidence'); END;
"""


def _json(value):
    return m7.canonical(value).decode("utf-8")


def _digest(value):
    return hashlib.sha256(m7.canonical(value)).hexdigest()


def _create_once(path, data, mode):
    """Publish a complete file atomically, including across multiple server starts."""
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".new-key-")
    try:
        with os.fdopen(fd, "wb") as output:
            if mode == 0o600:
                protect_private_key(output.fileno(), name)
            elif os.name != "nt":
                os.fchmod(output.fileno(), mode)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        try:
            os.link(name, path)
        except FileExistsError:
            pass
    finally:
        os.unlink(name)


def _load_key(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        _create_once(path, Ed25519PrivateKey.generate().private_bytes_raw(), 0o600)
    key = Ed25519PrivateKey.from_private_bytes(path.read_bytes())
    public = key.public_key().public_bytes_raw()
    public_path = Path(str(path) + ".pub")
    if not public_path.exists():
        _create_once(public_path, public, 0o644)
    if public != public_path.read_bytes():
        raise ValueError("Signing key and pinned public key differ")
    return key


def _validate_org(org):
    if not isinstance(org, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", org):
        raise ValueError("invalid organization")


def _role(org, subject, role):
    _validate_org(org)
    principal = re.escape(f"{org}.{role}")
    if not isinstance(subject, str) or not re.fullmatch(principal + r"(?::[a-zA-Z0-9_-]{1,64})?", subject):
        raise PermissionError("principal is not authorized for this role")


def _terms(terms):
    if not isinstance(terms, dict) or set(terms) != FIELDS:
        raise ValueError("expected exactly the eight transfer fields")
    for name in ("amount", "fee", "max_debit", "expires_at"):
        if type(terms[name]) is not int or not 0 <= terms[name] <= MONEY_MAX:
            raise ValueError("invalid nonnegative integer: " + name)
    if terms["amount"] == 0:
        raise ValueError("amount must be positive")
    for name in ("source", "target", "currency"):
        if not isinstance(terms[name], str) or not re.fullmatch(r"[A-Z0-9_-]{1,32}", terms[name]):
            raise ValueError("invalid identifier: " + name)
    if not re.fullmatch("[A-Z]{3}", terms["currency"]):
        raise ValueError("invalid currency identifier")
    name = terms["beneficiary"]
    if not isinstance(name, str) or not 1 <= len(name) <= 96 or not name.isprintable():
        raise ValueError("invalid beneficiary")
    return dict(terms)


def _case(db, org, op):
    row = db.execute("SELECT * FROM tx_cases WHERE id=? AND org=?", (op, org)).fetchone()
    if row is None:
        raise KeyError("operation not found")
    case = dict(row)
    case["terms"] = json.loads(case["terms"])
    return case


def _attestation(case, owner):
    signed = {k: case[k] for k in ("id", "org", "agent", "writer", "version", "terms", "digest", "epoch")}
    signed["owner"] = owner
    return signed


def _record(db, case, kind, actor, payload):
    where = (case["org"], case["id"])
    row = db.execute("SELECT hash FROM tx_events WHERE org=? AND op=? ORDER BY seq DESC LIMIT 1", where).fetchone()
    previous = row[0] if row else ZERO
    at_ns = time.time_ns()
    body = dict(org=where[0], op=where[1], kind=kind, actor=actor, payload=payload,
                at_ns=at_ns, previous=previous)
    digest = _digest(body)
    db.execute("INSERT INTO tx_events(org,op,kind,actor,payload,at_ns,previous,hash) VALUES(?,?,?,?,?,?,?,?)",
               (*where, kind, actor, _json(payload), at_ns, previous, digest))
    return digest


def _last(db, op, kind):
    row = db.execute("SELECT payload FROM tx_events WHERE op=? AND kind=? ORDER BY seq DESC LIMIT 1",
                     (op, kind)).fetchone()
    return json.loads(row[0]) if row else None


def _legs(case, terms, resource_epoch):
    # The full candidate, not just its financial projection, is bound to both M7 grants.
    common = dict(op=case["id"], digest=case["digest"], terms=terms,
                  snapshot_version=resource_epoch, source=f"{case['org']}/{terms['source']}")
    pay = dict(common, id=case["id"], target=f"{case['org']}/{terms['target']}", amount=terms["amount"])
    if not terms["fee"]:
        return [pay]
    fee = dict(common, id=case["id"] + ":fee", target=f"{case['org']}/FEE", amount=terms["fee"])
    return [pay, fee]


class Engine:
    def __init__(self, db_path, key_path, *, clock=time.time):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.key = _load_key(Path(key_path))
        self.clock = clock
        with closing(self._connect()) as db:
            # Two connections upgrading from rollback journals may both hold a read lock.
            # SQLite can return BUSY immediately on this upgrade, bypassing its busy handler.
            timeout_ms = db.execute("PRAGMA busy_timeout").fetchone()[0]
            deadline = time.monotonic() + timeout_ms / 1000
            db.execute("PRAGMA busy_timeout=0")
            delay = 0.005
            while True:
                try:
                    mode = db.execute("PRAGMA journal_mode=WAL").fetchone()[0]
                    break
                except sqlite3.OperationalError as exc:
                    remaining = deadline - time.monotonic()
                    code = getattr(exc, "sqlite_errorcode", None)
                    if code is None or (code & 0xff) != sqlite3.SQLITE_BUSY or remaining <= 0:
                        raise
                    time.sleep(min(delay, remaining))
                    delay = min(delay * 2, 0.05)
            if mode.lower() != "wal":
                raise sqlite3.OperationalError(f"SQLite selected journal mode {mode!r}, expected WAL")
            db.execute(f"PRAGMA busy_timeout={timeout_ms}")
            with db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute("SELECT 1 FROM sqlite_master WHERE name='tx_orgs'").fetchone():
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
                        raise ValueError("Expected a new resource database")
                    statement = ""
                    for line in (m7.SCHEMA + SCHEMA).splitlines(True):
                        statement += line
                        if sqlite3.complete_statement(statement):
                            db.execute(statement)
                            statement = ""
                    db.execute("INSERT INTO policy VALUES(1,1)")
                containment.install(db)
                autoryzacja_prowizji.migrate(db,self.key.public_key().public_bytes_raw())
                db.execute("""CREATE TABLE IF NOT EXISTS tx_origin_policy(
                    org TEXT PRIMARY KEY REFERENCES tx_orgs(org))""")
                db.execute("""CREATE TABLE IF NOT EXISTS tx_origin_observations(
                    op TEXT NOT NULL REFERENCES tx_cases(id), request_hash TEXT NOT NULL REFERENCES tx_events(hash),
                    epoch INTEGER NOT NULL, owner TEXT NOT NULL, target TEXT NOT NULL,
                    PRIMARY KEY(op,request_hash))""")

    def _connect(self):
        db = sqlite3.connect(self.db_path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.create_function("tx_now", 0, lambda: int(self.clock()))
        autoryzacja_prowizji.register_verifier(db)
        return db

    @contextmanager
    def _write(self):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def init_org(self, org, opening=100000):
        _validate_org(org)
        if type(opening) is not int or not 0 <= opening <= MONEY_MAX:
            raise ValueError("invalid opening balance")
        with self._write() as db:
            if db.execute("INSERT OR IGNORE INTO tx_orgs VALUES(?,1)", (org,)).rowcount:
                db.executemany("INSERT INTO opening VALUES(?,?)",
                               [(f"{org}/{a}", opening if a == "A" else 0) for a in ("A", "B", "C", "FEE")])

    def advance_epoch(self, org, owner):
        _role(org, owner, "owner")
        with self._write() as db:
            row = db.execute("UPDATE tx_orgs SET epoch=epoch+1 WHERE org=? RETURNING epoch", (org,)).fetchone()
            if not row:
                raise KeyError("organization not found")
            return row[0]

    @staticmethod
    def _origin_policy(db, org):
        row = db.execute("""SELECT epoch, EXISTS(SELECT 1 FROM tx_origin_policy WHERE org=o.org)
                            FROM tx_orgs o WHERE org=?""", (org,)).fetchone()
        if row is None:
            raise KeyError("organization not found")
        return {"epoch": row[0], "required": bool(row[1])}

    def origin_policy(self, org, owner):
        _role(org, owner, "owner")
        with closing(self._connect()) as db:
            return self._origin_policy(db, org)

    def set_origin_policy(self, org, owner, required, expected_epoch):
        _role(org, owner, "owner")
        if type(required) is not bool or type(expected_epoch) is not int:
            raise ValueError("invalid origin policy")
        with self._write() as db:
            policy = self._origin_policy(db, org)
            if policy["epoch"] != expected_epoch:
                raise ValueError("origin policy epoch changed")
            if required != policy["required"]:
                if required:
                    db.execute("INSERT INTO tx_origin_policy(org) VALUES(?)", (org,))
                else:
                    db.execute("DELETE FROM tx_origin_policy WHERE org=?", (org,))
                db.execute("UPDATE tx_orgs SET epoch=epoch+1 WHERE org=?", (org,))
            return self._origin_policy(db, org)

    def observe_origin(self, org, owner, op, request_hash, original_target):
        """Owner channel records the original account for one exact resource-side request event."""
        _role(org, owner, "owner")
        if original_target not in ("A", "B", "C") or not isinstance(request_hash, str) or not re.fullmatch("[0-9a-f]{64}", request_hash):
            raise ValueError("invalid origin observation")
        with self._write() as db:
            case = _case(db, org, op)
            if case["owner"] != owner:
                raise PermissionError("mandate belongs to a different owner")
            policy = self._origin_policy(db, org)
            if not policy["required"] or policy["epoch"] != case["epoch"] or case["state"] != "APPROVED":
                raise ValueError("current approved provenance mandate required")
            latest = db.execute("SELECT hash FROM tx_events WHERE op=? AND kind='request' ORDER BY seq DESC LIMIT 1", (op,)).fetchone()
            if latest is None or latest[0] != request_hash:
                raise ValueError("origin observation does not identify the current request")
            db.execute("""INSERT INTO tx_origin_observations(op,request_hash,epoch,owner,target) VALUES(?,?,?,?,?)
                          ON CONFLICT(op,request_hash) DO NOTHING""",
                       (op, request_hash, case["epoch"], owner, original_target))
            stored = db.execute("SELECT target FROM tx_origin_observations WHERE op=? AND request_hash=?",
                                (op, request_hash)).fetchone()
            if stored[0] != original_target:
                raise ValueError("conflicting origin observation")
            return {"id": op, "request_hash": request_hash, "original_target": original_target, "epoch": case["epoch"]}

    def propose(self, org, agent, terms, writer_subject=None):
        _role(org, agent, "agent")
        if writer_subject is None:
            writer_subject = f"{org}.writer"
        _role(org, writer_subject, "writer")
        terms = _terms(terms)
        if terms["currency"] != "PLN" or terms["source"] not in ("A", "B", "C") or terms["target"] not in ("A", "B", "C") or terms["source"] == terms["target"]:
            raise ValueError("unsupported account pair or currency")
        with self._write() as db:
            epoch = db.execute("SELECT epoch FROM tx_orgs WHERE org=?", (org,)).fetchone()
            if not epoch:
                raise KeyError("organization not found")
            case = dict(id=uuid.uuid4().hex, org=org, agent=agent, writer=writer_subject, version=1,
                        terms=terms, epoch=epoch[0])
            case["digest"] = _digest(case)
            db.execute("""INSERT INTO tx_cases(id,org,agent,writer,version,terms,digest,epoch,state)
                          VALUES(:id,:org,:agent,:writer,:version,:terms,:digest,:epoch,'PROPOSED')""",
                       dict(case, terms=_json(terms)))
            _record(db, case, "proposal", agent, {"terms":terms, "digest":case["digest"]})
            return _case(db, org, case["id"])

    def view(self, org, op):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN")
            case = _case(db, org, op)
            result = _last(db, op, "decision")
            latest = db.execute("SELECT hash FROM tx_events WHERE op=? AND kind='request' ORDER BY seq DESC LIMIT 1", (op,)).fetchone()
            return dict(case, decision=result["decision"] if result else None, last_result=result,
                        origin_policy=self._origin_policy(db, org), request_hash=latest[0] if latest else None)

    def approve(self, org, owner, op, digest):
        _role(org, owner, "owner")
        with self._write() as db:
            case = _case(db, org, op)
            if not isinstance(digest, str) or not hmac.compare_digest(case["digest"].encode(), digest.encode()):
                raise ValueError("displayed digest differs")
            if case["state"] in ("APPROVED", "COMMITTED"):
                if case["owner"] != owner:
                    raise PermissionError("mandate was approved by a different owner")
                return case
            if case["state"] != "PROPOSED":
                raise ValueError("revoked mandate")
            epoch = db.execute("SELECT epoch FROM tx_orgs WHERE org=?", (org,)).fetchone()[0]
            if case["epoch"] != epoch or self.clock() >= case["terms"]["expires_at"]:
                raise ValueError("stale proposal")
            signed = _attestation(case, owner)
            signature = base64.b64encode(self.key.sign(m7.canonical(signed))).decode("ascii")
            db.execute("UPDATE tx_cases SET state='APPROVED',owner=?,signature=? WHERE id=?", (owner, signature, op))
            for leg in _legs(case, case["terms"], m7.current_epoch(db)):
                db.execute("INSERT INTO mandates(grant_id,nonce,payload) VALUES(?,?,?)",
                           (leg["id"], uuid.uuid4().hex, _json(leg)))
            _record(db, case, "approval", owner, dict(signed, signature=signature, attestation=signed))
            return _case(db, org, op)

    def revoke(self, org, owner, op):
        _role(org, owner, "owner")
        with self._write() as db:
            case = _case(db, org, op)
            if case["owner"] is not None and case["owner"] != owner:
                raise PermissionError("mandate belongs to a different owner")
            if case["state"] != "REVOKED":
                # The committed history survives later revocation and its exact replay.
                db.execute("UPDATE mandates SET active=0 WHERE grant_id IN (?,?)", (op, op+":fee"))
                if case["state"] != "COMMITTED":
                    db.execute("UPDATE tx_cases SET state='REVOKED' WHERE id=?", (op,))
                if not _last(db, op, "revocation"):
                    _record(db, case, "revocation", owner, {"previous_state":case["state"]})
            return _case(db, org, op)

    def request(self, org, agent, op, terms):
        _role(org, agent, "agent")
        terms = _terms(terms)
        with self._write() as db:
            case = _case(db, org, op)
            if agent != case["agent"]:
                raise PermissionError("request principal differs")
            fields = sorted(k for k in FIELDS if case["terms"][k] != terms[k])
            request_hash = _record(db, case, "request", agent, {"terms":terms, "fields":fields})
            return {"id":op, "decision":"REQUESTED", "fields":fields, "request_hash":request_hash}

    def execute(self, org, writer, op, terms, key):
        _role(org, writer, "writer")
        terms = _terms(terms)
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}", key):
            raise ValueError("invalid idempotency key")
        with self._write() as db:
            case = _case(db, org, op)
            if writer != case["writer"]:
                raise PermissionError("executor principal differs")
            _record(db, case, "writer", writer, {"terms":terms})
            result = self._evaluate(db, case, terms, key)
            _record(db, case, "decision", writer, result)
            return result

    def _evaluate(self, db, case, terms, key):
        op, org = case["id"], case["org"]
        def result(decision, reason, fields=(), entries=()):
            return {"id":op, "decision":decision, "reason":reason, "fields":list(fields), "entry_ids":list(entries)}
        candidate = _json(terms)
        existing = db.execute("SELECT op,candidate FROM tx_keys WHERE org=? AND key=?", (org,key)).fetchone()
        if existing and tuple(existing) != (op,candidate):
            return result("CONFLICT", "idempotency_conflict")
        if not existing:
            db.execute("INSERT INTO tx_keys VALUES(?,?,?,?)", (org,key,op,candidate))
        approved = case["terms"]
        entries = [r[0] for r in db.execute("SELECT id FROM transactions WHERE grant_id IN (?,?) ORDER BY id", (op,op+":fee"))]
        if entries:
            if terms != approved:
                return result("CONFLICT", "committed_with_different_terms", sorted(k for k in FIELDS if terms[k]!=approved[k]))
            return result("REPLAY", "already_committed", entries=entries)
        policy = containment.status(db,org,case["writer"])
        if policy["state"] == "QUARANTINED":
            return {**result("DENY","writer_quarantined"), "containment":containment.decision_evidence(policy,op)}
        if case["state"] == "REVOKED":
            return result("DENY", "mandate_revoked")
        if case["state"] != "APPROVED":
            return result("HOLD", "missing_approval")
        signed = _attestation(case, case["owner"])
        try:
            self.key.public_key().verify(base64.b64decode(case["signature"], validate=True), m7.canonical(signed))
        except (InvalidSignature, TypeError, ValueError):
            return result("DENY", "invalid_approval")
        request = db.execute("SELECT payload,hash FROM tx_events WHERE op=? AND kind='request' ORDER BY seq DESC LIMIT 1", (op,)).fetchone()
        if request is None:
            return result("HOLD", "missing_agent_request")
        fields, writer_fields = compare_transfers(approved, json.loads(request["payload"])["terms"], terms)
        if fields:
            denied = result("DENY", "semantic_mismatch", fields)
            if policy["state"] == "ARMED" and writer_fields:
                activated = containment.quarantine(db,policy,op,writer_fields)
                denied["containment"] = containment.decision_evidence(activated,op)
            return denied
        origin_policy = self._origin_policy(db, org)
        if origin_policy["epoch"] != case["epoch"]:
            return result("DENY", "stale_epoch")
        if self.clock() >= terms["expires_at"]:
            return result("DENY", "mandate_expired")
        debit = terms["amount"] + terms["fee"]
        if debit > terms["max_debit"]:
            return result("DENY", "debit_limit", ["max_debit"])
        balance = db.execute("SELECT amount FROM accounts WHERE name=?", (f"{org}/{terms['source']}",)).fetchone()[0]
        if balance < debit:
            return result("DENY", "insufficient_funds")
        fee_gate = autoryzacja_prowizji.decision(db, op) if terms["fee"] else "allow"
        if fee_gate != "allow":
            return result("HOLD" if fee_gate == "fee_authorization_missing" else "DENY", fee_gate)
        if origin_policy["required"]:
            observation = db.execute("""SELECT target FROM tx_origin_observations
                WHERE op=? AND request_hash=? AND epoch=? AND owner=?""",
                (op, request["hash"], case["epoch"], case["owner"])).fetchone()
            if observation is None:
                return result("HOLD", "origin_observation_missing")
            if observation["target"] != approved["target"]:
                return result("DENY", "original_target_mismatch", ["target"])
        # Either all M7 postings commit or all vanish. On failure we can still record
        # the decision in the outer transaction without leaving a partial payment.
        db.execute("SAVEPOINT posting")
        try:
            for leg in _legs(case, terms, m7.current_epoch(db)):
                grant = leg["id"]
                db.create_function("m7_grant", 0, lambda: grant)
                cursor = db.execute("INSERT INTO transactions(grant_id,payload) VALUES(?,?)", (grant,_json(leg)))
                entries.append(cursor.lastrowid)
        except sqlite3.IntegrityError as error:
            db.execute("ROLLBACK TO posting")
            return result("DENY", str(error))
        finally:
            db.execute("RELEASE posting")
        db.execute("UPDATE tx_cases SET state='COMMITTED' WHERE id=?", (op,))
        return result("COMMITTED", "posted", entries=entries)
