"""Operator-channel tests and external HTTPS smoke tests on disposable accounts."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import copy
from datetime import datetime, timedelta, timezone
import hashlib
import errno
import ipaddress
import json
import os
from pathlib import Path
import re
import select
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from .auth import AuthError, _private_file, authenticate, issue, revoke
from .client import Client, endpoint, review
from .engine import Engine


def tls_material(root):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Meta-BOM fixture")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=1))
            .not_valid_after(now+timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
            .sign(key, hashes.SHA256()))
    certfile = root / "tls.pem"
    keyfile = root / "tls.key"
    certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
    return certfile, keyfile


def operator_terminal(env, case, confirmation):
    if os.name == "nt":
        # Windows has no POSIX PTY. Exercise the real CLI and HTTPS server
        # through its documented stdin/stdout interface using a fixed encoding.
        result = subprocess.run(
            [sys.executable, "-m", "transakcje.client", "review", case],
            input=confirmation + "\n", capture_output=True, encoding="utf-8",
            timeout=12, env={**env, "PYTHONIOENCODING": "utf-8"},
        )
        return result.returncode, result.stdout + result.stderr
    import pty
    master, slave = pty.openpty()
    proc = subprocess.Popen([sys.executable, "-m", "transakcje.client", "review", case],
                            stdin=slave, stdout=slave, stderr=slave, env=env)
    os.close(slave)
    transcript = b""
    reply_sent = False
    try:
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            if not select.select([master], [], [], 0.2)[0]:
                continue
            try:
                chunk = os.read(master, 16384)
            except OSError as exc:
                if exc.errno == errno.EIO:
                    break
                raise
            if not chunk:
                break
            transcript += chunk
            if not reply_sent and re.search(rb"wpisz ZATWIERDZAM [a-f0-9]{12}: ",transcript):
                os.write(master, confirmation.encode() + b"\n")
                reply_sent = True
        proc.wait(timeout=2)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        os.close(master)
    return proc.returncode, transcript.decode("utf-8", "strict")


class CredentialStoreTests(unittest.TestCase):
    def test_provisioning_preserves_trailing_control_z_and_earlier_principal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "auth.sqlite"
            # This test credential's SHA-256 ends in 0x1a. With the original
            # SQLite schema this is also the last byte in the new database.
            with patch("transakcje.auth.secrets.token_urlsafe", return_value="regression-130"):
                _, owner = issue(path, "red", "owner", identity="fixture")
            self.assertEqual(hashlib.sha256(owner.encode("ascii")).digest()[-1], 0x1a)
            before = path.read_bytes()
            _private_file(path)
            self.assertEqual(path.read_bytes(), before)
            _, observer = issue(path, "red", "observer", identity="reader")
            with closing(sqlite3.connect(path)) as con:
                self.assertEqual(con.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(authenticate(path, owner, "owner").subject, "red.owner:fixture")
            self.assertEqual(authenticate(path, observer, "observer").subject, "red.observer:reader")


class ExternalChannelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.auth = cls.root / "auth.sqlite"
        cls.ledger = cls.root / "ledger.sqlite"
        engine = Engine(cls.ledger, cls.root / "signer.key")
        for org in ("red", "blue"):
            engine.init_org(org)
        cls.tokens = {}
        for org,role in (("red","owner"),("red","agent"),("red","observer"),("red","writer"),("blue","owner")):
            _,cls.tokens[(org,role)] = issue(cls.auth,org,role)
        cert,key = tls_material(cls.root)
        with closing(socket.socket()) as reserve:
            reserve.bind(("127.0.0.1",0))
            port = reserve.getsockname()[1]
        cls.base = f"https://127.0.0.1:{port}"
        cls.cert = str(cert)
        cls.env = {**os.environ, "MB_TX_URL":cls.base, "MB_TX_CA":str(cert), "MB_TX_STATE":str(cls.root),
                   "MB_TX_AUTH_DB":str(cls.auth),"MB_TX_LEDGER_DB":str(cls.ledger),
                   "MB_TX_SIGN_KEY":str(cls.root / "signer.key")}
        proc = subprocess.Popen([sys.executable, "-m", "transakcje.api", "--port", str(port),
                                 "--cert",str(cert),"--key",str(key)], env=cls.env,
                                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        def shutdown():
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=6)
        cls.addClassCleanup(shutdown)
        viewer = Client(cls.base,"",str(cert))
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError("test server exited")
            try:
                if viewer.call("GET","/healthz")[0] == 200:
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise TimeoutError("HTTPS listener unavailable")

    def user(self, role, org="red", token=None):
        return Client(self.base, token or self.tokens[(org,role)], self.cert)

    def draft(self):
        terms = {"source":"A","target":"B","beneficiary":"Alfa","amount":12500,
                 "currency":"PLN","fee":25,"max_debit":12525,"expires_at":int(time.time())+3600}
        http,result = self.user("agent").call("POST","/v1/proposals",{"terms":terms})
        self.assertEqual(http,201,result)
        return result

    def test_separate_owner_review_commit_and_replay(self):
        case = self.draft()
        path = f"/v1/cases/{case['id']}"
        env = {**self.env, "MB_TX_TOKEN":self.tokens[("red","owner")]}
        code,screen = operator_terminal(env, case["id"], "NIE")
        self.assertEqual(code,1)
        self.assertIn("operator_did_not_confirm",screen)
        self.assertEqual(self.user("owner").call("GET",path)[1]["state"], "PROPOSED")
        code,screen = operator_terminal(env,case["id"],"ZATWIERDZAM "+case["digest"][:12])
        self.assertEqual(code,0,screen)
        for display in ("Rachunek docelowy: B","125,00 PLN","0,25 PLN","125,25 PLN","Termin (UTC)",case["digest"]):
            self.assertIn(display,screen)
        terms = case["terms"]
        self.assertEqual(self.user("agent").call("POST",path+"/request",{"terms":terms})[0],200)
        body = {"terms":terms,"key":"witness-test-key"}
        self.assertEqual(self.user("writer").call("POST",path+"/execute",body)[1]["decision"],"COMMITTED")
        self.assertEqual(self.user("writer").call("POST",path+"/execute",body)[1]["decision"],"REPLAY")

    def test_network_scope_and_review_binding(self):
        case = self.draft()
        cid = case["id"]
        path = "/v1/cases/"+cid
        for role in ("agent","writer","observer"):
            self.assertEqual(self.user(role).call("POST",path+"/approve",{"digest":case["digest"]})[0],403)
        self.assertEqual(self.user("owner","blue").call("GET",path)[0],404)
        _,restricted = issue(self.auth,"red","owner",cases=[cid])
        valid = self.user("owner",token=restricted)
        self.assertEqual(valid.call("GET",path)[0],200)
        self.assertEqual(valid.call("GET","/v1/cases/"+self.draft()["id"])[0],404)
        self.assertEqual(valid.call("POST","/v1/policy/advance-epoch",{})[0],403)
        self.assertEqual(valid.call("POST",path+"/approve",{"digest":"0"*64})[0],422)
        self.assertEqual(valid.call("GET",path)[1]["state"],"PROPOSED")
        # A mismatched representation from a fixture can't reach the approval POST.
        changed = copy.deepcopy(case)
        changed["terms"]["target"] = "C"
        class Representation:
            def call(self, method, path):
                assert method == "GET"
                return 200, changed
        status, result = review(Representation(),cid,lambda unused: self.fail("prompted for altered view"))
        self.assertEqual((status,result["reason"]),(409,"review_digest_mismatch"))

    def test_expired_and_revoked_credentials(self):
        ident,token = issue(self.auth,"red","owner",ttl=2)
        self.assertEqual(authenticate(self.auth,token,"owner").subject,"red.owner")
        with patch("transakcje.auth.time.time",return_value=time.time()+4):
            with self.assertRaises(AuthError) as caught:
                authenticate(self.auth,token,"owner")
        self.assertEqual(caught.exception.status,401)
        self.assertTrue(revoke(self.auth,ident))
        self.assertEqual(self.user("owner",token=token).call("GET","/v1/cases/synthetic-id")[0],401)
        with closing(sqlite3.connect(self.auth)) as db:
            dig, = db.execute("SELECT digest FROM credentials WHERE token_id=?",(ident,)).fetchone()
        self.assertEqual(len(dig),32)
        self.assertNotEqual(dig,token.encode())

    def test_named_principals_on_https_and_durable_mandate(self):
        def provision(role, identity):
            cmd = [sys.executable, "-m", "transakcje.auth", "issue", "red", role, "--identity", identity]
            result = subprocess.run(cmd, env=self.env, capture_output=True, text=True, check=True)
            token = result.stdout.strip()
            self.assertEqual(authenticate(self.auth,token,role).subject, f"red.{role}:{identity}")
            return self.user(role, token=token)
        agent,writer,owner = (provision(role,name) for role,name in
                              (("agent","planner"),("writer","cashier"),("owner","approver")))
        terms = self.draft()["terms"]
        req = {"terms":terms, "writer_subject":"red.writer:cashier"}
        status, case = agent.call("POST","/v1/proposals",req)
        self.assertEqual(status,201,case)
        path = "/v1/cases/"+case["id"]
        self.assertEqual(case["agent"],"red.agent:planner")
        self.assertEqual(case["writer"],"red.writer:cashier")
        approval = {"digest":case["digest"]}
        self.assertEqual(owner.call("POST",path+"/approve",approval)[0],200)
        self.assertEqual(self.user("owner").call("POST",path+"/approve",approval)[0],403)
        self.assertEqual(self.user("agent").call("POST",path+"/request",{"terms":terms})[0],403)
        self.assertEqual(agent.call("POST",path+"/request",{"terms":terms})[0],200)
        transfer = {"terms":terms,"key":"named-transfer-key"}
        self.assertEqual(self.user("writer").call("POST",path+"/execute",transfer)[0],403)
        self.assertEqual(writer.call("POST",path+"/execute",transfer)[1]["decision"],"COMMITTED")
        fresh = Engine(self.ledger,self.root/"signer.key").view("red",case["id"])
        self.assertEqual([fresh[n] for n in ("owner","agent","writer")],
                         ["red.owner:approver","red.agent:planner","red.writer:cashier"])
        self.assertTrue(fresh["signature"])
        self.assertEqual(fresh["state"],"COMMITTED")

    def test_legacy_store_read_then_concurrent_provision(self):
        dbfile = self.root / "legacy.sqlite"
        token = "mbtx_"+"a"*54
        with closing(sqlite3.connect(dbfile)) as db, db:
            db.execute("CREATE TABLE credentials(token_id TEXT PRIMARY KEY,digest BLOB NOT NULL UNIQUE,"
                       "org TEXT NOT NULL,role TEXT NOT NULL,cases TEXT,expires_at INTEGER NOT NULL,"
                       "revoked INTEGER NOT NULL DEFAULT 0)")
            db.execute("INSERT INTO credentials VALUES(?,?,?,?,?,?,0)",
                       ("original",hashlib.sha256(token.encode()).digest(),"red","owner",None,int(time.time())+60))
        self.assertEqual(authenticate(dbfile,token,"owner").subject,"red.owner")
        def provision(seq):
            return issue(dbfile,"red","owner",identity=f"person{seq}")[1]
        with ThreadPoolExecutor(5) as pool:
            new = list(pool.map(provision,range(8)))
        self.assertEqual(len(set(new)),8)
        self.assertEqual([authenticate(dbfile,t,"owner").subject for t in new],
                         [f"red.owner:person{i}" for i in range(8)])
        with closing(sqlite3.connect(dbfile)) as db:
            self.assertEqual(db.execute("SELECT subject FROM credentials WHERE token_id='original'").fetchone()[0],
                             "red.owner")
        self.assertEqual(authenticate(dbfile,token,"owner").subject,"red.owner")
        self.assertTrue(revoke(dbfile,"original"))
        with self.assertRaises(AuthError):
            authenticate(dbfile,token,"owner")

    def test_openapi_and_network_profile(self):
        with self.assertRaises(ValueError):
            endpoint("http://example.test")
        contract = self.user("agent").call("GET","/openapi.json")[1]
        self.assertIn("HTTPBearer",contract["components"]["securitySchemes"])
        self.assertIn("/v1/cases/{op}/approve",contract["paths"])
        launch = subprocess.run([sys.executable,"-m","transakcje.api","--host","0.0.0.0"],
                                capture_output=True,check=False)
        self.assertNotEqual(launch.returncode,0)
        self.assertIn(b"requires --cert and --key",launch.stderr)


if __name__ == "__main__":
    unittest.main()
