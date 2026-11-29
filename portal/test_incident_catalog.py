"""Consistency tests for the curated incident catalog and its source-linked hypotheses."""
from datetime import date
import hashlib
import json
from pathlib import Path
import unittest
from urllib.parse import urlsplit


ROOT = Path(__file__).parent
GRAPH_FIELDS = ("signal", "meaning", "effect", "control", "witness", "limit")


def catalog_files():
    base = json.loads((ROOT / "static" / "incydenty.json").read_bytes())
    overlay = json.loads((ROOT / "static" / "incydenty-obserwacje.json").read_bytes())
    observed = {row["id"]: row for row in base}
    observed.update({row["id"]: row for row in overlay["records"]})
    for excluded in overlay["excluded"]:
        observed.pop(excluded)
    return base, overlay, observed


class IncidentCatalogTests(unittest.TestCase):
    def test_archives_remain_reproducible(self):
        for path, expected in (
            ("static/incydenty.json", "5ad405d3745e8241dcbb50097891a8f95d60ed5cf651f21f116b576dd43362d1"),
            ("walidacja-incydenty/raporty-katalog-v2.zip", "8c1f7cfe44c8de7ff980e890ee76d03a87ba76195422ed49a746d92f8fd01d03"),
        ):
            with self.subTest(path=path):
                self.assertEqual(hashlib.sha256((ROOT / path).read_bytes()).hexdigest(), expected)

    def test_observed_graphs_and_sources(self):
        base, overlay, observed = catalog_files()
        self.assertEqual(overlay["version"], 1)
        archive_ids = {row["id"] for row in base}
        added = [row["id"] for row in overlay["records"]]
        excluded = overlay["excluded"]
        self.assertEqual(len(added), len(set(added)))
        self.assertEqual(len(excluded), len(set(excluded)))
        self.assertTrue(set(excluded) <= archive_ids)
        self.assertTrue(set(observed) - archive_ids, "Missing new sourced cases")
        self.assertEqual(set(overlay["graphs"]), set(observed))
        for case_id, row in observed.items():
            with self.subTest(case=case_id):
                url = urlsplit(row["url"])
                self.assertEqual(url.scheme, "https")
                self.assertTrue(url.hostname)
                published = row["date"]
                # Some sources identify a publication month with no documented day.
                day = published + "-01" if len(published) == 7 else published
                self.assertEqual(date.fromisoformat(day).isoformat(), day)
                for key in ("source", "summary", "occurred", "title"):
                    self.assertTrue(row[key].strip(), key)
                for key in GRAPH_FIELDS:
                    self.assertTrue(overlay["graphs"][case_id][key].strip(), key)

    def test_hypotheses_are_grounded_and_separate(self):
        _, overlay, observed = catalog_files()
        hypotheses = overlay["hypotheses"]
        identifiers = {h["id"] for h in hypotheses}
        self.assertTrue(hypotheses)
        self.assertEqual(len(identifiers), len(hypotheses))
        self.assertFalse(identifiers.intersection(observed))
        for h in hypotheses:
            with self.subTest(hypothesis=h["id"]):
                self.assertIn(h["case_id"], observed)
                for key in ("title", "observation", "hypothesis", "control", "evidence"):
                    self.assertTrue(h[key].strip(), key)
                self.assertNotEqual(h["hypothesis"], h["observation"])


if __name__ == "__main__":
    unittest.main()
