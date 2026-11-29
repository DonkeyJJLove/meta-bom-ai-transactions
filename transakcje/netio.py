"""Transport for external experiment clients. No database or server imports."""
from transakcje.client import Client


def send(url, token, path, payload=None, *, ca=None, timeout=12):
    client = Client(url, token, ca, timeout=timeout)
    return client.call("GET" if payload is None else "POST", path, payload)


def ok(url, token, path, payload=None, **kwargs):
    status, result = send(url, token, path, payload, **kwargs)
    if not 200 <= status < 300:
        raise RuntimeError(f"HTTP {status} for {path}: {result}")
    return result
