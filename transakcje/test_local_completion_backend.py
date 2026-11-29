"""Regression cases for passive localhost-only GGUF inference and its scoring interface."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import local_completion_backend as adapter
from . import large_model_eval


class BackendTests(unittest.TestCase):
    def test_reject_external_origin_and_non_gguf(self):
        with self.assertRaises(ValueError):
            adapter.LocalCompletion("http://192.0.2.1:8772","demo.gguf",20)
        with self.assertRaises(ValueError):
            adapter.LocalCompletion("http://127.0.0.1:8772","subdir/demo.gguf",20)

    def test_answer_excludes_reasoning_and_pin_follows_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            file=Path(directory)/"demo.gguf"
            file.write_bytes(b"GGUF-a")
            backend=adapter.LocalCompletion("http://127.0.0.1:8772",file.name,10)
            def fake(address,path,timeout,payload=None):
                if path=="/v1/models":
                    return {"data":[{"id":str(file)}]}
                self.assertEqual(path,"/v1/chat/completions")
                self.assertEqual(payload["messages"],[{"role":"user","content":"fixed evidence"}])
                self.assertNotIn("tools",payload)
                return {"model":str(file),"choices":[{"finish_reason":"length","message":{
                    "role":"assistant","content":None,"reasoning_content":'{"verdict":"CONFIRMED"}'}}],
                        "usage":{"prompt_tokens":122,"completion_tokens":64}}
            with patch.object(adapter.protocol,"request",side_effect=fake):
                self.assertEqual(backend.identify(), hashlib.sha256(b"GGUF-a").hexdigest())
                content,metrics=backend.generate("fixed evidence")
                self.assertEqual(content,"")
                self.assertTrue(metrics["reasoning_present"])
                self.assertEqual(metrics["finish_reason"],"length")
                self.assertEqual(metrics["completion_tokens"],64)
                self.assertNotIn("CONFIRMED",str(metrics))
                file.write_bytes(b"GGUF-b")
                self.assertEqual(backend.identify(),hashlib.sha256(b"GGUF-b").hexdigest())

    def test_larger_preregistered_budget_is_sent_and_recorded_without_changing_prompt(self):
        for budget in (64,512):
            with self.subTest(budget=budget):
                backend=adapter.LocalCompletion("http://127.0.0.1:8772","demo.gguf",8,max_tokens=budget)
                backend.selected="demo.gguf"
                obj={"model":"demo.gguf","choices":[{"finish_reason":"stop","message":{
                    "role":"assistant","content":'{"verdict":"UNKNOWN"}'}}]}
                with patch.object(adapter.protocol,"request",return_value=obj) as send:
                    raw,metrics=backend.generate("invariant evidence")
                payload=send.call_args.args[3]
                self.assertEqual(backend.options["max_tokens"],budget)
                self.assertEqual(metrics["max_tokens"],budget)
                self.assertEqual(payload["max_tokens"],budget)
                self.assertEqual(payload["messages"],[{"role":"user","content":"invariant evidence"}])
                self.assertEqual((payload["temperature"],payload["seed"],payload["reasoning_effort"]),(0,7901,"low"))
                self.assertEqual(raw,'{"verdict":"UNKNOWN"}')

    def test_rejects_ambiguity_and_unrelated_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            a,b=root/"a"/"demo.gguf",root/"b"/"demo.gguf"
            for path in (a,b):
                path.parent.mkdir()
                path.write_bytes(b"GGUF-local")
            backend=adapter.LocalCompletion("http://127.0.0.1:8772",b.name,10,b)
            with patch.object(adapter.protocol,"request",return_value={"data":[{"id":str(a)},{"id":str(b)}]}):
                with self.assertRaises(ValueError):
                    backend.identify()
            with patch.object(adapter.protocol,"request",return_value={"data":[{"id":str(a)}]}):
                with self.assertRaises(ValueError):
                    backend.identify()

    def test_run_campaign_marks_length_even_when_truncated_text_looks_like_verdict(self):
        from . import local_model_eval
        case=local_model_eval.selected_cases("smoke")[0]
        case=dict(case,order_index=0,seed="sample",variant=0,prompt_sha256="a"*64)
        row=large_model_eval.collect(case,"sample.gguf","a"*64,"test",
            lambda prompt: ('{"verdict":"CONFIRMED"}',{"finish_reason":"length"}),"llama.cpp")
        self.assertEqual(row["model_response_text"],'{"verdict":"CONFIRMED"}')
        self.assertIsNone(row["model_verdict"])
        self.assertEqual(row["error"],"generation_limit")
