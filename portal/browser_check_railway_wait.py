"""Check the Railway cold-start page with a local, disposable HTTP fixture."""
import argparse
from collections import Counter
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit


PAGE = Path(__file__).with_name("railway").joinpath("pending.html").read_bytes()
DEEP_PATH = "/relacje.html?case=ms-vendor&field=operator"
FRAGMENT = "#obserwacja"


@contextmanager
def fixture():
    state = {"page_ready": False, "health": (200, "text/html", PAGE)}
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.command, self.path))
            if self.path == "/healthz":
                status, media, body = state["health"]
            else:
                body = b'<h1 id="ready">Laboratorium</h1>' if state["page_ready"] else PAGE
                status, media = 200, "text/html; charset=utf-8"
            self.send_response(status)
            self.send_header("Content-Type", media)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}{DEEP_PATH}{FRAGMENT}", state, requests
        finally:
            server.shutdown()
            thread.join(timeout=3)


def run(browser):
    from playwright.sync_api import expect

    with fixture() as (url, state, hits):
        page = browser.new_page(viewport={"width": 360, "height": 740}, locale="pl-PL")
        # Accelerate only timers so unavailable-API retries finish promptly.
        page.clock.install()
        page.goto(url)
        expect(page.locator("#title")).to_have_text("Uruchamianie portalu")
        assert page.evaluate("innerWidth >= document.documentElement.scrollWidth")
        for status, kind, body in (
            (200, "text/html", PAGE),
            (200, "text/plain", b'{"ok":true}'),
            (200, "application/json", b'{"ok":1}'),
            (503, "application/json", b'{"ok":true}'),
        ):
            state["health"] = status, kind, body
            with page.expect_response(lambda response: urlsplit(response.url).path == "/healthz"):
                page.clock.run_for(3500)
        assert sum(path == DEEP_PATH for _, path in hits) == 1
        for _ in range(14):
            page.clock.run_for(3500)
            if page.locator("#retry").is_visible():
                break
        expect(page.locator("#retry")).to_be_visible()
        expect(page.locator("#status")).to_contain_text("nadal nie odpowiada")
        previous = len(hits)
        page.clock.run_for(10000)
        assert len(hits) == previous

        state["health"] = 200, "application/json; charset=utf-8", b'{"ok":true}'
        with page.expect_navigation():
            page.locator("#retry").click()
        assert page.url == url
        expect(page.locator("#status")).to_contain_text("strona nadal jest niedostępna")
        count = len(hits)
        page.clock.run_for(60000)
        assert len(hits) == count
        state["page_ready"] = True
        with page.expect_navigation():
            page.locator("#retry").click()
        expect(page.locator("#ready")).to_contain_text("Laboratorium")
        assert page.url == url
        assert all(method == "GET" and path in {DEEP_PATH, "/healthz"} for method, path in hits)
        assert Counter(path for _, path in hits)[DEEP_PATH] == 3
        page.close()

    with fixture() as (url, _, hits):
        page = browser.new_page(java_script_enabled=False)
        page.goto(url)
        expect(page.locator("noscript p")).to_contain_text("Odśwież tę stronę ręcznie")
        assert hits == [("GET", DEEP_PATH)]
        page.close()


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", default=None)
    args = parser.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=args.chromium)
        try:
            run(browser)
        finally:
            browser.close()
    print("Passed: strict health content, bounded polling, reload guard, deep link, mobile and no-JS fallback.")
