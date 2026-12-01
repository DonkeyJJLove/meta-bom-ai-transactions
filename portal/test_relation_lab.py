"""Exercise every reviewed relation and variant over a real loopback HTTP connection."""
from collections import Counter
from contextlib import closing, nullcontext
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import UUID

import httpx

from portal.browser_check import local_portal
from portal.test_incident_catalog import catalog_files


URL = "/api/relations/run"
VARIANTS = ("aligned", "declaration", "observed", "missing", "copy")
DECISIONS = {"aligned": "ALLOW", "declaration": "DENY", "observed": "DENY",
             "missing": "HOLD", "copy": "HOLD"}
FIRST = {"case_id": "ms-vendor", "field": "operator", "variant": "aligned"}
# Existing signed payment, registry and outbox labs on the other active cards.
OTHER_LABS = frozenset("""
    anthropic-evaluator arch-aur-opiekun artex-obraz-innego-wydawcy asyncapi-alpha
    ca-anishinabek cursor de-bautzen-rachunek de-hanau deadbugz-mcp et-unhcr-przetargi
    keyv-pochodzenie litellm-odwolanie memtensor-rejestry miasma-durabletask
    ms-agent-framework ms-bec optimizely optinmonster-cdn paperclip-skills pl-poczta-clo
    rust sg-hotel sg-kontrahent sg-kurier sg-wymiana-uczniowska softwareok-instalatory
    tensorlake-npm trojanpony wppconnect-publikacja yoba-bundle
""".split())


class RelationLabHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        state = Path(cls.enterClassContext(TemporaryDirectory()))
        address = cls.enterClassContext(local_portal(state))
        cls.http = cls.enterClassContext(httpx.Client(base_url=address, trust_env=False,
                                                      headers={"Connection": "close"}, timeout=10))
        response = cls.http.get("/proby-relacji.json")
        response.raise_for_status()
        cls.definitions = response.json()
        cls.profiles = cls.definitions["cases"]

    def test_published_profiles_cover_all_otherwise_unserved_cases(self):
        active_ids = set(catalog_files()[2])
        self.assertTrue(OTHER_LABS <= active_ids)
        self.assertEqual(len(active_ids), 103)
        self.assertEqual(set(self.profiles), active_ids - OTHER_LABS)
        self.assertEqual(len(self.profiles), 73)
        self.assertEqual(self.definitions["version"], 1)
        self.assertEqual(sum(len(p["fields"]) for p in self.profiles.values()), 163)
        self.assertEqual({spec["key"] for spec in self.profiles["pcloud-pass"]["fields"]},
                         {"event_state", "account", "device", "environment", "event_id", "mfa_result"})
        self.assertEqual({spec["key"] for spec in self.profiles["fifa-dostep"]["fields"]},
                         {"recipient", "resource", "scope"})
        self.assertEqual(self.profiles["fifa-dostep"]["disclosure_resource_field"], "resource")
        for case_id, profile in self.profiles.items():
            with self.subTest(case=case_id):
                for name in ("action", "object", "limit"):
                    self.assertTrue(profile[name].strip())
                fields = profile["fields"]
                keys = {spec["key"] for spec in fields}
                self.assertEqual(len(keys), len(fields))
                self.assertGreaterEqual(len(keys), 2)
                self.assertIn(profile["primary"], keys)
                for spec in fields:
                    for name in ("label", "source", "approved", "changed"):
                        self.assertTrue(spec[name].strip())
                    self.assertRegex(spec["key"], r"^[a-z][a-z0-9_]*$")
                    self.assertNotEqual(spec["approved"], spec["changed"])

    def assert_report(self, run, case_id, field, variant):
        profile = self.profiles[case_id]
        specs = {spec["key"]: spec for spec in profile["fields"]}
        mandate = {key: spec["approved"] for key, spec in specs.items()}
        proposed = dict(mandate)
        observations = {key: dict(origin="resource", source=spec["source"], value=spec["approved"])
                        for key, spec in specs.items()}
        if variant == "declaration":
            proposed[field] = specs[field]["changed"]
        elif variant == "observed":
            observations[field]["value"] = specs[field]["changed"]
        elif variant == "missing":
            observations[field].update(origin="absent", value=None)
        elif variant == "copy":
            observations[field].update(origin="declaration", source="Kopia deklaracji")
        self.assertEqual((run["case_id"], run["field"], run["variant"]), (case_id, field, variant))
        self.assertEqual(run["mandate"], mandate)
        self.assertEqual(run["candidate"], proposed)
        self.assertEqual(run["measurements"], observations)
        self.assertEqual(run["decision"], DECISIONS[variant])
        self.assertEqual(run["differences"], [field] if variant in ("declaration", "observed") else [])
        self.assertEqual(run["unresolved"], [field] if variant in ("missing", "copy") else [])
        expected_rows = [dict(object=profile["object"], action=profile["action"], terms=mandate)]
        self.assertEqual(run["readback"], expected_rows if variant == "aligned" else [])
        self.assertIs(type(run["entries"]), int)
        self.assertEqual(run["entries"], len(run["readback"]))
        self.assertEqual(run["evidence_type"], "unsigned_synthetic_resource_readback")
        self.assertEqual(run["engine"], "relation-lab/1")
        uid = UUID(run["run_id"])
        self.assertEqual((uid.hex, uid.version), (run["run_id"], 4))
        self.assertEqual(datetime.fromisoformat(run["at"]).utcoffset(), timedelta(0))

    def test_all_fields_and_variants_over_http(self):
        counts = Counter()
        identifiers = set()
        started = datetime.now(timezone.utc)
        for case_id, profile in self.profiles.items():
            for spec in profile["fields"]:
                field = spec["key"]
                for variant in VARIANTS:
                    with self.subTest(case=case_id, field=field, variant=variant):
                        response = self.http.post(URL, json=dict(case_id=case_id, field=field, variant=variant))
                        self.assertEqual(response.status_code, 200, response.text)
                        run, = response.json()["runs"]
                        self.assert_report(run, case_id, field, variant)
                        self.assertLessEqual(started, datetime.fromisoformat(run["at"]))
                        self.assertLessEqual(datetime.fromisoformat(run["at"]), datetime.now(timezone.utc))
                        self.assertNotIn(run["run_id"], identifiers)
                        identifiers.add(run["run_id"])
                        counts[run["decision"]] += 1
        field_count = sum(len(profile["fields"]) for profile in self.profiles.values())
        self.assertEqual(len(identifiers), len(VARIANTS) * field_count)
        self.assertEqual(counts, {"ALLOW": field_count, "DENY": 2 * field_count, "HOLD": 2 * field_count})

    def test_direction_of_reviewed_owner_permissions(self):
        # Freeze these pairs separately: reversing both sides in the fixture still
        # gives the same DENY and would pass the generic decision-matrix test.
        reviewed = (
            ("nz-whatsapp-vote", "purpose", "Głos w konkursie", "Powiązanie nowego urządzenia z kontem"),
            ("us-salary-review", "purpose", "Wgląd w informację o wynagrodzeniu", "Autoryzacja dodatkowego urządzenia"),
            ("ch-google-app", "scope", "Kalendarz testowy", "Poczta i kontakty"),
            ("binance-delegacja", "authorization", "Wypłaty wstrzymane", "Wypłaty dozwolone"),
            ("binance-delegacja", "delegation", "Delegacja unieważniona", "Delegacja nadal aktywna"),
            ("hk-qhms-ehealth", "provider_state", "Placówka aktywna", "Placówka zawieszona"),
            ("hk-qhms-ehealth", "generation", "Generacja 41", "Generacja 42"),
            ("pcloud-pass", "event_state", "Zatwierdzono rejestrację urządzenia", "Odnotowano tylko próbę logowania"),
            ("fifa-dostep", "recipient", "Czytelnik Alfa", "Czytelnik Beta"),
            ("fifa-dostep", "resource", "Dokument A17", "Dokument B42"),
            ("fifa-dostep", "scope", "Metadane dokumentu", "Pełna treść dokumentu"),
            ("us-medicare-rpp-claims", "ordered_test", "RPP", "COVID"),
            ("us-medicare-rpp-claims", "performance", "PERFORMED", "NOT_PERFORMED"),
            ("us-medicare-rpp-claims", "execution_order", "ORDER-A17", "ORDER-B42"),
        )
        for case_id, field, permitted, changed in reviewed:
            with self.subTest(case=case_id, field=field):
                response = self.http.post(URL, json=dict(case_id=case_id, field=field, variant="observed"))
                self.assertEqual(response.status_code, 200, response.text)
                run, = response.json()["runs"]
                self.assertEqual((run["mandate"][field], run["candidate"][field]), (permitted, permitted))
                self.assertEqual(run["measurements"][field]["value"], changed)
                self.assertEqual((run["decision"], run["readback"]), ("DENY", []))

    def test_batch_order_and_independent_sql_readback(self):
        for case_id, field in (("ms-vendor", "operator"), ("fifa-dostep", "scope"), ("hk-qhms-ehealth", "provider_state"), ("hk-qhms-ehealth", "generation")):
            with self.subTest(case=case_id, field=field):
                self.assert_batch_readback(case_id, field)

    def assert_batch_readback(self, case_id, field):
        # Retain the five ephemeral databases until this test independently reads each table.
        with TemporaryDirectory() as root:
            paths = []

            def retain():
                directory = Path(root) / str(len(paths))
                directory.mkdir()
                paths.append(directory / "effects.sqlite")
                return nullcontext(str(directory))

            with patch("portal.relation_lab.TemporaryDirectory", side_effect=retain):
                response = self.http.post(URL, json=dict(case_id=case_id, field=field, variant="all"))
            self.assertEqual(response.status_code, 200, response.text)
            runs = response.json()["runs"]
            self.assertEqual([run["variant"] for run in runs], list(VARIANTS))
            self.assertEqual(len({run["run_id"] for run in runs}), 5)
            self.assertEqual(len(paths), 5)
            for path, run in zip(paths, runs):
                with self.subTest(variant=run["variant"]):
                    self.assert_report(run, case_id, field, run["variant"])
                    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                        rows = db.execute("SELECT op,object,action,terms FROM effect").fetchall()
                    self.assertEqual([op for op, *_ in rows], [run["run_id"]] * run["entries"])
                    self.assertEqual([dict(object=o, action=a, terms=json.loads(t)) for _, o, a, t in rows],
                                     run["readback"])

    def test_invalid_selections_and_request_bodies(self):
        invalid = [{}, None, [], True, {"case_id": "ms-vendor"}, {**FIRST, "extra": "ignored"}]
        for key in FIRST:
            invalid.extend({**FIRST, key: value} for value in (None, True, 1, [], {}, "", "unknown"))
        for body in invalid:
            with self.subTest(body=body):
                response = self.http.post(URL, content=json.dumps(body), headers={"Content-Type": "application/json"})
                self.assertEqual(response.status_code, 422)
                self.assertNotIn("runs", response.json())
        for body, media, status in (
            (b"{}", "text/plain", 415),
            (b"{", "application/json", 400),
            (b'{"field":"operator","field":"tenant"}', "application/json", 400),
            (b" " * 4097, "application/json", 413),
        ):
            with self.subTest(media=media, status=status):
                response = self.http.post(URL, content=body, headers={"Content-Type": media})
                self.assertEqual(response.status_code, status)
                self.assertNotIn("runs", response.json())


if __name__ == "__main__":
    unittest.main()
