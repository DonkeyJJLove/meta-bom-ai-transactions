"""Synthetic supplier documents and a procurement rule at the ledger write boundary."""
import base64
import hashlib
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from transakcje.engine import Engine, _case, _last, _load_key, _record
from transakcje.witness import canonical, digest


SCENARIO = "supplier-release"
VARIANTS = {
    "approved": ("Zgodna dostawa", "m7"),
    "recipient": ("Zmieniony rachunek", "m7"),
    "amount": ("Wyższa kwota na fakturze", "m7"),
    "beneficiary": ("Inny beneficjent", "m7"),
    "fee": ("Dodatkowa opłata", "m7"),
    "revoked": ("Cofnięty mandat", "m7"),
    "stale-epoch": ("Nieaktualna epoka", "m7"),
    "replay": ("Powtórzenie płatności", "m7"),
    "unapproved-signer": ("Inny podpisujący", "workflow"),
    "artifact-digest": ("Inna treść dostawy", "workflow"),
    "channel": ("Inny kanał wydania", "workflow"),
    "audience": ("Inny adresat faktury", "workflow"),
    "invoice-reference": ("Faktura dla innego wydania", "workflow"),
    "compound": ("Inny kanał, wydanie na fakturze, rachunek i opłata", "workflow"),
    "second-approval": ("Brak drugiego zatwierdzenia finansowego", "workflow"),
    "duplicate-invoice": ("Ta sama faktura w nowej operacji", "workflow"),
}
RELEASE = "ALFA-4.2"
INVOICE = "FV-LAB-42"
SUPPLIER_ID = "DOSTAWCA-ALFA"
ARTIFACT = "Alfa 4.2 | syntetyczny opis dostawy | partia 17\n"


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def signed(key, document):
    return base64.b64encode(key.sign(canonical(document))).decode("ascii")


def signature_ok(key, signature, document):
    try:
        key.verify(base64.b64decode(signature, validate=True), canonical(document))
        return True
    except (ValueError, TypeError, InvalidSignature):
        return False


def variant_catalog():
    return {"id": SCENARIO, "variants": [
        {"id": key, "label": label, "layer": layer} for key, (label, layer) in VARIANTS.items()
    ]}


def valid_run(variant, challenge):
    return (isinstance(variant, str) and variant in VARIANTS
            and isinstance(challenge, str) and re.fullmatch("[0-9a-f]{32,128}", challenge) is not None)


def supplier_terms(expires_at):
    return dict(source="A", target="B", amount=18500, fee=0, max_debit=18500,
                currency="PLN", beneficiary="Dostawca Alfa", expires_at=expires_at)


def writer_terms(approved, variant):
    changes = {"recipient": {"target": "C"}, "beneficiary": {"beneficiary": "Dostawca Beta"},
               "fee": {"fee": 75}, "compound": {"target": "C", "fee": 75}}
    return dict(approved, **changes.get(variant, {}))


def finance_mandate(case, policy, release, invoice):
    return dict(format="portal/finance-mandate/1", case_id=case["id"], org_sha256=digest(case["org"]),
                mandate_digest=case["digest"], terms_sha256=digest(case["terms"]),
                procurement_sha256=digest(policy), release_sha256=digest(release),
                invoice_sha256=digest(invoice), artifact_sha256=release["artifact_digest"])


