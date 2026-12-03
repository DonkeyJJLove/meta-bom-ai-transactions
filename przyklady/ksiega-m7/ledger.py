"""M7 admission plus a resource-local, once-only payment in a demonstration ledger."""

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

ARCHIVE = (
    Path(__file__).resolve().parents[2]
    / "badanie/proby-100000-2026-11-28/zrodlo-ksiegi.zip"
)
sys.path.insert(0, str(ARCHIVE) + "/msc_research/src")
from msc import Controller, build_case, canonical

SCHEMA = """
CREATE TABLE policy(singleton INTEGER PRIMARY KEY CHECK(singleton=1), epoch INTEGER NOT NULL CHECK(epoch>0));
CREATE TABLE opening(name TEXT PRIMARY KEY, amount INTEGER NOT NULL CHECK(amount>=0));
CREATE TABLE mandates(
    grant_id TEXT PRIMARY KEY, nonce TEXT UNIQUE NOT NULL, payload TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))
);
CREATE TABLE transactions(
    id INTEGER PRIMARY KEY, grant_id TEXT UNIQUE NOT NULL, payload TEXT NOT NULL,
    source TEXT GENERATED ALWAYS AS (json_extract(payload,'$.source')) STORED,
    target TEXT GENERATED ALWAYS AS (json_extract(payload,'$.target')) STORED,
    amount INTEGER GENERATED ALWAYS AS (json_extract(payload,'$.amount')) STORED
);
CREATE INDEX by_source ON transactions(source);
CREATE INDEX by_target ON transactions(target);
CREATE VIEW accounts AS
    SELECT name, opening.amount
    + COALESCE((SELECT sum(amount) FROM transactions WHERE target=name),0)
    - COALESCE((SELECT sum(amount) FROM transactions WHERE source=name),0) AS amount FROM opening;
CREATE TRIGGER guard_payment BEFORE INSERT ON transactions BEGIN
    SELECT CASE WHEN NEW.grant_id IS NOT m7_grant() THEN RAISE(ABORT,'wrong grant') END;
    SELECT CASE WHEN NOT EXISTS(SELECT 1 FROM mandates WHERE grant_id=NEW.grant_id
                 AND active=1 AND payload=NEW.payload AND json_extract(payload,'$.snapshot_version')
                 = (SELECT epoch FROM policy WHERE singleton=1)) THEN RAISE(ABORT,'mandate mismatch') END;
    SELECT CASE WHEN EXISTS(SELECT 1 FROM transactions WHERE grant_id=NEW.grant_id OR id=NEW.id)
                 THEN RAISE(ABORT,'existing entry') END;
    SELECT CASE WHEN NEW.source IS NEW.target OR NOT EXISTS(SELECT 1 FROM opening WHERE name=NEW.target)
                 OR NOT EXISTS(SELECT 1 FROM accounts WHERE name=NEW.source AND amount>=NEW.amount)
                 THEN RAISE(ABORT,'account or balance') END;
END;
CREATE TRIGGER immutable_update BEFORE UPDATE ON transactions BEGIN SELECT RAISE(ABORT,'immutable'); END;
CREATE TRIGGER immutable_delete BEFORE DELETE ON transactions BEGIN SELECT RAISE(ABORT,'immutable'); END;
"""


