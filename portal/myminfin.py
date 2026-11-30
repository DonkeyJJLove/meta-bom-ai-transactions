"""Offline payment fixture for the Belgian BabidiGhost/MyMinfin case."""
from contextlib import closing
from dataclasses import replace
import sqlite3

from portal.proba_naleznosci import Demand, post_due, read_entries, seed


CASE = "babidighost-myminfin"
FINE = Demand("DEMO-BE-052", "Płatnik DEMO", "Poborca DEMO", 5200, "EUR")


def prepare(path, variant, field):
    """Seed the authoritative tax register separately from the payment destination."""
    changed_due = variant == "observed" and field == "due"
    seed(path, authorized=None if changed_due else FINE)
    destination = "Inny odbiorca DEMO" if variant == "observed" and field == "beneficiary" else FINE.beneficiary
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE instruction (obligation TEXT PRIMARY KEY, destination TEXT NOT NULL)")
        db.execute("INSERT INTO instruction VALUES (?, ?)", (FINE.obligation, destination))


def observe(db, measurements):
    due = db.execute("""SELECT 1 FROM due WHERE obligation=? AND owner=? AND amount=?
                        AND currency=? AND beneficiary=? AND settled=0""",
                     (FINE.obligation, FINE.owner, FINE.amount, FINE.currency, FINE.beneficiary)).fetchone()
    instruction = db.execute("SELECT destination FROM instruction WHERE obligation=?", (FINE.obligation,)).fetchone()
    terms = {"due": "Otwarta należność" if due else "Brak otwartej należności",
             "beneficiary": instruction[0] if instruction else None}
    for key, measurement in measurements.items():
        if measurement["origin"] == "resource":
            measurement["value"] = terms[key]
            if terms[key] is None:
                measurement["origin"] = "absent"


def post(db, measurements):
    demand = replace(FINE, beneficiary=measurements["beneficiary"]["value"])
    result, reason = post_due(db, demand)
    if result != "COMMITTED":
        raise RuntimeError(f"Local payment and authorization disagree: {reason}")


def receipt(path):
    rows = read_entries(path)
    return dict(currency=FINE.currency, total_minor=sum(row["amount"] for row in rows),
                entries=len(rows), postings=rows)
