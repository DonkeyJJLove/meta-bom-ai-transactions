"""Verify a portal receipt offline against an operator-provided Ed25519 key."""
import argparse
import json
from pathlib import Path
import re

from transakcje.witness_v2 import cyclometer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("--observer-pub", type=Path, required=True, help="32-byte pinned public key")
    parser.add_argument("--case", required=True)
    parser.add_argument("--challenge", required=True, help="nonce chosen before reading the ledger")
    parser.add_argument("--expect", choices=["BLOCKED", "CONFIRMED"], required=True)
    args = parser.parse_args()
    if not re.fullmatch("[0-9a-f]{32,128}", args.challenge):
        parser.error("expected a 32–128 character lowercase hex challenge")
    with args.packet.open(encoding="utf-8-sig") as stream:
        packet = json.load(stream)
    if not isinstance(packet, dict):
        parser.error("expected a signed JSON observation")
    evidence = packet.get("evidence", packet)
    verdict = cyclometer(evidence, expected_case=args.case, challenge=args.challenge,
                         observer_public_key=args.observer_pub.read_bytes())
    print(json.dumps(verdict, ensure_ascii=False, indent=2))
    return int(verdict["verdict"] != args.expect)


if __name__ == "__main__":
    raise SystemExit(main())
