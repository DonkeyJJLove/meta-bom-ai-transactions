"""Collect signed evidence from the fixed financial and resource examples on a live portal."""
import argparse
import base64
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import secrets
import tempfile
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import ZIP_DEFLATED, ZipFile

from portal.sprawdz_katalog_v2 import (
    EFFECT, FINANCIAL, ROLES, SCHEMA, add_inputs, audit, ensure_public, pins_from_args, plan, require, sha,
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")


class LivePortal:
    def __init__(self, base):
        parts = urlsplit(base)
        require(parts.scheme == "https" and parts.hostname and not parts.username and not parts.password
                and not parts.query and not parts.fragment, "expected the HTTPS base URL of the portal")
        self.base = base.rstrip("/")
        self.opener = build_opener(NoRedirect)

    def raw(self, path, *, body=None, bearer=None):
        headers = {"Accept":"application/json", "Cache-Control":"no-cache"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if bearer:
            headers["Authorization"] = "Bearer " + bearer
        req = Request(self.base+path, data=json_bytes(body) if body is not None else None, headers=headers)
        with self.opener.open(req, timeout=35) as response:
            require(response.status == (201 if body is not None else 200), "unexpected HTTP status")
            data = response.read(4_000_001)
            require(len(data) <= 4_000_000, "unexpected response size")
            return data


def redact_run(case):
    # Only these public response fields can be archived. In particular a duplicate
    # invoice response has two independent bearer credentials, one per case.
    fields = ("id","terms","digest","evidence","assessment","accounts","variant","scenario","results")
    result = {k:case[k] for k in fields if k in case}
    if "prior" in case:
        result["prior"] = redact_run(case["prior"])
    return result


def run_fixture(server, model, variant):
    challenge = secrets.token_hex(24)
    body = dict(variant=variant, challenge=challenge)
    route = "/api/resources/run" if model == "effect" else "/api/scenarios/supplier-release/run"
    run = json.loads(server.raw(route,body=body))
    if model == "effect":
        return run["packet"]["evidence"]["case"], challenge, [], run
    reads, challenges = [], []
    cases = [run["prior"],run] if "prior" in run else [run]
    for case in cases:
        require(re.fullmatch("[0-9a-f]{32}",case["id"]) and re.fullmatch("[A-Za-z0-9_-]{43}",case["token"]),
                "invalid fixed-case response")
        nonce = secrets.token_hex(24)
        raw_read = server.raw("/api/cases/"+case["id"]+"/evidence?challenge="+nonce, bearer=case["token"])
        reads.append(json.loads(raw_read))
        challenges.append(nonce)
    record = {"run":redact_run(run), "reads":reads}
    encoded = json_bytes(record)
    require(all(case["token"].encode() not in encoded for case in cases), "bearer leaked into response evidence")
    return run["id"], challenge, challenges, record


def collect(server, catalog_path, destination, pins):
    catalog = catalog_path.read_bytes()
    require(server.raw("/incydenty.json") == catalog, "live site catalog differs from pinned external catalog")
    resources = json.loads(server.raw("/api/resources"))
    variants = json.loads(server.raw("/api/scenarios/supplier-release"))["variants"]
    require(set(resources["fixtures"]) == set(EFFECT) and {v["id"] for v in variants} == FINANCIAL,
            "site fixture catalog mismatch")
    for role in ("owner", "observer"):
        require(base64.b64decode(resources["public_keys"][role], validate=True) == pins[role], "site pin mismatch: " + role)
    cards = json.loads(catalog)
    scopes = plan(cards)
    manifest = dict(format=SCHEMA, origin=server.base, start_utc=timestamp(), catalog_sha256=sha(catalog),
                    catalog_count=len(cards),run_count=len(scopes),public_sha256={r:sha(pins[r]) for r in ROLES},cases=[])
    destination = Path(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as work:
        pending = Path(work)/"verified.zip"
        with ZipFile(pending, "w", compression=ZIP_DEFLATED) as z:
            z.writestr("catalog.json",catalog)
            for role in ROLES:
                z.writestr(role+".pub",pins[role])
            for group,model,source,variant in scopes:
                op,nonce,challenges,record = run_fixture(server,model,variant)
                require(re.fullmatch("[0-9a-f]{32}",op), "invalid case identifier")
                ensure_public(record)
                name = "cases/"+op+".json"
                data = json_bytes(record)
                z.writestr(name,data)
                manifest["cases"].append(dict(group=group,model=model,source=source,variant=variant,case_id=op,
                                              challenge=nonce,read_challenges=challenges,path=name,sha256=sha(data)))
            manifest["end_utc"] = timestamp()
            z.writestr("manifest.json",json_bytes(manifest))
        result = audit(pending,catalog_path,pins)
        pending.replace(destination)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_inputs(parser)
    parser.add_argument("--site",required=True)
    parser.add_argument("--out",required=True,type=Path)
    args = parser.parse_args()
    print(json.dumps(collect(LivePortal(args.site),args.catalog,args.out,pins_from_args(args)),indent=2))


if __name__ == "__main__":
    main()
