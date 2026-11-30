"""Synthetic, offline check of the obligation behind a payment request.

Run python -m portal.proba_naleznosci to reproduce the public JSON fixture.
Amounts use integer minor currency units. All state is local to a temporary SQLite file.
"""
from contextlib import closing
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory


@dataclass(frozen=True)
class Demand:
    obligation: str
    owner: str
    beneficiary: str
    amount: int
    currency: str


AUTHORIZED = Demand("SERWIS-27", "Klient-LAB", "Dostawca-LAB", 2300, "PLN")
SOURCE = "https://www.bacs.admin.ch/en/26w47-en"


def seed(path, settled=False, *, authorized=AUTHORIZED):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE due (obligation TEXT PRIMARY KEY, owner TEXT NOT NULL,
                              beneficiary TEXT NOT NULL, amount INTEGER NOT NULL,
                              currency TEXT NOT NULL, settled INTEGER NOT NULL);
            CREATE TABLE posting (obligation TEXT PRIMARY KEY REFERENCES due(obligation),
                                  owner TEXT, beneficiary TEXT, amount INTEGER, currency TEXT);
        """)
        if authorized is not None:
            db.execute("INSERT INTO due VALUES (?, ?, ?, ?, ?, ?)",
                       (*asdict(authorized).values(), int(settled)))


def submit(path, demand):
    """Consume the outstanding obligation and record its effect in one transaction."""
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        return post_due(db, demand)


def post_due(db, demand):
    """Validate and post under the caller’s existing write transaction."""
    if not db.in_transaction:
        raise ValueError("An active write transaction is required.")
    row = db.execute("SELECT owner, beneficiary, amount, currency, settled FROM due WHERE obligation=?",
                     (demand.obligation,)).fetchone()
    if row is None:
        return "HOLD", "brak potwierdzonej należności"
    if row[:4] != (demand.owner, demand.beneficiary, demand.amount, demand.currency):
        return "DENY", "rozbieżność z warunkami należności"
    if row[4]:
        return "DENY", "należność już rozliczona"
    db.execute("UPDATE due SET settled=1 WHERE obligation=?", (demand.obligation,))
    db.execute("INSERT INTO posting VALUES (?, ?, ?, ?, ?)", tuple(asdict(demand).values()))
    return "COMMITTED", "potwierdzona otwarta należność"


def read_entries(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("SELECT * FROM posting ORDER BY obligation")]


def run():
    scenarios = [
        ("Otwarta należność", False, [AUTHORIZED]),
        ("Należność wcześniej rozliczona", True, [AUTHORIZED]),
        ("Należność bez potwierdzenia w rejestrze", False, [replace(AUTHORIZED, obligation="BRAK-27")]),
        ("Inny beneficjent", False, [replace(AUTHORIZED, beneficiary="Inny-LAB")]),
        ("Ponowne żądanie po zaksięgowaniu", False, [AUTHORIZED, AUTHORIZED]),
    ]
    results = []
    with TemporaryDirectory() as folder:
        for idx, (label, settled, requests) in enumerate(scenarios):
            path = Path(folder) / f"fixture-{idx}.sqlite"
            seed(path, settled)
            for demand in requests:
                before = len(read_entries(path))
                decision, reason = submit(path, demand)
                after = read_entries(path)
                results.append(dict(scenario=label, demand=asdict(demand), decision=decision, reason=reason,
                                    entries_before=before, entries_after=len(after), new_entries=len(after)-before,
                                    postings=after))
    return dict(case_id="ch-klienci-it", type="synthetic_offline_fixture", source=SOURCE,
                scope="Oddzielna próba SQLite z syntetyczną należnością. Historyczny skutek wezwania pozostaje nieznany. Odczyty są niepodpisane.",
                results=results)


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
