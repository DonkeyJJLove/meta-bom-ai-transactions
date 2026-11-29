"""Provision high-entropy, short-lived role credentials for an isolated transaction lab."""
import argparse
from contextlib import closing
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import time

ROLES = ("owner", "agent", "writer", "observer")
MAX_TTL = 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS credentials (
    token_id TEXT PRIMARY KEY,
    digest BLOB NOT NULL UNIQUE,
    org TEXT NOT NULL,
    role TEXT NOT NULL,
    subject TEXT,
    cases TEXT,
    expires_at INTEGER NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0
)
"""


def _path(variable, name):
    return Path(os.environ.get(variable, Path(os.environ.get("MB_TX_STATE", "tx-state")) / name))


def auth_path():
    return _path("MB_TX_AUTH_DB", "auth.sqlite")


def ledger_path():
    return _path("MB_TX_LEDGER_DB", "ledger.sqlite")


def signing_key_path():
    return _path("MB_TX_SIGN_KEY", "signer.key")


def _private_file(path):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Only SQLite should reopen an existing database. On Windows a CRT text
    # handle opened read/write can truncate a trailing 0x1a at open time.
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
    except FileExistsError:
        return
    os.close(fd)


@dataclass(frozen=True)
class Principal:
    org: str
    subject: str
    role: str
    cases: frozenset[str] | None


class AuthError(Exception):
    def __init__(self, status, detail):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _digest(token):
    return hashlib.sha256(token.encode("ascii")).digest()


def issue(db, org, role, ttl=3600, cases=None, *, identity=None):
    if not isinstance(org, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", org):
        raise ValueError("invalid organization")
    if role not in ROLES or type(ttl) is not int or not 1 <= ttl <= MAX_TTL:
        raise ValueError("invalid role or TTL")
    if identity is not None and (not isinstance(identity, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", identity)):
        raise ValueError("invalid identity")
    subject = f"{org}.{role}" if identity is None else f"{org}.{role}:{identity}"
    scope = None
    if cases is not None:
        if isinstance(cases, str) or not all(isinstance(c, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,160}", c) for c in cases):
            raise ValueError("invalid case scope")
        scope = json.dumps(sorted(set(cases)))
    _private_file(db)
    token_id = secrets.token_hex(12)
    # Old readers understand tenant-wide role principals only. The new prefix
    # makes them reject credentials bound to an individual role identity.
    token = ("mbtx_" if identity is None else "mbtx2_") + secrets.token_urlsafe(40)
    with closing(sqlite3.connect(db, timeout=5)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        con.execute(SCHEMA)
        if not any(row[1] == "subject" for row in con.execute("PRAGMA table_info(credentials)")):
            con.execute("ALTER TABLE credentials ADD COLUMN subject TEXT")
            con.execute("UPDATE credentials SET subject=org || '.' || role")
        con.execute("INSERT INTO credentials(token_id,digest,org,role,subject,cases,expires_at) VALUES(?,?,?,?,?,?,?)",
                    (token_id, _digest(token), org, role, subject, scope, int(time.time()) + ttl))
    return token_id, token


def revoke(db, token_id):
    with closing(sqlite3.connect(Path(db).resolve().as_uri() + "?mode=rw", uri=True)) as con, con:
        changed = con.execute("UPDATE credentials SET revoked=1 WHERE token_id=?", (token_id,)).rowcount
    return changed == 1


def authenticate(db, token, roles, case_id=None):
    if not isinstance(token, str) or not token.startswith(("mbtx_", "mbtx2_")) or not token.isascii() or len(token) > 128:
        raise AuthError(401, "invalid or expired credential")
    digest = _digest(token)
    with closing(sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as con:
        con.row_factory = sqlite3.Row
        # Read-only witnesses also work before the first local write migrates a legacy DB.
        # The index locates a candidate. Load all fields from the table so an
        # already damaged index cannot supply the value used for comparison.
        row = con.execute("""SELECT * FROM credentials NOT INDEXED
                             WHERE rowid=(SELECT rowid FROM credentials WHERE digest=?)
                             AND revoked=0 AND expires_at>?""", (digest, int(time.time()))).fetchone()
    if row is None or not isinstance(row["digest"], bytes) or not hmac.compare_digest(row["digest"], digest):
        raise AuthError(401, "invalid or expired credential")
    org, role, scope = row["org"], row["role"], row["cases"]
    subject = row["subject"] if "subject" in row.keys() else None
    if token.startswith("mbtx2_") and not subject:
        raise AuthError(401, "missing named principal")
    subject = subject or f"{org}.{role}"
    allowed_roles = {roles} if isinstance(roles, str) else roles
    if role not in allowed_roles:
        raise AuthError(403, "role does not permit this operation")
    cases = None if scope is None else frozenset(json.loads(scope))
    if case_id is not None and cases is not None and case_id not in cases:
        raise AuthError(404, "case not found")
    return Principal(org, subject, role, cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="cmd", required=True)
    init = cmds.add_parser("init-org")
    init.add_argument("org")
    init.add_argument("--opening", type=int, default=100000)
    provision = cmds.add_parser("issue")
    provision.add_argument("org")
    provision.add_argument("role", choices=ROLES)
    provision.add_argument("--identity", help="Individual identifier within the organization and role")
    provision.add_argument("--ttl", type=int, default=3600)
    provision.add_argument("--case", dest="cases", action="append")
    invalidate = cmds.add_parser("revoke")
    invalidate.add_argument("token_id")
    args = parser.parse_args()
    if args.cmd == "init-org":
        from .engine import Engine
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", args.org):
            parser.error("invalid organization")
        for path in (ledger_path(), signing_key_path()):
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        Engine(ledger_path(), signing_key_path()).init_org(args.org, args.opening)
    elif args.cmd == "issue":
        token_id, token = issue(auth_path(), args.org, args.role, args.ttl, args.cases, identity=args.identity)
        print(f"credential_id={token_id}", file=sys.stderr)
        print(token)
    elif not revoke(auth_path(), args.token_id):
        parser.exit(1, "unknown credential id\n")


if __name__ == "__main__":
    main()
