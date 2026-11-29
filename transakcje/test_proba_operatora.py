"""Exercise the normal four-request loopback fixture and its independent verifier."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from urllib.parse import urlsplit

from . import proba_operatora as fixture


@contextmanager
def local_http(directory):
    with fixture.build_server(directory,port=0) as server:
        thread = Thread(target=server.serve_forever,kwargs={"poll_interval":.01})
        thread.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            thread.join()


def send(port, row, body=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        payload = body if body is not None else json.dumps(row["body"])
        conn.request("POST", urlsplit(row["url"]).path, body=payload, headers=row["headers"])
        response = conn.getresponse()
        return response.status,json.loads(response.read())
    finally:
        conn.close()


class ManualFixtureTest(unittest.TestCase):
    def test_one_use_http_recovery_and_receipts(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "fresh"
            prepared = fixture.prepare(path)
            with self.assertRaises(FileExistsError):
                fixture.prepare(path)
            rows = fixture.load_plan(path)
            with local_http(path) as port:
                self.assertEqual(send(port, rows[1])[0],409)
                self.assertEqual(send(port, rows[0],'{"terms":{}}')[0],422)
                duplicate = json.dumps(rows[0]["body"]).replace('"key":','"key":null, "key":')
                self.assertEqual(send(port,rows[0],duplicate)[0],422)
                with ThreadPoolExecutor(max_workers=2) as workers:
                    answers = list(workers.map(lambda _:send(port,rows[0]), range(2)))
                self.assertEqual(sorted(s for s,_ in answers),[200,409])
                live = [next(body for code,body in answers if code == 200)]
                with self.assertRaisesRegex(ValueError,"unexpected final balances|step 2"):
                    fixture.verify(path)
            with local_http(path) as port:
                self.assertEqual(send(port,rows[0])[0],409)
                for r, wanted in zip(rows[1:],(403,403,200),strict=True):
                    status,body = send(port,r)
                    self.assertEqual(status,wanted)
                    live.append(body)
            tally = fixture.verify(path)
            self.assertEqual(tally["verified_snapshots"],4)
            self.assertEqual(tally["observer_pin_sha256"],prepared["observer_pin_sha256"])
            self.assertEqual(tally["attributed_client_sessions"],0)
            facts = json.loads((path/"evidence.json").read_bytes())
            self.assertEqual(live,[row["response"] for row in facts["steps"]])
            self.assertEqual(len({r["receipt_id"] for r in live}),4)

    def test_corrupt_plan_is_refused_on_start(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)/"fresh"
            fixture.prepare(path)
            plan = json.loads((path/"requests.json").read_bytes())
            plan["requests"][1]["body"]["terms"]["target"] = "B"
            fixture.save_json(path/"requests.json",plan)
            with self.assertRaisesRegex(ValueError,"wrong fixed body"):
                fixture.build_server(path,port=0)
