"""Verify archived Meta-BOM responses locally, without making any HTTP requests."""
import argparse
import base64
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .witness import FIELDS, cyclometer, verify_snapshot


MAX_HAR_BYTES = 32 * 1024 * 1024
MAX_BODY_BYTES = 4 * 1024 * 1024
CASE_PATH = re.compile(r"/v1/cases/([0-9a-f]{32})/evidence")
REPORTABLE_FIELDS = frozenset(FIELDS) | {"legs", "movements"}


def origin_key(url, *, bare=False):
    """A HAR address is compared as data and never dereferenced."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("invalid origin")
    if parts.username is not None or parts.password is not None:
        raise ValueError("credentials in origin")
    if bare and (parts.path not in ("", "/") or parts.query or parts.fragment):
        raise ValueError("expected an origin without path or parameters")
    port = parts.port
    return (parts.scheme, parts.hostname, port if port is not None else (443 if parts.scheme == "https" else 80))


def select_case(entry, origin):
    if not isinstance(entry, dict):
        return None
    req, res = entry.get("request"), entry.get("response")
    if not isinstance(req, dict) or not isinstance(res, dict):
        return None
    if req.get("method") != "GET" or res.get("status") != 200:
        return None
    url = req.get("url")
    if not isinstance(url, str):
        return None
    try:
        if origin_key(url) != origin:
            return None
        match = CASE_PATH.fullmatch(urlsplit(url).path)
    except ValueError:
        return None
    return match.group(1) if match else None


def parse_body(content):
    text = content.get("text")
    if not isinstance(text, str):
        raise ValueError("body unavailable")
    encoding = content.get("encoding")
    if encoding == "base64":
        if len(text) > 4 * ((MAX_BODY_BYTES + 2) // 3):
            raise ValueError("body exceeds limit")
        raw = base64.b64decode(text, validate=True)
    elif encoding is None:
        raw = text.encode("utf-8")
    else:
        raise ValueError("unsupported HAR encoding")
    if len(raw) > MAX_BODY_BYTES:
        raise ValueError("body exceeds limit")
    return json.loads(raw.decode("utf-8"))


def verify_har(har, origin, public_key):
    if not isinstance(public_key, bytes) or len(public_key) != 32:
        raise ValueError("expected the separately supplied 32-byte observer public key")
    origin = origin_key(origin, bare=True)
    log = har.get("log") if isinstance(har, dict) else None
    if not isinstance(log, dict) or log.get("version") != "1.2" or not isinstance(log.get("entries"), list):
        raise ValueError("expected HAR 1.2 with an entries array")
    accepted, ignored, missing, rejected, duplicates = [], 0, 0, 0, 0
    seen = set()
    for entry in log["entries"]:
        case = select_case(entry, origin)
        if case is None:
            ignored += 1
            continue
        content = entry["response"].get("content")
        if not isinstance(content, dict) or not isinstance(content.get("text"), str) or not content["text"]:
            missing += 1
            continue
        try:
            doc = parse_body(content)
            verify_snapshot(doc, expected_case=case, public_key=public_key)
            verdict = cyclometer(doc)
            signature = base64.b64decode(doc["proof"]["signature"], validate=True)
            if signature in seen:
                duplicates += 1
                continue
            seen.add(signature)
            # Project an allowlist only. No URLs, query strings, plaintext bodies,
            # arbitrary error text, cookies, secrets or headers enter the output.
            accepted.append({"case_id":case, "verdict":verdict["verdict"],
                             "fields":sorted(REPORTABLE_FIELDS.intersection(verdict["fields"]))})
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
            rejected += 1
    return {"mode":"offline", "live_freshness_verified":False, "entries":len(log["entries"]),
            "ignored":ignored, "missing_body":missing, "rejected":rejected, "duplicates":duplicates,
            "verified_snapshots":len(accepted), "distinct_cases":len({r["case_id"] for r in accepted}),
            "observations":accepted}


def load_bounded(path, limit):
    with path.open("rb") as f:
        data = f.read(limit+1)
    if len(data) > limit:
        raise ValueError("input exceeds size limit")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("har", type=Path)
    parser.add_argument("--origin", required=True, help="exact observer origin, e.g. https://lab.example:8011")
    parser.add_argument("--observer-pub", type=Path, required=True, help="independently trusted raw Ed25519 public key")
    args = parser.parse_args()
    try:
        raw = json.loads(load_bounded(args.har, MAX_HAR_BYTES).decode("utf-8-sig"))
        result = verify_har(raw, args.origin, load_bounded(args.observer_pub, 32))
    except (OSError, ValueError, RecursionError):
        parser.exit(2, "Could not read a bounded HAR 1.2 file, origin and 32-byte public key.\n")
    print(json.dumps(result, indent=2))
    return int(bool(result["rejected"] or result["missing_body"] or not result["verified_snapshots"]))


if __name__ == "__main__":
    raise SystemExit(main())
