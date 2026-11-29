"""Evaluate fixed public evidence on a preloaded GGUF via a loopback llama.cpp server."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat

from . import local_model_eval as protocol

# The server owns its context size. Each request uses one common frozen prompt.
OPTIONS = {"temperature": 0, "seed": 7901, "max_tokens": 64, "context": "server-configured",
           "response_format": "json_schema", "reasoning_effort": "low"}


def basename(value):
    return PureWindowsPath(value).name if isinstance(value, str) else ""


class LocalCompletion:
    def __init__(self, url, model_name, timeout, model_file=None, max_tokens=64):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.gguf", model_name, flags=re.I):
            raise ValueError("use the exact public GGUF basename")
        if not 0 < timeout <= 600 or not 1 <= max_tokens <= 4096:
            raise ValueError("invalid timeout or output budget")
        self.address = protocol.local_address(url)
        self.name = model_name
        self.timeout = timeout
        self.file = Path(model_file) if model_file else None
        self.options = dict(OPTIONS, max_tokens=max_tokens)
        self.selected = None

    def metadata(self):
        answer = protocol.request(self.address, "/v1/models", self.timeout)
        matches = [item for item in answer.get("data", []) if isinstance(item, dict)
                   and basename(item.get("id")) == self.name]
        if len(matches) != 1:
            raise ValueError("expected exactly one matching preloaded model")
        return matches[0]

    def identify(self):
        item = self.metadata()
        identity = item["id"]
        candidate = self.file or Path(identity)
        if not candidate.is_absolute() or basename(str(candidate)) != self.name:
            raise ValueError("a trusted absolute local GGUF path is required")
        if str(candidate).startswith(("//", "\\\\")) or not candidate.is_file():
            raise ValueError("use a materialized local GGUF file on the server's host")
        if Path(identity).is_absolute() and not Path(identity).samefile(candidate):
            raise ValueError("reported model path differs from the pinned file")
        with candidate.open("rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or stream.read(4) != b"GGUF":
                raise ValueError("invalid GGUF header")
            stream.seek(0)
            sha = hashlib.file_digest(stream, "sha256").hexdigest()
            after = os.fstat(stream.fileno())
        if (before.st_size,before.st_mtime_ns) != (after.st_size,after.st_mtime_ns):
            raise ValueError("GGUF file changed during fingerprinting")
        self.selected = identity
        return sha

    def generate(self, prompt):
        if self.selected is None:
            raise ValueError("identify the preloaded model before inference")
        payload = {"model": self.selected, "messages":[{"role":"user", "content":prompt}],
                   "stream":False, "n":1, "temperature":0, "seed":self.options["seed"],
                   "max_tokens":self.options["max_tokens"], "reasoning_effort":self.options["reasoning_effort"],
                   "response_format":{"type":"json_schema","json_schema":{
                       "name":"transfer_verdict","strict":True,"schema":protocol.SCHEMA}}}
        response = protocol.request(self.address, "/v1/chat/completions", self.timeout, payload)
        choices = response.get("choices")
        if (not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict)
                or basename(response.get("model")) != self.name):
            raise ValueError("invalid or mismatched completion identity")
        choice = choices[0]
        message = choice.get("message")
        reason = choice.get("finish_reason")
        if not isinstance(message,dict) or message.get("role") != "assistant" or reason not in ("stop","length"):
            raise ValueError("missing terminal assistant response")
        # Only final output is scored. A token budget can be spent entirely on internal reasoning.
        content = message.get("content")
        if content is None:
            content = ""
        if not isinstance(content,str) or len(content) > 32768:
            raise ValueError("invalid final content")
        usage = response.get("usage") or {}
        metrics = {"finish_reason":reason, "max_tokens":self.options["max_tokens"],
                   "reasoning_present":bool(message.get("reasoning_content") or message.get("reasoning"))}
        if isinstance(usage,dict):
            for key in ("prompt_tokens","completion_tokens","total_tokens"):
                if type(usage.get(key)) is int and usage[key] >= 0:
                    metrics[key] = usage[key]
        return content, metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    preview = actions.add_parser("preview", help="show only a public model name from the existing server")
    run = actions.add_parser("run", help="evaluate a frozen corpus in an independent run directory")
    for p in (preview,run):
        p.add_argument("--url",default="http://127.0.0.1:8772")
        p.add_argument("--model-name",required=True)
        p.add_argument("--timeout",type=float,default=180)
    run.add_argument("dataset",type=Path)
    run.add_argument("out",type=Path)
    run.add_argument("--digest",required=True)
    run.add_argument("--model-file",type=Path,help="trusted local GGUF if the server advertises an alias")
    run.add_argument("--max-tokens",type=int,default=64)
    run.add_argument("--resume",action="store_true")
    args = parser.parse_args()
    adapter = LocalCompletion(args.url,args.model_name,args.timeout,getattr(args,"model_file",None),
                              getattr(args,"max_tokens",64))
    if args.action=="preview":
        item = adapter.metadata()
        print(json.dumps({"model":basename(item["id"]), "protocol":"llama.cpp /v1/chat/completions",
                          "file_digest_verified":False}))
        return 0
    from .large_model_eval import run_campaign
    result = run_campaign(args.dataset,args.out,args.model_name,args.digest,args.timeout,args.resume,
                          "llama.cpp",adapter.identify,adapter.generate,options=adapter.options)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result.get("run_complete") and result.get("identity_stable") else 1


if __name__=="__main__":
    raise SystemExit(main())
