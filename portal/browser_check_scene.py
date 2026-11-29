"""Exercise the 3D scene and its live evidence in a disposable local portal."""
import argparse
import base64
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from .browser_check import local_portal
from transakcje.witness_v2 import cyclometer


def inject_operator_pin(page, url, pin, path="/"):
    # The test operator obtains this key directly from the disposable server's disk.
    # Only the document on this loopback origin receives the test configuration.
    def document(route):
        response = route.fetch()
        meta = '<meta name="metabom-observer-pin" content="' + base64.b64encode(pin).decode() + '">'
        route.fulfill(response=response, body=response.text().replace("<head>", "<head>" + meta, 1))
    page.route(url + path, document)


def page_state(page, case, status):
    from playwright.sync_api import expect

    expect(page.locator("html")).to_have_attribute("data-readback", case + ":" + status)
    return page.evaluate("window.measured")


def entries_on_disk(folder, case):
    with closing(sqlite3.connect((folder / "ledger.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute(
            "SELECT source, target, amount FROM transactions WHERE grant_id IN (?, ?) ORDER BY id",
            (case, case + ":fee"),
        ).fetchall()


def check_model(page, writes, *, canvas=True):
    from playwright.sync_api import expect

    scope = page.locator("#observatory")
    expect(scope).to_be_visible()
    expect(page.locator("#new-inline")).to_be_enabled()
    expect(page.locator("#execute")).to_be_disabled()
    page.locator("#mode-model").click()
    steps = page.locator("#scene-steps button[data-step]")
    expect(steps).to_have_count(6)
    expect(page.locator("#scene-play")).to_have_attribute("aria-pressed", "false")
    # Stepping works from the keyboard independently of the rendering backend.
    steps.nth(1).focus()
    page.keyboard.press("Enter")
    expect(steps.nth(1)).to_have_attribute("aria-pressed", "true")
    play = page.locator("#scene-play")
    play.focus()
    page.keyboard.press("Space")
    expect(play).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Space")
    expect(play).to_have_attribute("aria-pressed", "false")
    for scenario in ("approved", "recipient", "amount", "combined"):
        page.select_option("#scene-scenario", scenario)
        steps.nth(2).focus()
        page.keyboard.press("Enter")
        target = page.locator("#scene-fields tr[data-field='target'] td")
        amount = page.locator("#scene-fields tr[data-field='amount'] td")
        expect(target.nth(0)).to_contain_text("B")
        expect(target.nth(1)).to_contain_text("C" if scenario in {"recipient", "combined"} else "B")
        expect(amount.nth(0)).to_contain_text("23")
        differs = scenario in {"amount", "combined"}
        assert (amount.nth(0).inner_text() != amount.nth(1).inner_text()) == differs
        allowed = scenario == "approved"
        steps.nth(3).click()
        expect(page.locator("#scene-decision")).to_have_text("COMMITTED" if allowed else "DENY")
        expect(page.locator("#scene-entries")).to_have_text("—")
        steps.nth(4).click()
        expect(page.locator("#scene-entries")).to_have_text("1" if allowed else "0")
        expect(page.locator("#scene-verdict")).to_have_text("—")
        steps.nth(5).click()
        expect(page.locator("#scene-verdict")).to_have_text("CONFIRMED" if allowed else "BLOCKED")
    if canvas:
        layer = page.locator("#process-canvas")
        expect(layer).to_be_visible()
        page.select_option("#scene-view", "iso")
        def image():
            layer.scroll_into_view_if_needed()
            return layer.evaluate("c => new Promise(done => requestAnimationFrame(() => "
                                  "requestAnimationFrame(() => done(c.toDataURL()))))")

        first = image()
        page.select_option("#scene-view", "top")
        assert image() != first, "Changing camera left the geometry unchanged"
        assert layer.evaluate("""c => {
          const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
          const colors = new Set();
          for (let p = 0; p < d.length; p += 4 * 29) colors.add(d[p] + 256*d[p+1] + 65536*d[p+2]);
          return colors.size > 25;
        }"""), "3D scene did not produce a visible drawing"
    expect(page.locator("#entries")).to_have_text("—")
    assert writes == [], "Exploring the simulation submitted a live operation"


def check_live(page, folder, pin, *, target, expected, count, break_readback=False):
    from playwright.sync_api import expect

    create_button = page.locator("#new-inline")
    if not create_button.is_visible():
        create_button = page.locator("#new")
    with page.expect_response(lambda r: r.url.endswith("/api/cases") and r.request.method == "POST") as create:
        create_button.click()
    case = create.value.json()["id"]
    approved = page_state(page, case, "valid")
    assert approved["entries"] == 0 and approved["verdict"] == "UNKNOWN" and not approved["decision"]
    page.locator("#mode-live").click()
    expect(page.locator("#execute")).to_be_enabled()
    assert entries_on_disk(folder, case) == []
    page.select_option("#target", target)

    if break_readback:
        # Lose just the observation; the real gate HTTP reply must still be visible.
        pattern = "**/api/cases/" + case + "/evidence?*"
        page.route(pattern, lambda route: route.fulfill(status=503, json={"detail": "Test snapshot unavailable"}))
        page.locator("#execute").click()
        pending = page_state(page, case, "unavailable")
        assert pending["decision"] == "DENY" and pending["entries"] is None and pending["verdict"] is None
        assert page.locator("#scene-entries").inner_text().strip() != "0"
        assert "BLOCKED" not in page.locator("#scene-verdict").inner_text().upper()
        page.unroute(pattern)
    with page.expect_response(lambda r: "/evidence?challenge=" in r.url) as snapshot:
        page.locator("#refresh" if break_readback else "#execute").click()
    measured = page_state(page, case, "valid")
    read = snapshot.value
    packet = read.json()["evidence"]
    nonce = parse_qs(urlsplit(read.url).query)["challenge"][0]
    assessment = cyclometer(packet, observer_public_key=pin, expected_case=case, challenge=nonce)
    assert assessment["verdict"] == measured["verdict"] == expected
    assert packet["receipt"]["entries"] == measured["entries"] == count
    assert measured["decision"] == ("COMMITTED" if count else "DENY")
    if not count:
        assert "target" in measured["fields"]
    rows = entries_on_disk(folder, case)
    assert len(rows) == count
    if rows:
        source, dest, amount = rows[0]
        assert source.endswith("/A") and dest.endswith("/B") and amount == 2300
    expect(page.locator("#scene-entries")).to_contain_text(str(count))
    with page.expect_download() as download:
        page.locator("#download").click()
    assert download.value.path().read_bytes() == read.body()
    return case


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="Use this local Chromium executable")
    args = parser.parse_args()
    with TemporaryDirectory() as work, local_portal(Path(work)) as url, sync_playwright() as pw:
        folder = Path(work)
        pin = (folder / "observer.pub").read_bytes()
        browser = pw.chromium.launch(executable_path=args.chromium, args=["--disable-webgl"])
        try:
            for compact in (False, True):
                width = 390 if compact else 1366
                page = browser.new_page(viewport={"width": width, "height": 900}, reduced_motion="reduce")
                page.set_default_timeout(6000)
                errors, writes = [], []
                page.on("pageerror", lambda exc: errors.append(str(exc)))
                page.on("request", lambda req: writes.append(urlsplit(req.url).path) if req.method == "POST" else None)
                if compact:
                    page.add_init_script("HTMLCanvasElement.prototype.getContext = () => null;")
                page.add_init_script(
                    "document.addEventListener('metabom:case-state', ({detail}) => { window.measured = detail;"
                    "document.documentElement.dataset.readback = detail.caseId + ':' + detail.evidenceStatus; });"
                )
                inject_operator_pin(page, url, pin)
                page.goto(url)
                check_model(page, writes, canvas=not compact)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if not compact:
                    first = check_live(page, folder, pin, target="B", expected="CONFIRMED", count=1)
                    second = check_live(page, folder, pin, target="C", expected="BLOCKED", count=0, break_readback=True)
                    assert first != second and len(writes) == 4, writes
                assert not errors, errors
                page.close()
        finally:
            browser.close()
    print("3D model, semantic changes, two signed live cases, missing witness and mobile fallback verified")


if __name__ == "__main__":
    main()
