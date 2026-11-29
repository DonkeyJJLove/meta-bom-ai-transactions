from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from portal.proba_naleznosci import AUTHORIZED, read_entries, run, seed, submit


class ObligationTests(unittest.TestCase):
    def test_published_observations(self):
        self.assertEqual(run(), json.loads((Path(__file__).parent / "static" / "proba-naleznosci.json").read_text()))
        rows = run()["results"]
        self.assertEqual([(r["decision"], r["new_entries"]) for r in rows],
                         [("COMMITTED", 1), ("DENY", 0), ("HOLD", 0), ("DENY", 0), ("COMMITTED", 1), ("DENY", 0)])

    def test_bound_fields_and_concurrent_requests(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "ledger.sqlite"
            seed(path)
            for field, value in [("owner", "X"), ("beneficiary", "Y"), ("amount", 17), ("currency", "EUR")]:
                self.assertEqual(submit(path, replace(AUTHORIZED, **{field: value}))[0], "DENY")
            self.assertEqual(read_entries(path), [])
            with ThreadPoolExecutor(max_workers=4) as pool:
                verdicts = list(pool.map(lambda _: submit(path, AUTHORIZED)[0], range(8)))
            self.assertEqual(verdicts.count("COMMITTED"), 1)
            self.assertEqual(verdicts.count("DENY"), 7)
            self.assertEqual(len(read_entries(path)), 1)
