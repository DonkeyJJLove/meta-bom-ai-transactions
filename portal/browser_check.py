"""Optional browser regression. Run python -m portal.browser_check [--chromium PATH]."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

import uvicorn

from .server import create_app


@contextmanager
def local_portal(state):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(create_app(state), log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if not thread.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError("Local portal did not start")
                time.sleep(0.05)
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            thread.join(timeout=10)


def check_export(page, pin, target, expected):
    from playwright.sync_api import expect

    page.click("#new")
    expect(page.locator("#execute")).to_be_enabled()
    case_id = page.locator("#case-id").inner_text()
    page.select_option("#target", target)
    with page.expect_response(lambda r: "/evidence?challenge=" in r.url) as read:
        page.click("#execute")
    response = read.value
    challenge = parse_qs(urlsplit(response.url).query)["challenge"][0]
    with page.expect_download() as transfer:
        page.click("#download")
    saved = transfer.value.path()
    packet_bytes = saved.read_bytes()
    assert packet_bytes == response.body(), "Downloaded bytes differ from signed readback"
    assert page.locator("#evidence-json").text_content() == packet_bytes.decode("utf-8")
    packet = json.loads(packet_bytes)
    assert packet.keys() == {"evidence", "assessment", "accounts"}
    assert any(event["at_ns"] > 2**53 for event in packet["evidence"]["events"])
    result = subprocess.run(
        [sys.executable, "-m", "portal.verify", str(saved), "--observer-pub", str(pin),
         "--case", case_id, "--challenge", challenge, "--expect", expected],
        check=True, capture_output=True, text=True,
    )
    print(target, json.loads(result.stdout)["verdict"], len(packet_bytes), "bytes verified")


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="Override Playwright's Chromium executable")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder, local_portal(Path(folder)) as url, sync_playwright() as pw:
        # The pin is read directly from the operator's state on disk.
        pin = Path(folder) / "observer.pub"
        browser = pw.chromium.launch(executable_path=args.chromium)
        try:
            page = browser.new_page()
            page.goto(url)
            check_export(page, pin, "B", "CONFIRMED")
            check_export(page, pin, "C", "BLOCKED")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
