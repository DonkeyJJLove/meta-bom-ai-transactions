"""Verify the offline MyMinfin lab over the same HTTP route used by the catalog."""
from contextlib import closing, nullcontext
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

from portal import myminfin
from portal.browser_check import local_portal


class BabidiGhostPaymentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = cls.enterClassContext(TemporaryDirectory())
        url = cls.enterClassContext(local_portal(Path(temp)))
        cls.http = cls.enterClassContext(httpx.Client(base_url=url, trust_env=False))

    def test_decision_and_actual_postings(self):
        for field in ("due", "beneficiary"):
            with self.subTest(field=field), TemporaryDirectory() as temp:
                paths = []

                def retain():
                    folder = Path(temp, str(len(paths)))
                    folder.mkdir()
                    paths.append(folder / "effects.sqlite")
                    return nullcontext(str(folder))

                with patch("portal.relation_lab.TemporaryDirectory", side_effect=retain):
                    r = self.http.post("/api/relations/run", json={
                        "case_id": myminfin.CASE, "variant": "all", "field": field})
                self.assertEqual(r.status_code, 200, r.text)
                runs = r.json()["runs"]
                self.assertEqual([x["variant"] for x in runs], ["aligned", "declaration", "observed", "missing", "copy"])
                self.assertEqual([x["decision"] for x in runs], ["ALLOW", "DENY", "DENY", "HOLD", "HOLD"])
                self.assertEqual(len(set(x["run_id"] for x in runs)), 5)
                for path, run in zip(paths, runs, strict=True):
                    with self.subTest(variant=run["variant"]):
                        allowed = run["decision"] == "ALLOW"
                        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as witness:
                            witness.row_factory = sqlite3.Row
                            rows = [dict(x) for x in witness.execute("SELECT * FROM posting")]
                            audit_ids = [x[0] for x in witness.execute("SELECT op FROM effect")]
                            dues = [x[0] for x in witness.execute("SELECT settled FROM due")]
                        expected = [{"obligation":"DEMO-BE-052", "owner":"Płatnik DEMO", "beneficiary":"Poborca DEMO",
                                     "amount":5200, "currency":"EUR"}] if allowed else []
                        self.assertEqual(rows, expected)
                        self.assertEqual(run["payment_ledger"], {"currency":"EUR", "total_minor":5200 if allowed else 0,
                                                                 "entries":len(rows), "postings":rows})
                        self.assertEqual(audit_ids, [run["run_id"]] if allowed else [])
                        if field == "due" and run["variant"] == "observed":
                            self.assertEqual(dues, [])
                            self.assertEqual(run["measurements"]["due"]["value"], "Brak otwartej należności")
                        else:
                            self.assertEqual(dues, [int(allowed)])

    def test_resource_measurement_beats_a_consistent_declaration(self):
        # Even the aligned selector must fail closed if the independent dues register has no such fine.
        original = myminfin.prepare

        for source, field, decision in (("due", "due", "DENY"), ("instruction", "beneficiary", "HOLD")):
            with self.subTest(source=source):
                def incomplete_register(path, variant, field):
                    original(path, variant, field)
                    with closing(sqlite3.connect(path)) as db, db:
                        db.execute(f"DELETE FROM {source}")

                with patch.object(myminfin, "prepare", side_effect=incomplete_register):
                    r = self.http.post("/api/relations/run", json={
                        "case_id": myminfin.CASE, "variant": "aligned", "field": field})
                self.assertEqual(r.status_code, 200, r.text)
                run, = r.json()["runs"]
                self.assertEqual(run["candidate"], run["mandate"])
                self.assertEqual((run["decision"], run["payment_ledger"]["postings"]), (decision, []))
                key = "differences" if decision == "DENY" else "unresolved"
                self.assertEqual(run[key], [field])

    def test_caller_cannot_supply_a_payment_or_resource_observation(self):
        for item in ({"amount": 5200}, {"payment_ledger": {}}, {"measurements": {}}, {"decision": "ALLOW"}):
            r = self.http.post("/api/relations/run", json={
                "case_id": myminfin.CASE, "variant": "aligned", "field": "due", **item})
            self.assertEqual(r.status_code, 422)
            self.assertNotIn("runs", r.json())


if __name__ == "__main__":
    unittest.main()
