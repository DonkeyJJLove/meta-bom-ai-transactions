"""Opt-in quarantine of a named writer at the local ledger boundary."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid


# The most recent immutable transition is the policy state. There is no separate
# mutable status cache for the administrator and the resource to disagree about.
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS tx_writer_events (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL UNIQUE,
        org TEXT NOT NULL REFERENCES tx_orgs(org), subject TEXT NOT NULL,
        action TEXT NOT NULL CHECK(action IN ('ENABLE','QUARANTINE','RELEASE')),
        actor TEXT NOT NULL, os_principal TEXT, reason TEXT NOT NULL,
        trigger_case_id TEXT REFERENCES tx_cases(id), trigger_fields TEXT NOT NULL,
        previous_event_id TEXT REFERENCES tx_writer_events(event_id), at_ns INTEGER NOT NULL
    )""",
    """CREATE INDEX IF NOT EXISTS tx_writer_events_latest ON tx_writer_events(org,subject,seq DESC)""",
    """CREATE TRIGGER IF NOT EXISTS tx_writer_events_no_update BEFORE UPDATE ON tx_writer_events
       BEGIN SELECT RAISE(ABORT,'immutable writer policy event'); END""",
    """CREATE TRIGGER IF NOT EXISTS tx_writer_events_no_delete BEFORE DELETE ON tx_writer_events
       BEGIN SELECT RAISE(ABORT,'immutable writer policy event'); END""",
    """CREATE TRIGGER IF NOT EXISTS tx_writer_quarantine BEFORE INSERT ON transactions
       WHEN EXISTS (
           SELECT 1 FROM tx_cases AS c
           WHERE c.id=json_extract(NEW.payload,'$.op') AND
             (SELECT e.action FROM tx_writer_events AS e WHERE e.org=c.org AND e.subject=c.writer
              ORDER BY e.seq DESC LIMIT 1)='QUARANTINE'
       ) BEGIN SELECT RAISE(ABORT,'writer_quarantined'); END""",
)
STATE = {"ENABLE":"ARMED", "QUARANTINE":"QUARANTINED", "RELEASE":"ARMED"}


def install(db):
    """Add the policy schema within the caller's initialization transaction."""
    for statement in SCHEMA:
        db.execute(statement)


def named_writer(org, subject):
    return (isinstance(org,str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,47}",org)
            and isinstance(subject,str)
            and re.fullmatch(re.escape(org + ".writer:") + r"[a-zA-Z0-9_-]{1,64}",subject))


def _state(row):
    value = dict(row)
    value["state"] = STATE[value["action"]]
    value["trigger_fields"] = json.loads(value["trigger_fields"])
    return value


def status(db, org, subject):
    row = db.execute("SELECT * FROM tx_writer_events WHERE org=? AND subject=? ORDER BY seq DESC LIMIT 1",
                     (org, subject)).fetchone()
    if row is None:
        return {"org":org,"subject":subject,"state":"UNMANAGED","event_id":None}
    return _state(row)


def _append(db, previous, action, actor, reason, *, case_id=None, fields=(), os_principal=None):
    event_id = uuid.uuid4().hex
    columns = (event_id, previous["org"], previous["subject"], action, actor, os_principal,
               reason, case_id, json.dumps(sorted(set(fields))), previous["event_id"], time.time_ns())
    row = db.execute("""INSERT INTO tx_writer_events
        (event_id,org,subject,action,actor,os_principal,reason,trigger_case_id,trigger_fields,previous_event_id,at_ns)
        VALUES(?,?,?,?,?,?,?,?,?,?,?) RETURNING *""", columns).fetchone()
    return _state(row)


def quarantine(db, prior, case_id, fields):
    if prior["state"] != "ARMED" or not fields:
        raise ValueError("quarantine requires an armed policy and semantic divergence")
    return _append(db, prior, "QUARANTINE", prior["subject"], "semantic_mismatch",
                   case_id=case_id, fields=fields)


def decision_evidence(event, current_case):
    # Only the initiating case may receive its raw ID and its historical fields.
    data = {"state":event["state"],"event_id":event["event_id"]}
    if event["trigger_case_id"] == current_case:
        data["trigger_case_id"] = current_case
        data["trigger_fields"] = event["trigger_fields"]
    return data


def _operator_text(value, limit):
    return isinstance(value,str) and 0 < len(value.strip()) <= limit and value.isprintable()


def manage(path, command, org, subject, *, operator=None, reason=None, event_id=None):
    if not named_writer(org, subject):
        raise ValueError("a named writer in the specified organization is required")
    writing = command in ("enable","release")
    if not writing and command not in ("status","history"):
        raise ValueError("unsupported operator action")
    if writing and (not _operator_text(operator,96) or not _operator_text(reason,240)):
        raise ValueError("operator and reason are required")
    if command == "release" and (not isinstance(event_id,str) or not re.fullmatch(r"[0-9a-f]{32}",event_id)):
        raise ValueError("release requires the event ID of the quarantine under review")
    uri = Path(path).resolve().as_uri() + ("?mode=rw" if writing else "?mode=ro")
    with closing(sqlite3.connect(uri,uri=True,timeout=15)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if writing else "BEGIN")
        if not db.execute("SELECT 1 FROM tx_orgs WHERE org=?", (org,)).fetchone():
            raise ValueError("organization not present in this ledger")
        if writing:
            install(db)
        if command == "history":
            rows=db.execute("SELECT * FROM tx_writer_events WHERE org=? AND subject=? ORDER BY seq",(org,subject))
            return {"org":org,"subject":subject,"events":[_state(r) for r in rows]}
        current = status(db,org,subject)
        if not writing:
            return current
        if command == "enable":
            # Re-enabling must never silently remove an active quarantine.
            if current["state"] != "UNMANAGED":
                return current
        else:
            if current.get("action") == "RELEASE" and current["previous_event_id"] == event_id:
                return current
            if current["state"] != "QUARANTINED" or current["event_id"] != event_id:
                raise ValueError("quarantine changed or the specified event is not active")
        os_actor = str(os.getuid()) if hasattr(os,"getuid") else None
        return _append(db,current,command.upper(),operator.strip(),reason.strip(),os_principal=os_actor)


def main():
    from .auth import ledger_path
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("enable","release","status","history"):
        action = sub.add_parser(command)
        action.add_argument("org")
        action.add_argument("subject",help="Exact principal, e.g. red.writer:lab")
        if command in ("enable","release"):
            action.add_argument("--operator",required=True)
            action.add_argument("--reason",required=True)
        if command == "release":
            action.add_argument("--event-id",required=True,help="Quarantine event ID displayed by status")
    args = vars(parser.parse_args())
    try:
        result = manage(ledger_path(), **args)
    except (ValueError,sqlite3.Error) as exc:
        parser.exit(1, f"Operator command failed: {exc}\n")
    print(json.dumps(result,ensure_ascii=True,sort_keys=True))


if __name__ == "__main__":
    main()