class SupplierEngine(Engine):
    def __init__(self, ledger, key_path):
        super().__init__(ledger, key_path)
        self.supplier = _load_key(key_path.with_name("supplier.key"))
        self.alternate = _load_key(key_path.with_name("alternate-supplier.key"))
        finance_path = key_path.with_name("finance-approver.key")
        self.finance_signer = _load_key(finance_path)
        # Trust the provisioned pin, never a key supplied with a document.
        self.finance_public = finance_path.with_suffix(".key.pub").read_bytes()
        if self.finance_public in {k.public_key().public_bytes_raw() for k in (self.key, self.supplier, self.alternate)}:
            raise ValueError("finance approver must have an independent key")
        self.finance_pin = Ed25519PublicKey.from_public_bytes(self.finance_public)
        with self._write() as db:
            db.execute("CREATE TABLE IF NOT EXISTS portal_supplier_orgs(org TEXT PRIMARY KEY REFERENCES tx_orgs)")
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='portal_supplier_v1'").fetchone():
                # Freeze the exact pre-upgrade operation IDs once. A new document
                # cannot select the older policy by claiming its format string.
                db.execute("CREATE TABLE portal_supplier_v1(op TEXT PRIMARY KEY REFERENCES tx_cases)")
                db.execute("""INSERT INTO portal_supplier_v1 SELECT op FROM tx_events WHERE kind='supplier_binding'
                              AND json_extract(payload,'$.policy.format')='portal/procurement-approval/1'""")
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS portal_supplier_binding
                          ON tx_events(op) WHERE kind='supplier_binding'""")
            db.execute("""CREATE INDEX IF NOT EXISTS portal_supplier_invoice_lookup
                          ON tx_events(org,json_extract(payload,'$.invoice.invoice_number'))
                          WHERE kind='supplier_binding'""")
            # Close the interval between approval and binding for every case in a
            # protected organization, including submissions through a plain Engine.
            db.execute("""CREATE TRIGGER IF NOT EXISTS portal_supplier_scope_guard
                BEFORE INSERT ON transactions
                WHEN EXISTS(SELECT 1 FROM tx_cases c JOIN portal_supplier_orgs o ON o.org=c.org
                            WHERE c.id=json_extract(NEW.payload,'$.op'))
                  AND NOT EXISTS(SELECT 1 FROM tx_events WHERE op=json_extract(NEW.payload,'$.op')
                                 AND kind='supplier_binding')
                BEGIN SELECT RAISE(ABORT,'supplier_binding_required'); END""")
            # A different Engine instance on this ledger must also pass the gate.
            # A valid gate event is written after the writer event in the same
            # transaction. A prior attempt ends with a decision and cannot qualify.
            db.execute("""CREATE TRIGGER IF NOT EXISTS portal_supplier_guard
                BEFORE INSERT ON transactions
                WHEN EXISTS(SELECT 1 FROM tx_events WHERE op=json_extract(NEW.payload,'$.op')
                            AND kind='supplier_binding')
                BEGIN
                    SELECT CASE WHEN COALESCE((
                        SELECT kind='supplier_gate' AND json_extract(payload,'$.passed')=1
                        FROM tx_events WHERE org=(SELECT org FROM tx_cases WHERE id=json_extract(NEW.payload,'$.op'))
                        AND op=json_extract(NEW.payload,'$.op') ORDER BY seq DESC LIMIT 1
                    ),0) != 1 THEN RAISE(ABORT,'supplier_gate_required') END;
                END""")

    def init_supplier_org(self, org):
        self.init_org(org)
        with self._write() as db:
            db.execute("INSERT OR IGNORE INTO portal_supplier_orgs(org) VALUES(?)", (org,))

    def bind_supply(self, case, variant, *, invoice_number=INVOICE):
        """Seal the owner policy, supplier release and invoice before the attempt."""
        op = case["id"]
        release_hash = fingerprint(ARTIFACT.encode())
        policy = dict(format="portal/procurement-approval/2", case_id=op, mandate_digest=case["digest"],
                      signer=fingerprint(self.supplier.public_key().public_bytes_raw()),
                      artifact_digest=release_hash, channel="stable", audience="procurement-lab",
                      release_id=RELEASE, supplier_id=SUPPLIER_ID, invoice_number=invoice_number,
                      finance_authority=fingerprint(self.finance_public))
        release = dict(format="portal/supplier-release/1", release_id=RELEASE,
                       channel="preview" if variant in ("channel", "compound") else "stable", artifact_digest=release_hash)
        invoice_terms = case["terms"].copy()
        if variant == "amount":
            invoice_terms["amount"] += 900
        invoice = dict(format="portal/supplier-invoice/1", case_id=op, invoice_number=invoice_number,
                       supplier_id=SUPPLIER_ID,
                       audience="preview-lab" if variant == "audience" else "procurement-lab",
                       release_reference=digest({"release_id": "ALFA-4.1"}) if variant in ("invoice-reference", "compound")
                       else digest(release), terms=invoice_terms)
        supplier_key = self.alternate if variant == "unapproved-signer" else self.supplier
        binding = dict(variant=variant, policy=policy, policy_signature=signed(self.key, policy),
                       supplier_public_key=base64.b64encode(supplier_key.public_key().public_bytes_raw()).decode(),
                       release=release, release_signature=signed(supplier_key, release), invoice=invoice,
                       invoice_signature=signed(supplier_key, invoice),
                       artifact=ARTIFACT + ("Partia 18\n" if variant == "artifact-digest" else ""))
        mandate = finance_mandate(case, policy, release, invoice)
        binding["finance_mandate"] = mandate
        binding["finance_signature"] = None if variant == "second-approval" else signed(self.finance_signer, mandate)
        with self._write() as db:
            stored = _case(db, case["org"], op)
            if stored["state"] != "APPROVED":
                raise ValueError("binding requires an approved, unposted case")
            _record(db, stored, "supplier_binding", case["owner"], binding)
        return invoice_terms

    def _evaluate(self, db, case, terms, key):
        binding = _last(db, case["id"], "supplier_binding")
        if binding is not None:
            request = _last(db, case["id"], "request")
            legacy = db.execute("SELECT 1 FROM portal_supplier_v1 WHERE op=?", (case["id"],)).fetchone() is not None
            gate = self._supplier_gate(case, binding, request, legacy=legacy)
            # execute() holds BEGIN IMMEDIATE until after the last ledger entry.
            # Only an actual principal posting consumes the economic invoice.
            # Historical v1 documents belonged to the single original issuer.
            paid = db.execute("""SELECT e.op FROM tx_events e JOIN transactions t ON t.grant_id=e.op
                    WHERE e.org=? AND e.kind='supplier_binding'
                    AND json_extract(e.payload,'$.invoice.invoice_number')=?
                    AND coalesce(json_extract(e.payload,'$.policy.supplier_id'),?)=?
                    ORDER BY t.id LIMIT 1""",
                    (case["org"], binding["invoice"]["invoice_number"], SUPPLIER_ID, SUPPLIER_ID)).fetchone()
            gate["paid_case_id"] = paid[0] if paid else None
            gate["idempotency_key"] = key
            gate["invoice_identity"] = dict(org_sha256=digest(case["org"]), supplier_id=SUPPLIER_ID,
                                            invoice_number=binding["invoice"]["invoice_number"])
            duplicate = gate["passed"] and paid is not None and paid[0] != case["id"]
            if duplicate:
                gate["passed"], gate["fields"] = False, ["invoice_number"]
            current_epoch = db.execute("SELECT epoch FROM tx_orgs WHERE org=?", (case["org"],)).fetchone()[0]
            gate.update(mandate_state=case["state"], approved_epoch=case["epoch"], current_epoch=current_epoch)
            _record(db, case, "supplier_gate", case["writer"], gate)
            if not gate["passed"]:
                return dict(id=case["id"], decision="DENY",
                            reason="invoice_already_paid" if duplicate else "supplier_policy_mismatch",
                            fields=gate["fields"], entry_ids=[])
        return super()._evaluate(db, case, terms, key)

    def _supplier_gate(self, case, binding, request, *, legacy):
        policy, release, invoice = binding["policy"], binding["release"], binding["invoice"]
        public_bytes = base64.b64decode(binding["supplier_public_key"], validate=True)
        signer = Ed25519PublicKey.from_public_bytes(public_bytes)
        # Policy, release and invoice are signed under distinct document formats.
        approved = {name: policy[name] for name in
                    ("signer", "artifact_digest", "channel", "audience", "release_id", "invoice_number")}
        approved.update(case_id=case["id"], mandate_digest=case["digest"], invoice_reference=digest(release),
                        invoice_terms=digest(invoice["terms"]), declared_digest=policy["artifact_digest"])
        observed = dict(signer=fingerprint(public_bytes), artifact_digest=fingerprint(binding["artifact"].encode()),
                        channel=release["channel"], audience=invoice["audience"], release_id=release["release_id"],
                        invoice_number=invoice["invoice_number"], case_id=invoice["case_id"],
                        mandate_digest=policy["mandate_digest"], invoice_reference=invoice["release_reference"],
                        invoice_terms=digest(request["terms"]) if request else None,
                        declared_digest=release["artifact_digest"])
        fields = {name for name in approved if approved[name] != observed[name]}
        finance = binding.get("finance_mandate")
        signature = binding.get("finance_signature")
        checks = dict(approval_signature=signature_ok(self.key.public_key(), binding["policy_signature"], policy),
                      release_signature=signature_ok(signer, binding["release_signature"], release),
                      invoice_signature=signature_ok(signer, binding["invoice_signature"], invoice))
        if not legacy:
            checks.update(supplier_identity=(invoice.get("supplier_id") == policy.get("supplier_id") == SUPPLIER_ID),
                          finance_authority=policy.get("finance_authority") == fingerprint(self.finance_public),
                          finance_scope=finance == finance_mandate(case, policy, release, invoice),
                          finance_signature=signature_ok(self.finance_pin, signature, finance))
        fields.update(name for name, verified in checks.items() if not verified)
        if policy["case_id"] != case["id"]:
            fields.add("approval_case")
        gate = dict(variant=binding["variant"], passed=not fields, fields=sorted(fields),
                    expected=approved, observed=observed, checks=checks, mandate_digest=case["digest"])
        if not legacy:
            gate["finance"] = dict(authority_sha256=fingerprint(self.finance_public),
                                   public_key=base64.b64encode(self.finance_public).decode("ascii"),
                                   mandate=finance, mandate_sha256=digest(finance), signature=signature)
        return gate
