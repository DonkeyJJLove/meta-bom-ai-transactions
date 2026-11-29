"""Supervise three HTTPS services on a private laboratory host."""
import argparse
import datetime as dt
import ipaddress
import os
from pathlib import Path
import signal
import ssl
import subprocess
import sys
import time

from .key_permissions import protect_private_key


def make_certificate(destination, names, days):
    """Create a pinned self-signed server identity for an isolated test network."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
    import re

    if not 1 <= days <= 365:
        raise ValueError("certificate lifetime must be between 1 and 365 days")
    alt = []
    for name in names:
        try:
            alt.append(x509.IPAddress(ipaddress.ip_address(name)))
        except ValueError:
            if len(name) > 253 or not all(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                                         for label in name.split(".")):
                raise ValueError("invalid DNS name") from None
            alt.append(x509.DNSName(name))
    private = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.timezone.utc)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Meta-BOM private laboratory")])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(private.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=1)).not_valid_after(now + dt.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName(alt), critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(private, hashes.SHA256()))
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    with os.fdopen(os.open(destination / "server.key", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        protect_private_key(f.fileno(), destination / "server.key")
        f.write(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()))
    (destination / "server.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    print("SHA256 certificate fingerprint:", cert.fingerprint(hashes.SHA256()).hex())


def supervise(args):
    ports = [args.api_port, args.observer_port, args.collector_port]
    if len(set(ports)) != 3 or any(not 1 <= p <= 65535 for p in ports):
        raise ValueError("provide three different TCP ports between 1 and 65535")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(args.cert, args.key)
    args.state.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Configure only the lab services' state and runtime. External authorization
    # tokens used by an operator or by other providers stay in the caller.
    runtime_vars = ("PATH", "HOME", "LANG", "LC_ALL", "LD_LIBRARY_PATH", "VIRTUAL_ENV", "PYTHONPATH",
                    "MB_TX_AUTH_DB", "MB_TX_LEDGER_DB", "MB_TX_SIGN_KEY", "MB_TX_PUBLIC_KEY",
                    "MB_TX_OBSERVER_KEY", "MB_TX_COLLECTOR_DB", "MB_TX_OBSERVER_PUBLIC_PIN",
                    "MB_TX_FEE_POLICY_PINS", "MB_TX_FEE_POLICY_DIR")
    env = {key: os.environ[key] for key in runtime_vars if key in os.environ}
    env["MB_TX_STATE"] = str(args.state.resolve())
    stopped = False
    def stop(signum, frame):
        nonlocal stopped
        stopped = True
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    children = []
    try:
        for service, port in zip(("api", "observer", "collector"), ports, strict=True):
            children.append(subprocess.Popen([
                sys.executable, "-m", "uvicorn", f"transakcje.{service}:app", "--host", args.bind,
                "--port", str(port), "--ssl-certfile", str(args.cert), "--ssl-keyfile", str(args.key),
                "--no-proxy-headers", "--no-access-log"
            ], env=env))
        while not stopped:
            for service in children:
                if service.poll() is not None:
                    raise RuntimeError(f"service PID {service.pid} exited with {service.returncode}")
            time.sleep(.25)
    finally:
        for service in children:
            if service.poll() is None:
                service.terminate()
        for service in children:
            try:
                service.wait(timeout=7)
            except subprocess.TimeoutExpired:
                service.kill()
                service.wait()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    commands = p.add_subparsers(dest="command", required=True)
    cert = commands.add_parser("cert", help="Create certificate in a new directory; copy only server.pem to clients")
    cert.add_argument("directory", type=Path)
    cert.add_argument("--name", required=True, action="append", help="DNS name or IP that clients will connect to")
    cert.add_argument("--days", type=int, default=30)
    run = commands.add_parser("run")
    run.add_argument("--bind", default="127.0.0.1")
    run.add_argument("--state", type=Path, required=True)
    run.add_argument("--cert", type=Path, required=True)
    run.add_argument("--key", type=Path, required=True)
    run.add_argument("--api-port", type=int, default=8010)
    run.add_argument("--observer-port", type=int, default=8011)
    run.add_argument("--collector-port", type=int, default=8012)
    args = p.parse_args()
    os.umask(0o077)
    if args.command == "cert":
        make_certificate(args.directory, args.name, args.days)
    else:
        supervise(args)


if __name__ == "__main__":
    main()
