"""Process-level tests for durable, portable current-client checkpoints."""
import base64
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import checkpoint_store, witness


CASE = "ab"*16


def signed(signer,values,receipt_ns=100,nonce=None):
    head=witness.ZERO
    events=[]
    for seq,value in enumerate(values,1):
        item=dict(seq=seq,kind="test",previous=head,value=value)
        head=witness.digest(item)
        events.append(dict(item,hash=head))
    tip=dict(case_id=CASE,seq=len(events),head=head)
    receipt=dict(read_at_head=head,at_ns=receipt_ns)
    proof=signer.sign(witness.canonical(witness.snapshot_message(CASE,tip,receipt,nonce)))
    return dict(case_id=CASE,events=events,checkpoint=tip,receipt=receipt,proof={
        "public_key":base64.b64encode(signer.public_key().public_bytes_raw()).decode(),"challenge":nonce,
        "signature":base64.b64encode(proof).decode()})


def racing_write(folder,row,key,number):
    root=Path(folder)
    (root/f"ready-{number}").touch()
    until=time.monotonic()+25
    while not (root/"go").exists():
        if time.monotonic()>until:
            raise TimeoutError("test barrier")
        time.sleep(.01)
    try:
        checkpoint_store.verify_and_pin(row,root/"pins",expected_case=CASE,public_key=key)
        return "saved"
    except ValueError:
        return "refused"


class PinTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.pins=self.root/"pins"
        self.signer=Ed25519PrivateKey.generate()
        self.pub=self.signer.public_key().public_bytes_raw()

    def save(self,doc,**kw):
        return witness.verify_and_pin(doc,self.pins,expected_case=CASE,public_key=self.pub,**kw)

    def saved(self):
        return json.loads((self.pins/(witness.digest(CASE)+".json")).read_text())

    def race(self,first,second):
        with ProcessPoolExecutor(max_workers=2,mp_context=multiprocessing.get_context("spawn")) as pool:
            futures=[pool.submit(racing_write,str(self.root),doc,self.pub,n) for n,doc in enumerate((first,second))]
            until=time.monotonic()+25
            while len(list(self.root.glob("ready-*")))!=2:
                if time.monotonic()>until:
                    raise TimeoutError("workers did not start")
                time.sleep(.01)
            (self.root/"go").touch()
            return [f.result(timeout=25) for f in futures]

    def test_two_processes_never_replace_newer_with_older_prefix(self):
        a,b,c=[signed(self.signer,list(range(n))) for n in (1,2,3)]
        self.save(a)
        states=self.race(b,c)
        self.assertIn("saved",states)
        self.assertEqual(self.saved()["head"],c["checkpoint"]["head"])
        with self.assertRaisesRegex(ValueError,"extends"):
            self.save(a)

    def test_only_one_process_can_establish_one_of_two_forks(self):
        root=signed(self.signer,["common"])
        forks=[signed(self.signer,["common",v]) for v in ("left","right")]
        self.save(root)
        results=self.race(*forks)
        self.assertCountEqual(results,["saved","refused"])
        self.assertEqual(self.saved()["head"],forks[results.index("saved")]["checkpoint"]["head"])

    def test_legacy_json_file_challenge_and_atomic_failure(self):
        doc=signed(self.signer,[1],110)
        self.pins.mkdir()
        file=self.pins/(witness.digest(CASE)+".json")
        legacy=dict(doc["checkpoint"],receipt_ns=110,observer_key=base64.b64encode(self.pub).decode())
        file.write_text(json.dumps(legacy))
        with self.assertRaisesRegex(ValueError,"older"):
            self.save(signed(self.signer,[1,2],90))
        fresh=signed(self.signer,[1,2],90,"01"*24)
        with patch.object(checkpoint_store,"_replace",side_effect=OSError("fixture unavailable")):
            with self.assertRaises(OSError):
                self.save(fresh,challenge="01"*24)
        self.assertEqual(self.saved(),legacy)
        self.assertEqual(list(self.pins.glob("*.tmp")),[])
        self.save(fresh,challenge="01"*24)
        self.assertEqual(self.saved()["seq"],2)
        self.assertIs(witness.verify_and_pin,checkpoint_store.verify_and_pin)

    def test_current_cli_rejects_older_signed_read_after_success(self):
        pub=self.root/"pub"
        pub.write_bytes(self.pub)
        doc=self.root/"data.jsonl"
        cmd=[sys.executable,"-m","transakcje.witness","--observer-pub",str(pub),"--input",str(doc),
             "--case",CASE,"--pin-dir",str(self.pins)]
        for count,expected_return in ((2,0),(1,1)):
            doc.write_text(json.dumps(signed(self.signer,list(range(count))))+'\n',encoding="utf8")
            result=subprocess.run(cmd,capture_output=True,text=True)
            self.assertEqual(result.returncode,expected_return,result.stderr)
        self.assertIn("Checkpoint rejected",result.stderr)
        self.assertEqual(self.saved()["seq"],2)


if __name__=="__main__":
    unittest.main()
