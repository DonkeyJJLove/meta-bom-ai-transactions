"""Post-hoc 512-token Ollama control on the published 105-case subset."""
import argparse
import json
from pathlib import Path

from . import large_model_eval as large
from . import local_model_eval as local

SUBSET_SHA256 = "4f903e80adbfbc3277eb1ec73bff59d6890af52debbb89d0b9cae509aa7564cb"


def generate(address, model, timeout, prompt, options):
    reply = local.request(address, "/api/generate", timeout, {
        "model": model, "prompt": prompt, "format": local.SCHEMA, "stream": False, "options": options,
    })
    if reply.get("model") != model or reply.get("done") is not True or not isinstance(reply.get("response"), str):
        raise ValueError("incomplete or mismatched model response")
    keys = ("load_duration", "total_duration", "prompt_eval_count", "prompt_eval_duration", "eval_count", "eval_duration")
    metrics = {k: reply[k] for k in keys if type(reply.get(k)) is int}
    if isinstance(reply.get("done_reason"), str):
        metrics.update(finish_reason=reply["done_reason"], done_reason=reply["done_reason"])
    return reply["response"], metrics


def run(dataset, out, model, expected_digest, timeout, base_url, max_tokens, resume):
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    if manifest["cases"] != 105 or manifest["fixture_sha256"] != SUBSET_SHA256:
        raise ValueError("use the frozen 105-case control corpus")
    if max_tokens != 512:
        raise ValueError("this supplementary control requires exactly 512 output tokens")
    options = dict(large.OPTIONS, num_predict=max_tokens)
    address = local.local_address(base_url)
    result = large.run_campaign(
        dataset, out, model, expected_digest, timeout, resume, "ollama",
        lambda: local.installed_digest(address, model, timeout),
        lambda prompt: generate(address, model, timeout, prompt, options), options=options)
    local.write_summary(out / "supplement.json", {
        "design": "post-hoc paired Ollama control after initial GPT-OSS results",
        "client_sha256": large.sha(Path(__file__).read_text(encoding="utf-8").encode()),
        "fixture_sha256": SUBSET_SHA256, "model": model, "options": options,
        "planned": 105, "completed": result["completed"],
    })
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--expected-digest", required=True)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--max-tokens", type=int, required=True, choices=(512,))
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    result = run(**vars(args))
    print(json.dumps(result, indent=2))
    return 0 if result["run_complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
