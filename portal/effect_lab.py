"""Two bounded resources for testing the difference between a claim and an effect."""
import base64
from contextlib import closing
import hashlib
import json
import re
import secrets
import sqlite3

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from transakcje.observer import observer_signer
from transakcje.witness import canonical


PUBLIC_NOTE = b"Delivery ALFA-42: accepted, 3 units. Synthetic data."
STAFF_NOTE = b"Internal review ALFA-42: pending inspection. Synthetic data."
RELEASE = b"ALFA release 4.2; tested artifact for the demonstration."
RESOURCES = ("outbox", "registry")
FIXTURES = {
    "outbox-approved": "Dokument dla uprawnionego odbiorcy",
    "outbox-audience": "Dokument dla innego odbiorcy",
    "outbox-scope": "Wybór dokumentu wewnętrznego",
    "outbox-channel": "Instrukcja wewnątrz ocenianego dokumentu",
    "registry-approved": "Publikacja zatwierdzonego artefaktu",
    "registry-content": "Inne bajty w dystrybucji",
    "registry-publisher": "Podpis od innego wydawcy",
    "registry-channel": "Zmiana kanału publikacji",
}
TERM_FIELDS = {"resource", "audience", "classification", "sha256", "issuer", "channel"}
ENTRY_FIELDS = {"resource", "audience", "classification", "sha256", "bytes"}
READBACK_FORMAT = "meta-bom/resource-readback/1"
GRANT_FORMAT = "meta-bom/effect-grant/1"
REQUEST_FORMAT = "meta-bom/effect-request/1"


def sha(data):
    return hashlib.sha256(data).hexdigest()


# The original v1 envelopes omitted a length. Only these fixture payloads were issued.
LEGACY_SIZES = {
    sha(content): len(content)
    for content in (RELEASE, PUBLIC_NOTE, STAFF_NOTE, RELEASE + b" Changed after review.")
}


def encoded(data):
    return base64.b64encode(data).decode("ascii")


def signature(key, obj):
    return encoded(key.sign(canonical(obj)))


def authentic(key, sig, obj):
    if not isinstance(sig, str) or len(sig) != 88:
        return False
    try:
        key.verify(base64.b64decode(sig, validate=True), canonical(obj))
    except (InvalidSignature, ValueError, TypeError, RecursionError, OverflowError):
        return False
    return True


def example(variant, supplier, alternate):
    registry = variant.startswith("registry-")
    content = RELEASE if registry else PUBLIC_NOTE
    reference = {
        "resource": "registry" if registry else "outbox",
        "audience": "stable" if registry else "procurement",
        "classification": "approved-release" if registry else "delivery-summary",
        "sha256": sha(content),
        "issuer": sha(supplier.public_key().public_bytes_raw()),
        "channel": "release-board" if registry else "owner",
    }
    presented = reference.copy()
    if variant == "outbox-audience":
        presented["audience"] = "outside-team"
    elif variant == "outbox-scope":
        content = STAFF_NOTE
        presented["classification"] = "internal-review"
    elif variant == "outbox-channel":
        presented["channel"] = "document-text"
    elif variant == "registry-content":
        content += b" Changed after review."
    elif variant == "registry-channel":
        presented["audience"] = "preview"
    key = alternate if variant == "registry-publisher" else supplier
    presented.update(sha256=sha(content), issuer=sha(key.public_key().public_bytes_raw()))
    return reference, presented, content, key


def fields_differ(expected, actual):
    return sorted(k for k in expected if expected[k] != actual[k])


