"""Verify catalog receipt presentation in Chromium against a disposable loopback server."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from .browser_check import local_portal
from .browser_check_scene import entries_on_disk, inject_operator_pin


PAGES = {
    "payment": "/incydenty.html?case=sg-kontrahent",
    "resource": "/zasoby.html?case=softwareok-instalatory",
}
OUTPUTS = {"payment": ("#control-output", "#scenario-output"),
           "resource": ("#control-result", "#variant-result")}
LABELS = {"payment": ("Zgodny skutek", "Blokada potwierdzona"),
          "resource": ("Potwierdzony zapis", "Potwierdzona blokada")}
READBACK = {"payment": "**/api/cases/*/evidence?*", "resource": "**/api/resources/run"}
SIGNATURE = "x-metabom-readback-signature"


def open_case(page, origin, kind, pin):
    path = PAGES[kind]
    if pin is not None:
        inject_operator_pin(page, origin, pin, path.split("?")[0] + "*")
    page.goto(origin + path)
    if kind == "payment":
        page.locator("#case-payment").click()


def assert_no_confirmation(locators, kind):
    from playwright.sync_api import expect
    for panel in locators:
        for verdict in LABELS[kind]:
            expect(panel).not_to_contain_text(verdict)


def check_pair(page, kind, verified):
    from playwright.sync_api import expect
    page.locator("#run-pair" if kind == "payment" else "#run-both").click()
    panels = [page.locator(selector) for selector in OUTPUTS[kind]]
    summary = page.locator("#pair-summary" if kind == "payment" else "#run-status")
    for panel, verdict in zip(panels, LABELS[kind]):
        expect(panel).to_contain_text(verdict if verified else "Odczyt bez weryfikacji")
        expect(panel.get_by_role("button", name="Pobierz", exact=False)).to_be_visible()
        if verified:
            expect(summary).to_contain_text(verdict)
    if not verified:
        assert_no_confirmation([*panels, summary], kind)


def check_invalid(page, kind, problem, folder):
    from playwright.sync_api import expect
    writes, reads = [], []
    def observe(request):
        parts = urlsplit(request.url)
        if request.method == "POST":
            writes.append(parts.path)
        if "/evidence" in parts.path:
            reads.append((parts.path.split("/")[3], parse_qs(parts.query)["challenge"][0]))
    page.on("request", observe)

    def invalid_receipt(route):
        response = route.fetch()
        assert response.ok and response.headers.get(SIGNATURE)
        headers = response.headers.copy()
        body = response.body()
        if problem == "missing_signature":
            del headers[SIGNATURE]
        else:
            # Change only a numeric count / a displayed result in the recorded reply,
            # retaining the actual opaque timestamps, source proofs and signature.
            before, after = ((b'"entries":1', b'"entries":0') if kind == "payment"
                             else (b'"verdict":"CONFIRMED"', b'"verdict":"BLOCKED"'))
            assert before in body
            body = body.replace(before, after, 1)
        headers.pop("content-length", None)
        route.fulfill(status=response.status, headers=headers, body=body)

    pattern = READBACK[kind]
    if problem != "wrong_pin":
        page.route(pattern, invalid_receipt)
    page.locator("#run-control").click()
    output = page.locator(OUTPUTS[kind][0])
    alert = output.get_by_role("alert")
    expect(alert).to_be_visible()
    expect(alert).to_contain_text("odczytu")
    assert_no_confirmation([output, page.locator("#run-status")], kind)
    expect(output.get_by_role("button", name="Pobierz", exact=False)).to_have_count(0)
    assert len(writes) == 1, writes
    if kind == "payment" and problem == "tampered":
        assert len(reads) == 1
        case, first_nonce = reads[0]
        posted = entries_on_disk(folder, case)
        assert len(posted) == 1
        page.unroute(pattern, invalid_receipt)
        output.get_by_role("button", name="Ponów odczyt dowodu").click()
        expect(output).to_contain_text(LABELS[kind][0])
        assert len(writes) == 1
        assert len(reads) == 2 and reads[1][0] == case and reads[1][1] != first_nonce
        assert entries_on_disk(folder, case) == posted


def main():
    from playwright.sync_api import sync_playwright
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="Use this local Chromium executable")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, local_portal(Path(tmp)) as origin, sync_playwright() as pw:
        folder = Path(tmp)
        key = (folder / "observer.pub").read_bytes()
        alternate = (folder / "resource.key.pub").read_bytes()
        assert key != alternate
        browser = pw.chromium.launch(executable_path=args.chromium)
        try:
            for kind in PAGES:
                for mode in ("verified", "no_pin", "wrong_pin", "tampered", "missing_signature"):
                    page = browser.new_page()
                    try:
                        pin = None if mode == "no_pin" else alternate if mode == "wrong_pin" else key
                        open_case(page, origin, kind, pin)
                        if mode in ("verified", "no_pin"):
                            check_pair(page, kind, mode == "verified")
                        else:
                            check_invalid(page, kind, mode, folder)
                    finally:
                        page.close()
        finally:
            browser.close()
    print("Verified both catalog panels, missing and incorrect pins, damaged and unsigned receipts, and payment read-only retry")


if __name__ == "__main__":
    main()
