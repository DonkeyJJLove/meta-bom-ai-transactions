"""Optional Chromium regression for incident-to-fixture navigation and paired evidence."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from portal.browser_check import local_portal
from portal.effect_lab import assess
from portal.test_incident_catalog import GRAPH_FIELDS, catalog_files
from transakcje.witness_v2 import cyclometer


# Independently reviewed routes for the published 84-card source corpus. IDs
# outside these two lists must present the documented incident without a trial.
FINANCIAL = frozenset((
    "optimizely pl-poczta-clo et-unhcr-przetargi sg-kontrahent de-hanau sg-hotel "
    "sg-wymiana-uczniowska ca-anishinabek sg-kurier ms-bec "
).split())

RESOURCES = frozenset((
    "softwareok-instalatory trojanpony ms-agent-framework cursor yoba-bundle "
    "litellm-odwolanie tensorlake-npm memtensor-rejestry anthropic-evaluator "
    "keyv-pochodzenie rust deadbugz-mcp paperclip-skills asyncapi-alpha optinmonster-cdn "
    "arch-aur-opiekun miasma-durabletask "
).split())


def verify_download(page, button):
    with page.expect_download() as download:
        button.click()
    return json.loads(download.value.path().read_bytes())


def context_case_id(url):
    return parse_qs(urlsplit(url).query).get("case", [None])[0]


def check_pcloud_scene(page, catalog):
    from playwright.sync_api import expect

    scene = page.locator("#case-analysis-3d")
    page.goto(catalog + "?case=pcloud-pass#case-analysis-3d")
    expect(scene).to_be_visible()
    points = scene.locator("#case-analysis-points button[data-point]")
    expect(points).to_have_count(6)
    labels = set()
    for key in ("alert", "attempt", "sessions", "registry", "gate", "witness"):
        point = scene.locator(f'#case-analysis-points [data-point="{key}"]')
        expect(point).to_be_visible()
        point.focus()
        point.press("Enter")
        expect(point).to_have_attribute("aria-pressed", "true")
        heading = scene.locator("#case-analysis-heading")
        expect(heading).not_to_have_text("")
        expect(scene.locator("#case-analysis-text")).not_to_have_text("")
        labels.add(heading.inner_text())
    assert len(labels) == 6, "Each point needs its own explanation"

    canvas = scene.locator("#case-analysis-canvas")
    expect(canvas).to_be_visible()
    camera = scene.locator("#case-analysis-view")
    images = []
    for view in ("iso", "top", "front"):
        camera.select_option(view)
        canvas.scroll_into_view_if_needed()
        images.append(canvas.evaluate("c => new Promise(done => requestAnimationFrame(() => "
                                     "requestAnimationFrame(() => done(c.toDataURL()))))"))
    assert len(set(images)) == 3, "The projections must draw different views"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert context_case_id(page.locator("#case-model").get_attribute("href")) == "pcloud-pass"
    page.locator('#case-list [data-id="ms-vendor"]').click()
    expect(scene).to_be_hidden()
    page.locator('#case-list [data-id="pcloud-pass"]').click()
    expect(scene).to_be_visible()
    page.locator("#search").fill("zzzz-brak-wynikow")
    expect(scene).to_be_hidden()


def check(page, origin, state):
    from playwright.sync_api import expect

    base, overlay, observed = catalog_files()
    archive_ids = {row["id"] for row in base}
    rows = observed.values()
    keys = {name: (state / path).read_bytes() for name, path in
            (("owner", "resource.key.pub"), ("observer", "observer.pub"))}
    writes = []
    reads = []
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def log_request(req):
        if req.method == "POST":
            writes.append(req.post_data_json)
        if "/evidence?" in req.url:
            reads.append(req.url)

    page.on("request", log_request)
    catalog = origin + "/incydenty.html"
    check_pcloud_scene(page, catalog)
    page.goto(catalog)
    expect(page.locator("#case-list button")).to_have_count(len(rows))
    for row in rows:
        op = row["id"]
        page.locator(f"#case-list button[data-id='{op}']").click()
        expect(page.locator("#source-title")).to_have_text(row["title"])
        assert context_case_id(page.url) == op
        expect(page.locator("#source-url")).to_have_attribute("href", row["url"])
        graph = page.locator("#case-graph")
        expect(graph).to_be_visible()
        for field in GRAPH_FIELDS:
            expect(graph.locator(f'[data-graph-node="{field}"]')).to_contain_text(overlay["graphs"][op][field])
        payment, resource = (page.locator(item) for item in ("#case-payment", "#case-resource"))
        financial = op in FINANCIAL if op in archive_ids else row.get("lab_route") == "payment"
        using_resource = op in RESOURCES if op in archive_ids else row.get("lab_route") == "resource"
        model = page.locator("#case-model")
        assert model.is_visible() == (not financial and not using_resource), op
        if model.is_visible():
            assert context_case_id(model.get_attribute("href")) == op
        assert payment.is_visible() == financial, op
        assert resource.is_visible() == using_resource, op
        if payment.is_visible():
            payment.click()
            expect(page.locator("#variant")).to_have_value(row["variant"])
            expect(page.locator("#trial-case")).to_have_text(row["title"])
        else:
            expect(page.locator("#run-pair")).to_be_hidden()
        if resource.is_visible():
            assert context_case_id(resource.get_attribute("href")) == op
            resource.click()
            expect(page.locator("#case-title")).to_have_text(row["title"])
            expect(page.locator("#variant")).to_have_value(row["effect"])
            expect(page.locator("#run-both")).to_be_enabled()
            page.locator("#back-catalog").click()
            expect(page.locator("#source-title")).to_have_text(row["title"])

    for h in overlay["hypotheses"]:
        page.goto(catalog + "#hipoteza-" + h["id"])
        detail = page.locator(f'#hipotezy details[data-hypothesis-id="{h["id"]}"]')
        expect(detail).to_be_visible()
        expect(detail).to_have_js_property("open", True)
        for field in ("title", "observation", "hypothesis", "control", "evidence"):
            expect(detail).to_contain_text(h[field])
        detail.locator("a[data-source-case]").click()
        expect(page.locator("#source-title")).to_have_text(observed[h["case_id"]]["title"])
        assert context_case_id(page.url) == h["case_id"]

    for archived in overlay["excluded"]:
        page.goto(catalog + "?case=" + archived)
        expect(page.locator("#selection-note")).to_be_visible()
        expect(page.locator("#source-panel")).to_be_hidden()
        expect(page.locator("#run-pair")).to_be_hidden()
        assert page.locator(f"#case-list button[data-id='{archived}']").count() == 0
        page.goto(origin + "/zasoby.html?case=" + archived)
        expect(page.locator("#run-control")).not_to_be_enabled()

    page.goto(catalog)
    edition_filter = page.locator("#edition-only")
    edition_filter.check()
    new_ids = set(observed) - archive_ids
    buttons = page.locator("#case-list button[data-id]")
    expect(buttons).to_have_count(len(new_ids))
    shown = buttons.evaluate_all("(elements) => elements.map(item => item.dataset.id)")
    assert set(shown) == new_ids
    dates = [observed[identifier]["date"] for identifier in shown]
    assert dates == sorted(dates, reverse=True)
    edition_filter.uncheck()
    expect(buttons).to_have_count(len(rows))
    page.locator("#search").fill("SoftwareOK")
    expect(page.locator("#case-list button")).to_have_count(1)
    expect(page.locator("#case-resource")).to_be_visible()
    page.locator("#search").fill("zzzz-brak-wynikow")
    expect(page.locator("#source-panel")).to_be_hidden()
    expect(page.locator("#run-pair")).to_be_hidden()
    page.locator("#clear-filters").click()
    expect(page.locator("#case-list button")).to_have_count(len(rows))
    assert not writes, "Browsing cards submitted a live operation"
    ahn = "softwareok-instalatory"
    page.goto(catalog + "?case=" + ahn)
    expect(page.locator("#source-title")).to_contain_text("SoftwareOK")
    page.locator("#case-resource").click()
    expect(page.locator("#variant")).to_have_value("registry-content")
    expect(page.locator("#case-title")).to_contain_text("SoftwareOK")
    assert not writes
    page.locator("#run-both").click()
    for output, variant, verdict, count in [
        ("control", "registry-approved", "CONFIRMED", 1),
        ("variant", "registry-content", "BLOCKED", 0),
    ]:
        doc = verify_download(page, page.locator(f"#{output}-result button"))
        e = doc["packet"]["evidence"]
        nonce = next(req["challenge"] for req in writes if req["variant"] == variant)
        assert assess(doc["packet"], e["case"], nonce, keys["observer"], keys["owner"]) == verdict
        assert len(e["entries"]) == count
    assert [req["variant"] for req in writes] == ["registry-approved", "registry-content"]
    page.locator("#back-catalog").click()
    expect(page.locator("#source-title")).to_contain_text("SoftwareOK")
    assert context_case_id(page.url) == ahn
    page.reload()
    expect(page.locator("#source-title")).to_contain_text("SoftwareOK")

    page.set_viewport_size({"width": 360, "height": 780})
    check_pcloud_scene(page, catalog)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.goto(catalog + "?case=ch-klienci-it")
    expect(page.locator("#case-graph")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.goto(catalog + "#hipoteza-" + overlay["hypotheses"][0]["id"])
    expect(page.locator("#hipotezy details[open]").first).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.goto(catalog + "?case=sg-kontrahent")
    page.locator("#case-payment").click()
    expect(page.locator("#variant")).to_have_value("recipient")
    page.locator("#variant").select_option("fee")
    page.locator("#case-list button[data-id='sg-kontrahent']").click()
    expect(page.locator("#variant")).to_have_value("recipient")
    page.locator("#variant").select_option("fee")
    page.locator("#case-payment").click()
    expect(page.locator("#variant")).to_have_value("recipient")
    assert len(writes) == 2
    page.locator("#run-pair").click()
    for output, verdict, count in [("control", "CONFIRMED", 1), ("scenario", "BLOCKED", 0)]:
        doc = verify_download(page, page.locator(f"#{output}-output .receipt button"))
        e = doc["evidence"]
        op = e["case_id"]
        path = next(urlsplit(url) for url in reads if urlsplit(url).path.split("/")[3] == op)
        result = cyclometer(e, expected_case=op, challenge=parse_qs(path.query)["challenge"][0],
                            observer_public_key=keys["observer"])
        assert result["verdict"] == verdict and e["receipt"]["entries"] == count
    assert [req["variant"] for req in writes[2:]] == ["approved", "recipient"]
    expect(page.locator("#pair-summary")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    # Losing the witness response after the second financial write must offer
    # a fresh read of the existing case without creating another payment.
    def interrupt_variant_read(route):
        response = route.fetch()
        if response.json()["assessment"]["verdict"] == "BLOCKED":
            route.fulfill(status=503, body="")
        else:
            route.fulfill(response=response)

    page.route("**/api/cases/*/evidence?*", interrupt_variant_read)
    page.locator("#run-pair").click()
    retry = page.locator("#scenario-output").get_by_role("button", name="Ponów odczyt dowodu")
    expect(retry).to_be_visible()
    expect(page.locator("#scenario-output .receipt button")).to_have_count(0)
    expect(page.locator("#control-output .receipt button")).to_have_count(1)
    assert len(writes) == 6
    page.unroute("**/api/cases/*/evidence?*", interrupt_variant_read)
    retry.click()
    expect(page.locator("#scenario-output .receipt button")).to_have_count(1)
    assert len(writes) == 6 and len(reads) == 5

    for op in ("okta", "be-ro-naczepy"):
        page.goto(catalog + "?case=" + op)
        expect(page.locator("#source-title")).to_be_visible()
        expect(page.locator("#case-payment")).to_be_hidden()
        expect(page.locator("#case-resource")).to_be_hidden()
    page.goto(catalog + "?case=niedopasowana-karta")
    expect(page.locator("#selection-note")).to_be_visible()
    expect(page.locator("#source-panel")).to_be_hidden()
    for op in ("niedopasowana-karta", "okta"):
        page.goto(origin + "/zasoby.html?case=" + op)
        expect(page.locator("#standalone")).to_be_visible()
        expect(page.locator("#run-control")).not_to_be_enabled()
    assert len(writes) == 6

    # A new comparison whose first half fails must never display a previous
    # success as fresh evidence or submit the second half.
    page.goto(origin + "/zasoby.html?case=" + ahn)
    expect(page.locator("#run-both")).to_be_enabled()
    page.locator("#run-both").click()
    expect(page.locator("#variant-result button")).to_be_visible()
    start = len(writes)
    page.route("**/api/resources/run", lambda route: route.fulfill(status=503, body=""))
    page.locator("#run-both").click()
    expect(page.locator("#run-status")).to_contain_text("przerwano")
    expect(page.locator("#variant-result button")).to_have_count(0)
    expect(page.locator("#control-result button")).to_have_count(0)
    assert len(writes) == start + 1
    before = len(writes)
    route_pattern = "**/incydenty-obserwacje.json*"
    incomplete = dict(overlay, graphs={k: v for k, v in overlay["graphs"].items() if k != ahn})
    for response in ({"status": 503, "body": ""}, {"status": 200, "json": incomplete}):
        page.route(route_pattern, lambda route: route.fulfill(**response))
        page.goto(catalog + "?case=" + ahn)
        expect(page.locator("#catalog-error")).to_be_visible()
        expect(page.locator("#catalog-error")).not_to_have_text("")
        expect(page.locator("#case-list button")).to_have_count(0)
        expect(page.locator("#source-panel")).to_be_hidden()
        expect(page.locator("#run-pair")).to_be_hidden()
        page.goto(origin + "/zasoby.html?case=" + ahn)
        expect(page.locator("#standalone")).to_be_visible()
        expect(page.locator("#run-both")).not_to_be_enabled()
        page.unroute(route_pattern)
    assert len(writes) == before
    assert not errors, errors


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="Chromium executable; otherwise uses Playwright's installed browser")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, local_portal(Path(tmp)) as origin, sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium)
        try:
            page = browser.new_page(locale="pl-PL")
            check(page, origin, Path(tmp))
        finally:
            browser.close()
    print("Observed catalog, source-linked hypotheses, graphs, signed pairs, mobile layout and unavailable catalog passed")


if __name__ == "__main__":
    main()
