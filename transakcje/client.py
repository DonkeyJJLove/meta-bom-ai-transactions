"""External JSON client. Requires only Python's standard library and assigned credentials."""
import argparse
from datetime import datetime, timezone
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import ssl
import sys
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, HTTPSHandler, Request


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, hdrs, newurl):
        return None


def endpoint(url):
    parsed = urlsplit(url)
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("supply a base URL without credentials, query or fragment")
    try:
        local = ipaddress.ip_address(parsed.hostname).is_loopback
    except ValueError:
        local = parsed.hostname == "localhost"
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
        raise ValueError("network connections require HTTPS; plain HTTP is for loopback development")
    return url.rstrip("/")


class Client:
    def __init__(self, url, token, ca=None, timeout=10):
        self.url = endpoint(url)
        self.token = token
        self.timeout = timeout
        context = ssl.create_default_context(cafile=ca or None)
        self.opener = build_opener(NoRedirect(), HTTPSHandler(context=context))

    def call(self, method, path, body=None):
        if not path.startswith("/") or path.startswith("//") or "#" in path:
            raise ValueError("expected an absolute path on the configured service")
        headers = {"Accept":"application/json", "Authorization":"Bearer " + self.token}
        data = None
        if body is not None:
            data = json.dumps(body, allow_nan=False).encode()
            headers["Content-Type"] = "application/json"
        req = Request(self.url + path, data=data, headers=headers, method=method)
        try:
            response = self.opener.open(req, timeout=self.timeout)
        except HTTPError as exc:
            response = exc
        with response:
            return response.status, json.load(response)


def call(method, path, body=None):
    return Client(os.environ["MB_TX_URL"], os.environ["MB_TX_TOKEN"],
                  os.environ.get("MB_TX_CA")).call(method, path, body)


def review(client, case_id, input_fn=input):
    path = "/v1/cases/" + quote(case_id, safe="")
    status, draft = client.call("GET", path)
    if status != 200:
        return status, draft
    fields = ("id","org","version","agent","writer","terms","epoch")
    visible = {key:draft[key] for key in fields}
    packed = json.dumps(visible, sort_keys=True, separators=(",",":"), ensure_ascii=False,
                        allow_nan=False).encode("utf-8")
    digest = hashlib.sha256(packed).hexdigest()
    if draft["id"] != case_id or not hmac.compare_digest(digest, draft["digest"]):
        return 409, {"decision":"CANCELLED","reason":"review_digest_mismatch"}
    terms = visible["terms"]
    if terms["currency"] != "PLN":
        return 409, {"decision":"CANCELLED","reason":"unsupported_review_currency"}
    def pln(grosze):
        return f"{grosze // 100},{grosze % 100:02d} PLN"
    try:
        deadline = datetime.fromtimestamp(terms["expires_at"], timezone.utc).isoformat()
    except (ValueError, OverflowError, OSError):
        return 409, {"decision":"CANCELLED","reason":"unrepresentable_deadline"}
    print("Zgoda na pojedynczy przelew.")
    print(f"Rachunek źródłowy: {terms['source']}  Rachunek docelowy: {terms['target']}")
    print("Odbiorca:", json.dumps(terms["beneficiary"], ensure_ascii=True))
    print(f"Kwota: {pln(terms['amount'])}  Opłata: {pln(terms['fee'])}")
    print(f"Łączne obciążenie: {pln(terms['amount'] + terms['fee'])}  Limit: {pln(terms['max_debit'])}")
    print(f"Termin (UTC): {deadline}")
    print("Pola sprawdzone niezależnie przez klienta:")
    # Escaping non-ASCII makes invisible and bidirectional characters explicit.
    print(json.dumps(visible, indent=2, ensure_ascii=True, allow_nan=False, sort_keys=True))
    print(f"SHA-256: {digest}")
    phrase = "ZATWIERDZAM " + draft["digest"][:12]
    if input_fn(f"Aby zatwierdzić tę treść, wpisz {phrase}: ") != phrase:
        return 409, {"decision":"CANCELLED","reason":"operator_did_not_confirm"}
    return client.call("POST", path + "/approve", {"digest":draft["digest"]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.environ.get("MB_TX_URL", "http://127.0.0.1:8010"))
    parser.add_argument("--ca", default=os.environ.get("MB_TX_CA"))
    cmds = parser.add_subparsers(dest="command", required=True)
    approve = cmds.add_parser("review", help="Display canonical terms on the owner's channel and confirm interactively.")
    approve.add_argument("case")
    invoke = cmds.add_parser("call", help="Call an API operation; read a JSON object from a file or stdin (-).")
    invoke.add_argument("method", choices=["GET","POST"])
    invoke.add_argument("path")
    invoke.add_argument("--json", metavar="FILE")
    args = parser.parse_args()
    token = os.environ.get("MB_TX_TOKEN")
    if not token:
        parser.error("set MB_TX_TOKEN to the assigned credential")
    client = Client(args.url, token, args.ca)
    if args.command == "review":
        status, result = review(client, args.case)
    else:
        data = None
        if args.json:
            text = sys.stdin.read() if args.json == "-" else Path(args.json).read_text("utf-8")
            data = json.loads(text)
        status, result = client.call(args.method, args.path, data)
    print(json.dumps({"http":status,"body":result}, ensure_ascii=True))
    return 0 if 200 <= status < 300 else 1


if __name__ == "__main__":
    raise SystemExit(main())