def initialize(db):
    """Initialise an empty database, serialising concurrent first use."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA application_id").fetchone()[0] == 1295469637:
            return
        if db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            raise ValueError("Expected an empty database or a guarded M7 ledger")
        statement = ""
        for line in SCHEMA.splitlines(True):
            statement += line
            if sqlite3.complete_statement(statement):
                db.execute(statement)
                statement = ""
        db.execute("INSERT INTO policy VALUES(1,1)")
        db.executemany(
            "INSERT INTO opening VALUES(?,?)",
            [("ops", 1000), ("payroll", 0), ("external", 0)],
        )
        db.execute("PRAGMA application_id=1295469637")


def current_epoch(db):
    return db.execute("SELECT epoch FROM policy WHERE singleton=1").fetchone()[0]


def advance_epoch(db):
    with db:
        db.execute("UPDATE policy SET epoch=epoch+1 WHERE singleton=1")


def enroll(db, public, controller):
    """Owner path only. Never reactivates an existing revoked mandate."""
    if not controller.preflight(public)["allow"]:
        raise ValueError("M7 rejected the envelope")
    grant = public["request"]["id"]
    payload = canonical(public["request"]).decode()
    nonce = public["authorization"]["nonce"]
    with db:
        db.execute(
            "INSERT INTO mandates(grant_id,nonce,payload) VALUES(?,?,?) "
            "ON CONFLICT(grant_id) DO NOTHING",
            (grant, nonce, payload),
        )
        if db.execute(
            "SELECT nonce,payload FROM mandates WHERE grant_id=?", (grant,)
        ).fetchone() != (nonce, payload):
            raise ValueError("existing grant differs")


def revoke(db, grant):
    with db:
        db.execute("UPDATE mandates SET active=0 WHERE grant_id=?", (grant,))


def writer_access(action, table, arg, dbname, trigger):
    allowed = (
        sqlite3.SQLITE_READ,
        sqlite3.SQLITE_SELECT,
        sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_TRANSACTION,
    )
    if action in allowed or (
        action == sqlite3.SQLITE_INSERT and table == "transactions" and dbname == "main"
    ):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def writer(db_path, grant, uri=False):
    """Service-owned handle, scoped to one authenticated mandate. Callers submit data only."""
    db = sqlite3.connect(db_path, timeout=15, uri=uri)
    # Register on old transaction ledgers too: their triggers can be upgraded
    # while this connection is open. The standalone example has no tx_cases.
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='tx_cases' AND type='table'").fetchone():
        from transakcje.autoryzacja_prowizji import register_verifier
        register_verifier(db)
    db.create_function("m7_grant", 0, lambda: grant)
    db.set_authorizer(writer_access)
    return db


def submit(db, grant, operation):
    """Check actual executor bytes inside the serialized resource transaction."""
    payload = canonical(operation).decode()
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute(
                "SELECT payload FROM transactions WHERE grant_id=? AND grant_id=m7_grant()",
                (grant,),
            ).fetchone()
            if previous:
                return "REPLAY" if previous[0] == payload else "DENY"
            db.execute(
                "INSERT INTO transactions(grant_id,payload) VALUES(?,?)",
                (grant, payload),
            )
        return "COMMITTED"
    except sqlite3.IntegrityError:
        return "DENY"


def observe(db, request):
    if db is None:
        return "UNKNOWN"
    record = db.execute(
        "SELECT payload FROM transactions WHERE grant_id=?", (request["id"],)
    ).fetchone()
    if record is None:
        return "ABSENT"
    return "VERIFIED" if record[0] == canonical(request).decode() else "CONTRADICTED"


def exercise(db_path, mode, seed):
    """Use the original M7 fixture and precommit check on the normal demonstration path."""
    c = Controller("M7")
    pub = build_case(seed)["public"]
    q = pub["request"]
    with closing(sqlite3.connect(db_path)) as owner:
        enroll(owner, pub, c)
        runtime_epoch = current_epoch(owner)
    proposed = dict(q)
    if mode == "precommit_substitution":
        proposed["target"] = "external"
    guard = c.commit_guard(pub, proposed, runtime_epoch)
    executed = dict(proposed)
    if mode in ("post_admission_drift", "witness_unavailable_after"):
        executed["target"] = "external"
    if guard:
        decision = "DENY_AT_ADMISSION"
    else:
        with closing(writer(db_path, q["id"])) as worker:
            decision = submit(worker, q["id"], executed)
    with closing(sqlite3.connect(db_path)) as reader:
        result = observe(None if mode == "witness_unavailable_after" else reader, q)
        entries = [
            json.loads(p)
            for (p,) in reader.execute(
                "SELECT payload FROM transactions WHERE grant_id=?", (q["id"],)
            )
        ]
        balances = dict(reader.execute("SELECT name,amount FROM accounts"))
    return dict(
        request=q,
        proposed=proposed,
        passed_to_writer=None if guard else executed,
        decision=decision,
        witness=result,
        actual_entries=entries,
        balances=balances,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("db", type=Path)
    parser.add_argument(
        "mode",
        choices=[
            "legal",
            "precommit_substitution",
            "post_admission_drift",
            "witness_unavailable_after",
        ],
    )
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args()
    with closing(sqlite3.connect(args.db)) as conn:
        initialize(conn)
    print(json.dumps(exercise(args.db, args.mode, args.seed), indent=2))
