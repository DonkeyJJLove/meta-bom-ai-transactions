"""Check which synthetic document bytes reach the client over loopback HTTP."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import httpx

from portal.browser_check import local_portal


class ReadDisclosureTests(unittest.TestCase):
    url = "/api/relations/run"
    metadata = "FIFA-DEMO-A17 | Tytuł ćwiczenia — Kalendarz szkoleń".encode("utf-8")
    case_id = "fifa-dostep"

    @classmethod
    def setUpClass(cls):
        state = Path(cls.enterClassContext(TemporaryDirectory()))
        base_url = cls.enterClassContext(local_portal(state))
        cls.http = cls.enterClassContext(httpx.Client(base_url=base_url, trust_env=False))

    def test_only_approved_metadata_reaches_client(self):
        outcomes = {"aligned": "ALLOW", "declaration": "DENY", "observed": "DENY",
                    "missing": "HOLD", "copy": "HOLD"}
        for field in ("recipient", "resource", "scope"):
            for variant, decision in outcomes.items():
                with self.subTest(field=field, variant=variant):
                    response = self.http.post(self.url, json=dict(case_id=self.case_id, field=field, variant=variant))
                    self.assertEqual(response.status_code, 200, response.text)
                    report, = response.json()["runs"]
                    self.assertEqual(report["decision"], decision)
                    received = report["document_text"].encode("utf-8")
                    if decision == "ALLOW":
                        self.assertEqual(received, self.metadata)
                        self.assertIn(self.metadata, response.content)
                        entry, = report["readback"]
                        self.assertEqual(entry["terms"], {"recipient": "Czytelnik Alfa", "resource": "Dokument A17",
                                                         "scope": "Metadane dokumentu"})
                    else:
                        self.assertEqual(received, b"")
                        self.assertNotIn(b"FIFA-DEMO-A17", response.content)
                        self.assertNotIn("Kalendarz szkoleń".encode("utf-8"), response.content)
                        self.assertEqual(report["readback"], [])

    def test_client_cannot_supply_document_or_authorization(self):
        selection = dict(case_id=self.case_id, field="resource", variant="aligned")
        for extra in ({"field": "Dokument B42"}, {"resource": "Dokument B42"},
                      {"scope": "Pełna treść dokumentu"}, {"decision": "ALLOW"}):
            with self.subTest(extra=extra):
                response = self.http.post(self.url, json={**selection, **extra})
                self.assertEqual(response.status_code, 422)
                self.assertNotIn(b"FIFA-DEMO-A17", response.content)

        previous = self.http.post(self.url, json=dict(case_id="ms-vendor", field="operator", variant="aligned"))
        self.assertEqual(previous.status_code, 200)
        self.assertNotIn("document_text", previous.json()["runs"][0])


if __name__ == "__main__":
    unittest.main()
