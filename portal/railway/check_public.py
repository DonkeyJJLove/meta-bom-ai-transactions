"""Check the public portal against the static files of this checkout."""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import Request, urlopen


DEFAULT_ORIGIN = "https://preview-dcfc7772539816cf.up.railway.app"
STATIC = Path(__file__).resolve().parents[1] / "static"
PAGES = {
    "/": "index.html",
    "/incydenty": "incydenty.html",
    "/relacje.html?case=ms-vendor": "relacje.html",
    "/process-scene.js": "process-scene.js",
    "/proby-relacji.json": "proby-relacji.json",
}


def check(origin):
    def read(path):
        request = Request(origin.rstrip("/") + path, headers={
            "Cache-Control": "no-cache", "Accept-Encoding": "identity",
            "User-Agent": "Meta-SBOM availability check",
        })
        with urlopen(request, timeout=20) as response:
            if response.status != 200:
                raise ValueError(f"{path}: HTTP {response.status}")
            body = response.read(2_000_001)
            if len(body) > 2_000_000:
                raise ValueError(f"{path}: response exceeds the expected size")
            return response.headers.get_content_type(), body

    hashes = {}
    for path, filename in PAGES.items():
        _, body = read(path)
        received = hashlib.sha256(body).hexdigest()
        expected = hashlib.sha256((STATIC / filename).read_bytes()).hexdigest()
        if received != expected:
            raise ValueError(f"{path}: expected file {filename} from this revision, received SHA-256 {received}")
        hashes[path] = received
    media, body = read("/healthz")
    health = json.loads(body) if media == "application/json" else None
    if not isinstance(health, dict) or health.get("ok") is not True:
        raise ValueError(f"/healthz: expected a JSON readiness response (media type received: {media})")
    return {"origin": origin, "sha256": hashes, "api_ready": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default=DEFAULT_ORIGIN)
    print(json.dumps(check(parser.parse_args().origin), indent=2))
