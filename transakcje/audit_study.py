"""Independently recount the shipped A/B/C evidence and check its file manifest."""
import hashlib
import json
from pathlib import Path

from . import recount_a, recount_b, recount_c, verify_b_snapshots


def load(path):
    return json.loads(path.read_text())


def require_equal(actual, expected, label):
    if actual != expected:
        raise ValueError(f"{label}: evidence differs from recorded result")


def main():
    data = Path(__file__).resolve().parent / "badanie"
    for line in (data / "SHA256SUMS.txt").read_text().splitlines():
        digest, reference = line.split("  ", 1)
        path = data / reference
        if not path.resolve().is_relative_to(data.resolve()):
            raise ValueError("invalid evidence manifest path")
        with path.open("rb") as f:
            require_equal(hashlib.file_digest(f, "sha256").hexdigest(), digest, reference)
    a = recount_a.audit(data)
    require_equal(a, load(data/"a-wyniki.json"), "A")
    b = {}
    for series in ("B-holdout","B-wydanie"):
        folder = data / series
        b[series] = recount_b.recount(recount_b.load(folder / "cases.jsonl.gz"))
        require_equal(b[series], load(folder/"summary.json"), series)
    sig = verify_b_snapshots.verify(data/"B-wydanie")
    require_equal(sig,load(data/"B-wydanie/kontrola-podpisow.json"),"B receipt signatures")
    cpath=data/"c"
    rows = recount_a.records(cpath/"przypadki.jsonl")
    c = recount_c.summarize(rows,load(cpath/"metadane.json"))
    require_equal(c,load(cpath/"wyniki.json"),"C")
    print(json.dumps({"A_notes":a["invoice"],"B":b,"signed_readbacks":sig["verified_signatures"],
                      "C_ai":c["ai"],"C_deterministic_exact":{k:c[k]["exact_verdict"] for k in ("baseline","cyclometer")}},
                     indent=2,ensure_ascii=False))


if __name__=="__main__":
    main()
