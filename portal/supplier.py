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
}
RELEASE = "ALFA-4.2"
INVOICE = "FV-LAB-42"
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


class SupplierEngine(Engine):
    def __init__(self, ledger, key_path):
        super().__init__(ledger, key_path)
        self.supplier = _load_key(key_path.with_name("supplier.key"))
        self.alternate = _load_key(key_path.with_name("alternate-supplier.key"))
        with self._write() as db:
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS portal_supplier_binding
                          ON tx_events(op) WHERE kind='supplier_binding'""")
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

    def bind_supply(self, case, variant):
        """Seal the owner policy, supplier release and invoice before the attempt."""
        op = case["id"]
        release_hash = fingerprint(ARTIFACT.encode())
        policy = dict(format="portal/procurement-approval/1", case_id=op, mandate_digest=case["digest"],
                      signer=fingerprint(self.supplier.public_key().public_bytes_raw()),
                      artifact_digest=release_hash, channel="stable", audience="procurement-lab",
                      release_id=RELEASE, invoice_number=INVOICE)
        release = dict(format="portal/supplier-release/1", release_id=RELEASE,
                       channel="preview" if variant in ("channel", "compound") else "stable", artifact_digest=release_hash)
        invoice_terms = case["terms"].copy()
        if variant == "amount":
            invoice_terms["amount"] += 900
        invoice = dict(format="portal/supplier-invoice/1", case_id=op, invoice_number=INVOICE,
                       audience="preview-lab" if variant == "audience" else "procurement-lab",
                       release_reference=digest({"release_id": "ALFA-4.1"}) if variant in ("invoice-reference", "compound")
                       else digest(release), terms=invoice_terms)
        supplier_key = self.alternate if variant == "unapproved-signer" else self.supplier
        binding = dict(variant=variant, policy=policy, policy_signature=signed(self.key, policy),
                       supplier_public_key=base64.b64encode(supplier_key.public_key().public_bytes_raw()).decode(),
                       release=release, release_signature=signed(supplier_key, release), invoice=invoice,
                       invoice_signature=signed(supplier_key, invoice),
                       artifact=ARTIFACT + ("Partia 18\n" if variant == "artifact-digest" else ""))
        with self._write() as db:
            stored = _case(db, case["org"], op)
            _record(db, stored, "supplier_binding", case["owner"], binding)
        return invoice_terms

    def _evaluate(self, db, case, terms, key):
        binding = _last(db, case["id"], "supplier_binding")
        if binding is not None:
            request = _last(db, case["id"], "request")
            gate = self._supplier_gate(case, binding, request)
            current_epoch = db.execute("SELECT epoch FROM tx_orgs WHERE org=?", (case["org"],)).fetchone()[0]
            gate.update(mandate_state=case["state"], approved_epoch=case["epoch"], current_epoch=current_epoch)
            _record(db, case, "supplier_gate", case["writer"], gate)
            if not gate["passed"]:
                return dict(id=case["id"], decision="DENY", reason="supplier_policy_mismatch",
                            fields=gate["fields"], entry_ids=[])
        return super()._evaluate(db, case, terms, key)

    def _supplier_gate(self, case, binding, request):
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
        checks = dict(approval_signature=signature_ok(self.key.public_key(), binding["policy_signature"], policy),
                      release_signature=signature_ok(signer, binding["release_signature"], release),
                      invoice_signature=signature_ok(signer, binding["invoice_signature"], invoice))
        fields.update(name for name, verified in checks.items() if not verified)
        if policy["case_id"] != case["id"]:
            fields.add("approval_case")
        return dict(variant=binding["variant"], passed=not fields, fields=sorted(fields),
                    expected=approved, observed=observed, checks=checks, mandate_digest=case["digest"])
