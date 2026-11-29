"""Exercise every catalog card through Chromium against a disposable loopback portal."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from .browser_check import local_portal
from .browser_check_cards import FINANCIAL, RESOURCES, verify_download
from .browser_check_scene import entries_on_disk, inject_operator_pin
from .effect_lab import assess
from .test_incident_catalog import catalog_files
from transakcje.witness_v2 import cyclometer


OUTCOMES = {"aligned": ("ALLOW", 1), "declaration": ("DENY", 0),
            "observed": ("DENY", 0), "missing": ("HOLD", 0), "copy": ("HOLD", 0)}
PROFILE_PATH = Path(__file__).with_name("static") / "proby-relacji.json"


def input_pins():
    root = Path(__file__).resolve().parents[1]
    files = (
        "portal/static/incydenty.json", "portal/static/incydenty-obserwacje.json", "portal/static/proby-relacji.json",
        "portal/static/incydenty.html", "portal/static/zasoby.html", "portal/static/relacje.html",
        "portal/static/case-guidance.js", "portal/static/case-graph.js", "portal/static/incydenty.js",
        "portal/static/zasoby.js", "portal/static/readback-proof.js", "portal/static/relacje.js",
        "portal/static/process-scene.js", "portal/server.py", "portal/supplier.py", "portal/effect_lab.py",
        "portal/relation_lab.py", "portal/browser_check_all_examples.py", "portal/browser_check.py",
        "portal/browser_check_scene.py", "portal/browser_check_cards.py", "portal/test_incident_catalog.py",
        "transakcje/engine.py", "transakcje/observer.py", "transakcje/witness.py",
        "transakcje/witness_v2.py", "transakcje/archive_v1/witness.py",
    )
    return {p: hashlib.sha256((root / p).read_bytes()).hexdigest() for p in files}


def check_model_record(run, case_id, profile, field, variant):
    decision, count = OUTCOMES[variant]
    assert (run["case_id"], run["field"], run["variant"]) == (case_id, field, variant)
    assert (run["decision"], run["entries"]) == (decision, count)
    assert run["evidence_type"] == "unsigned_synthetic_resource_readback"
    assert UUID(hex=run["run_id"]).version == 4
    expected = {f["key"]: f["approved"] for f in profile["fields"]}
    assert run["mandate"] == expected
    for spec in profile["fields"]:
        key = spec["key"]
        changed = key == field
        actual_declaration = spec["changed"] if changed and variant == "declaration" else spec["approved"]
        assert run["candidate"][key] == actual_declaration
        reference = {"origin": "resource", "source": spec["source"], "value": spec["approved"]}
        if changed and variant == "observed":
            reference["value"] = spec["changed"]
        if changed and variant == "missing":
            reference.update(origin="absent", value=None)
        if changed and variant == "copy":
            reference.update(origin="declaration", source="Kopia deklaracji", value=actual_declaration)
        assert run["measurements"][key] == reference
    assert run["differences"] == ([field] if variant in ("declaration", "observed") else [])
    assert run["unresolved"] == ([field] if variant in ("missing", "copy") else [])
    entry = {"object": profile["object"], "action": profile["action"], "terms": expected}
    assert run["readback"] == ([entry] if count else [])


def check_relations(page, case_id, title, profile):
    from playwright.sync_api import expect

    page.locator("#case-model").click()
    expect(page.locator("#rel-title")).to_have_text(title)
    actual_fields = page.locator("#rel-field option").evaluate_all("(fields) => fields.map(f => f.value)")
    assert actual_fields == [spec["key"] for spec in profile["fields"]]
    result = []
    for spec in profile["fields"]:
        field = spec["key"]
        page.select_option("#rel-field", field)
        with page.expect_response(lambda r: r.url.endswith("/api/relations/run")) as action:
            page.locator("#rel-all").click()
        response = action.value
        assert response.ok and response.request.post_data_json == dict(case_id=case_id, field=field, variant="all")
        packet = response.json()
        variants = page.locator("#rel-runs button")
        expect(variants).to_have_count(len(OUTCOMES))
        expect(page.locator("#rel-status")).to_have_text("Zakończone próby: 5.")
        with page.expect_download() as download:
            page.locator("#rel-download").click()
        assert download.value.path().read_bytes() == response.body()
        assert len(packet["runs"]) == len(OUTCOMES)
        for index, (variant, run) in enumerate(zip(OUTCOMES, packet["runs"], strict=True)):
            check_model_record(run, case_id, profile, field, variant)
            variants.nth(index).click()
            expect(page.locator("#rel-verdict")).to_contain_text(run["decision"])
            expect(page.locator("#rel-stage-text")).to_contain_text(run["run_id"])
            highlighted = page.locator("#rel-table tr.diff th").all_text_contents()
            assert highlighted == ([] if variant == "aligned" else [spec["label"]]), (case_id, field, variant)
            result.append({"id": run["run_id"], "field": field, "variant": variant, "decision": run["decision"]})
    return result


def check_finance(page, folder, row, observer_pin):
    from playwright.sync_api import expect

    challenges = {}
    def capture(req):
        parts = urlsplit(req.url)
        if parts.path.endswith("/evidence"):
            challenges[parts.path.split("/")[-2]] = parse_qs(parts.query)["challenge"][0]
    page.on("request", capture)
    try:
        page.locator("#case-payment").click()
        expect(page.locator("#variant")).to_have_value(row["variant"])
        page.locator("#run-pair").click()
        expect(page.locator("#pair-summary")).to_contain_text("Zgodny skutek (1 wpis)")
        expect(page.locator("#pair-summary")).to_contain_text("Blokada potwierdzona (0 wpisów)")
        expected_variant = ["CONFIRMED", "BLOCKED"] if row["variant"] == "duplicate-invoice" else ["BLOCKED"]
        result = []
        for section, expected in (("control", ["CONFIRMED"]), ("scenario", expected_variant)):
            downloads = page.locator(f"#{section}-output .receipt button")
            expect(downloads).to_have_count(len(expected))
            for index, verdict in enumerate(expected):
                doc = verify_download(page, downloads.nth(index))
                e = doc["evidence"]
                case = e["case_id"]
                verified = cyclometer(e, expected_case=case, challenge=challenges[case], observer_public_key=observer_pin)
                assert verified["verdict"] == doc["assessment"]["verdict"] == verdict
                rows = entries_on_disk(folder, case)
                assert e["receipt"]["entries"] == len(rows) == int(verdict == "CONFIRMED")
                if rows:
                    source, target, amount = rows[0]
                    assert source.endswith("/A") and target.endswith("/B") and amount == 18500
                    receipt = e["receipt"]["movements"]
                    assert receipt[doc["accounts"]["A"]] == -18500 and receipt[doc["accounts"]["B"]] == 18500
                result.append({"id": case, "arm": section, "verdict": verdict, "entries": len(rows)})
        assert set(challenges) == {r["id"] for r in result}
        return result
    finally:
        page.remove_listener("request", capture)


def resource_entries(folder, case):
    with closing(sqlite3.connect((folder / "resources.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        rows = []
        for table in ("registry", "outbox"):
            for audience, classification, data in db.execute(
                f"SELECT destination,classification,content FROM {table} WHERE case_id=?", (case,)
            ):
                rows.append(dict(resource=table, audience=audience, classification=classification,
                                 sha256=hashlib.sha256(data).hexdigest(), bytes=len(data)))
        return rows


def check_resources(page, folder, row, observer_pin, owner_pin):
    from playwright.sync_api import expect

    challenges = {}
    def capture(req):
        if req.url.endswith("/api/resources/run") and req.method == "POST":
            data = req.post_data_json
            assert data["variant"] not in challenges
            challenges[data["variant"]] = data["challenge"]
    page.on("request", capture)
    try:
        page.locator("#case-resource").click()
        expect(page.locator("#variant")).to_have_value(row["effect"])
        page.locator("#run-both").click()
        expect(page.locator("#run-status")).to_contain_text("Porównanie zakończone.")
        result = []
        control = row["effect"].split("-")[0] + "-approved"
        for side, variant, expected in (("control", control, "CONFIRMED"), ("variant", row["effect"], "BLOCKED")):
            doc = verify_download(page, page.locator(f"#{side}-result button"))
            e = doc["packet"]["evidence"]
            case = e["case"]
            assert e["variant"] == variant
            assert assess(doc["packet"], case, challenges[variant], observer_pin, owner_pin) == doc["verdict"] == expected
            rows = resource_entries(folder, case)
            assert rows == e["entries"] and len(rows) == int(expected == "CONFIRMED")
            result.append({"id": case, "arm": side, "verdict": expected, "entries": len(rows)})
        assert len(challenges) == 2
        return result
    finally:
        page.remove_listener("request", capture)


def run(page, origin, folder):
    from playwright.sync_api import expect

    base, _, cases = catalog_files()
    base_ids = {row["id"] for row in base}
    prof = json.loads(PROFILE_PATH.read_bytes())["cases"]
    finance = FINANCIAL | {k for k,v in cases.items() if k not in base_ids and v.get("lab_route") == "payment"}
    resources = RESOURCES | {k for k,v in cases.items() if k not in base_ids and v.get("lab_route") == "resource"}
    assert len(prof) + len(finance) + len(resources) == len(cases)
    assert set(prof) | finance | resources == set(cases)
    observer = (folder / "observer.pub").read_bytes()
    owner = (folder / "resource.key.pub").read_bytes()
    inject_operator_pin(page, origin, observer, "/incydenty.html?*")
    inject_operator_pin(page, origin, observer, "/zasoby.html?*")
    errors, posts, results = [], [], {}
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", lambda req: posts.append(urlsplit(req.url).path) if req.method == "POST" else None)
    for case_id, row in cases.items():
        try:
            page.goto(origin + "/incydenty.html?case=" + case_id)
            expect(page.locator("#source-title")).to_have_text(row["title"])
            if case_id in prof:
                result = check_relations(page, case_id, row["title"], prof[case_id])
                kind = "model"
            elif case_id in finance:
                result = check_finance(page, folder, row, observer)
                kind = "payment"
            else:
                result = check_resources(page, folder, row, observer, owner)
                kind = "resource"
            results[case_id] = {"kind": kind, "runs": result}
        except Exception as exc:
            raise RuntimeError(f"Catalog card failed: {case_id}") from exc
    assert not errors, errors
    runs = [r for item in results.values() for r in item["runs"]]
    assert len({r["id"] for r in runs}) == len(runs)
    field_count = sum(len(p["fields"]) for p in prof.values())
    assert Counter(posts) == {"/api/relations/run": field_count, "/api/resources/run": 2 * len(resources),
                              "/api/scenarios/supplier-release/run": 2 * len(finance)}, Counter(posts)
    cards = {}
    for card_id, item in results.items():
        signed = item["kind"] in ("payment", "resource")
        records = item["runs"]
        outcomes = Counter(r["verdict" if signed else "decision"] for r in records)
        cards[card_id] = {"kind": item["kind"], "trials": len(records), "outcomes": dict(outcomes),
                          "readback_entries": sum(r["entries"] for r in records) if signed else outcomes["ALLOW"],
                          "evidence": "verified_observer_signatures_and_sql" if signed else "unsigned_synthetic_readback",
                          "signed_reports_verified": len(records) if signed else 0}
        if not signed:
            cards[card_id]["fields"] = [spec["key"] for spec in prof[card_id]["fields"]]
    def count_rows(filename, statement):
        with closing(sqlite3.connect((folder / filename).as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute(statement).fetchone()[0]

    storage = {
        "payment_slots": count_rows("portal.sqlite", "SELECT count(*) FROM slots"),
        "ledger_postings": count_rows("ledger.sqlite", "SELECT count(*) FROM transactions"),
        "resource_runs": count_rows("resources.sqlite", "SELECT count(*) FROM runs"),
        "resource_entries": count_rows("resources.sqlite", "SELECT (SELECT count(*) FROM outbox) + (SELECT count(*) FROM registry)"),
    }
    for kind, cases_key, entries_key in (("payment", "payment_slots", "ledger_postings"),
                                         ("resource", "resource_runs", "resource_entries")):
        cards_of_kind = [item for item in cards.values() if item["kind"] == kind]
        assert sum(item["trials"] for item in cards_of_kind) == storage[cases_key]
        assert sum(item["readback_entries"] for item in cards_of_kind) == storage[entries_key]
    return dict(completed_at_utc=datetime.now(timezone.utc).isoformat(), environment="disposable loopback",
                database_totals=storage,
                unique_ids=len(runs), cards=len(results), model_fields=field_count,
                cards_by_kind=dict(Counter(item["kind"] for item in results.values())),
                model_decisions=dict(Counter(r["decision"] for r in runs if "decision" in r)),
                signed_verdicts=dict(Counter(r["verdict"] for r in runs if "verdict" in r)),
                signed_postings=sum(r.get("entries", 0) for r in runs), http_posts=dict(Counter(posts)),
                cases=cards)


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="Path to Chromium (defaults to Playwright's browser)")
    parser.add_argument("--report", type=Path, help="Save per-card results as JSON")
    args = parser.parse_args()
    initial_pins = input_pins()
    with TemporaryDirectory() as directory, local_portal(Path(directory)) as origin, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chromium)
        try:
            page = browser.new_page(locale="pl-PL", reduced_motion="reduce")
            page.set_default_timeout(8000)
            report = run(page, origin, Path(directory))
        finally:
            browser.close()
    if initial_pins != input_pins():
        raise RuntimeError("The tested source files changed during the run")
    report["input_sha256"] = initial_pins
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}, indent=2))


if __name__ == "__main__":
    main()