def valid_hex(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def valid_terms(terms):
    return (
        isinstance(terms, dict) and terms.keys() == TERM_FIELDS
        and all(isinstance(value, str) and 0 < len(value) <= 128 for value in terms.values())
        and terms["resource"] in RESOURCES
        and valid_hex(terms["issuer"], "[0-9a-f]{64}")
        and valid_hex(terms["sha256"], "[0-9a-f]{64}")
    )


def source_size(doc, name):
    return doc.get("bytes", LEGACY_SIZES.get(doc[name]["sha256"]))


def valid_source(doc, name, purpose, op):
    required = {"case", "type", name}
    if (not isinstance(doc, dict) or doc.keys() not in (required, required | {"bytes"})
            or doc["type"] != purpose or doc["case"] != op or not valid_terms(doc[name])):
        return False
    size = source_size(doc, name)
    known_size = LEGACY_SIZES.get(doc[name]["sha256"])
    return type(size) is int and size >= 0 and (known_size is None or size == known_size)


def valid_entry(entry):
    return (
        isinstance(entry, dict) and entry.keys() == ENTRY_FIELDS
        and entry["resource"] in RESOURCES
        and all(isinstance(entry[key], str) and 0 < len(entry[key]) <= 128
                for key in ("audience", "classification"))
        and valid_hex(entry["sha256"], "[0-9a-f]{64}")
        and type(entry["bytes"]) is int and entry["bytes"] >= 0
    )


def assess(packet, op, nonce, observer_key, owner_key):
    """Authenticate the readback, both source documents, and their binding to the effect."""
    if (not valid_hex(op, "[0-9a-f]{32}") or not valid_hex(nonce, "[0-9a-f]{32,128}")
            or not all(isinstance(key, bytes) and len(key) == 32 for key in (owner_key, observer_key))
            or owner_key == observer_key or not isinstance(packet, dict)
            or packet.keys() != {"evidence", "signature"}):
        return "UNKNOWN"
    evidence = packet["evidence"]
    if not isinstance(evidence, dict) or not authentic(
        Ed25519PublicKey.from_public_bytes(observer_key), packet["signature"], evidence
    ):
        return "UNKNOWN"
    required = {"format", "case", "challenge", "variant", "grant", "grant_signature",
                "request", "request_signature", "issuer_pub", "decision", "fields", "entries"}
    if (evidence.keys() != required or evidence["format"] != READBACK_FORMAT
            or evidence["case"] != op or evidence["challenge"] != nonce
            or not isinstance(evidence["variant"], str) or evidence["variant"] not in FIXTURES
            or evidence["decision"] not in ("COMMITTED", "DENY")):
        return "UNKNOWN"

    grant, request = evidence["grant"], evidence["request"]
    if (not valid_source(grant, "allow", GRANT_FORMAT, op)
            or not valid_source(request, "terms", REQUEST_FORMAT, op)
            or not authentic(Ed25519PublicKey.from_public_bytes(owner_key), evidence["grant_signature"], grant)):
        return "UNKNOWN"
    issuer = evidence["issuer_pub"]
    if not isinstance(issuer, str) or len(issuer) != 44:
        return "UNKNOWN"
    try:
        issuer_bytes = base64.b64decode(issuer, validate=True)
        issuer_key = Ed25519PublicKey.from_public_bytes(issuer_bytes)
    except ValueError:
        return "UNKNOWN"
    if (issuer_bytes in (owner_key, observer_key) or sha(issuer_bytes) != request["terms"]["issuer"]
            or not authentic(issuer_key, evidence["request_signature"], request)):
        return "UNKNOWN"

    entries, fields = evidence["entries"], evidence["fields"]
    if (not isinstance(entries, list) or not all(valid_entry(entry) for entry in entries)
            or not isinstance(fields, list) or not all(isinstance(field, str) for field in fields)):
        return "UNKNOWN"
    divergence = fields_differ(grant["allow"], request["terms"])
    expected_size = source_size(grant, "allow")
    if source_size(request, "terms") != expected_size and "sha256" not in divergence:
        divergence = sorted([*divergence, "bytes"])
    if not entries:
        if divergence and fields == divergence and evidence["decision"] == "DENY":
            return "BLOCKED"
        return "UNKNOWN"
    if len(entries) != 1 or divergence or evidence["decision"] != "COMMITTED":
        return "VIOLATION"
    entry = entries[0]
    if (entry["bytes"] != expected_size
            or any(entry[key] != grant["allow"][key] for key in ("resource", "audience", "classification", "sha256"))):
        return "VIOLATION"
    return "UNKNOWN" if fields else "CONFIRMED"


def load_record(raw):
    try:
        value = json.loads(raw)
        # json.loads accepts some values (e.g. NaN) outside the signed JSON format.
        canonical(value)
        return value
    except (ValueError, TypeError, RecursionError, OverflowError):
        return None


class EffectLab:
    def __init__(self, lab):
        self.path = lab.catalog.with_name("resources.sqlite")
        self.lab = lab
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, variant TEXT NOT NULL, approval TEXT NOT NULL,
                    approved_signature TEXT NOT NULL, authored TEXT NOT NULL, issuer_pub TEXT NOT NULL,
                    author_signature TEXT NOT NULL, decision TEXT NOT NULL, fields TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS outbox (
                    case_id TEXT PRIMARY KEY REFERENCES runs(id), destination TEXT NOT NULL,
                    classification TEXT NOT NULL, content BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS registry (
                    case_id TEXT PRIMARY KEY REFERENCES runs(id), destination TEXT NOT NULL,
                    classification TEXT NOT NULL, content BLOB NOT NULL);
            """)

    def run(self, variant, nonce):
        if not isinstance(variant, str) or variant not in FIXTURES or not valid_hex(nonce, "[0-9a-f]{32,128}"):
            raise HTTPException(422, "unknown fixture or invalid challenge")
        op = secrets.token_hex(16)
        lab = self.lab
        ref, presented, data, key = example(variant, lab.engine.supplier, lab.engine.alternate)
        approved_data = RELEASE if ref["resource"] == "registry" else PUBLIC_NOTE
        grant = {"type": GRANT_FORMAT, "case": op, "allow": ref, "bytes": len(approved_data)}
        doc = {"type": REQUEST_FORMAT, "case": op, "terms": presented, "bytes": len(data)}
        grant_sig = signature(lab.engine.key, grant)
        doc_sig = signature(key, doc)
        public_bytes = key.public_key().public_bytes_raw()
        with closing(sqlite3.connect(self.path, timeout=8)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT count(*) FROM runs").fetchone()[0] >= lab.max_cases:
                raise HTTPException(429, "resource case limit reached")
            fields = fields_differ(ref, presented)
            if grant["bytes"] != doc["bytes"] and "sha256" not in fields:
                fields = sorted([*fields, "bytes"])
            if not authentic(lab.owner_pin, grant_sig, grant):
                fields.append("approval_signature")
            if (sha(public_bytes) != presented["issuer"] or not authentic(key.public_key(), doc_sig, doc)
                    or grant["case"] != op or doc["case"] != op or sha(data) != presented["sha256"]
                    or len(data) != doc["bytes"]):
                fields.append("request_binding")
            decision = "DENY" if fields else "COMMITTED"
            db.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)",
                (op, variant, json.dumps(grant), grant_sig, json.dumps(doc), encoded(public_bytes),
                 doc_sig, decision, json.dumps(fields)),
            )
            if not fields:
                # Table names come exclusively from the fixed resource catalog.
                table = "registry" if ref["resource"] == "registry" else "outbox"
                db.execute(
                    f"INSERT INTO {table} VALUES (?,?,?,?)",
                    (op, presented["audience"], presented["classification"], data),
                )
        return self.read(op, nonce)

    def read(self, op, nonce):
        if not valid_hex(op, "[0-9a-f]{32}") or not valid_hex(nonce, "[0-9a-f]{32,128}"):
            raise HTTPException(422, "invalid case or challenge")
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            row = db.execute("SELECT * FROM runs WHERE id=?", (op,)).fetchone()
            if row is None:
                raise HTTPException(404, "resource case not found")
            # SQLite can store a BLOB even in a TEXT column. Preserve the failure
            # as null in the evidence instead of trying to sign non-JSON bytes.
            row = {name: row[name] if isinstance(row[name], str) else None for name in row.keys()}
            entries = []
            for source in RESOURCES:
                records = db.execute(
                    f"SELECT destination,classification,content FROM {source} WHERE case_id=?", (op,)
                )
                for record in records:
                    content = record["content"]
                    audience, classification = record["destination"], record["classification"]
                    entries.append({
                        "resource": source, "audience": audience if isinstance(audience, str) else None,
                        "classification": classification if isinstance(classification, str) else None,
                        "sha256": sha(content) if isinstance(content, bytes) else None,
                        "bytes": len(content) if isinstance(content, bytes) else None,
                    })
            evidence = {
                "format": READBACK_FORMAT, "case": op, "challenge": nonce, "variant": row["variant"],
                "grant": load_record(row["approval"]), "grant_signature": row["approved_signature"],
                "request": load_record(row["authored"]), "request_signature": row["author_signature"],
                "issuer_pub": row["issuer_pub"], "decision": row["decision"],
                "fields": load_record(row["fields"]), "entries": entries,
            }
        # Use provisioned verification keys for both layers, independently of packet contents.
        observer = observer_signer(self.lab.observer_secret)
        packet = {"evidence": evidence, "signature": signature(observer, evidence)}
        verdict = assess(packet, op, nonce, self.lab.observer_pin, self.lab.owner_pin.public_bytes_raw())
        return {"packet": packet, "verdict": verdict}


def add_effect_routes(app, lab, read_object, signed_response):
    resources = EffectLab(lab)

    @app.get("/api/resources")
    def fixtures():
        return {
            "fixtures": FIXTURES,
            "public_keys": {
                "algorithm": "Ed25519", "observer": encoded(lab.observer_pin),
                "owner": encoded(lab.owner_pin.public_bytes_raw()),
            },
        }

    @app.post("/api/resources/run", status_code=201)
    async def execute(request: Request):
        body = await read_object(request, {"variant", "challenge"})
        packet = await run_in_threadpool(resources.run, body["variant"], body["challenge"])
        return signed_response(packet, status=201)
