"""Verify externally provisioned reader key, bound case and per-read challenge for series B."""
import argparse
import hashlib
import json
from pathlib import Path

from .recount_b import load
from .witness import verify_snapshot


def verify(directory):
    manifest=json.loads((directory/'run.json').read_text())
    reader_key=bytes.fromhex(manifest['observer_public_key_hex'])
    key_hash=hashlib.sha256(reader_key).hexdigest()
    values=load(directory/'cases.jsonl.gz')
    known_cases=set()
    known_challenges=set()
    for row in values:
        case=row['id']
        final=next(v for v in reversed(row['calls']) if v['path'].endswith('/evidence') and v['status']==200)
        challenge=final['query']['challenge']
        if case in known_cases or len(challenge)!=64 or challenge in known_challenges:
            raise ValueError('expected unique case and challenge')
        verified=row['verified_snapshot']
        if verified!={'case_id':case, 'challenge':challenge, 'reader_public_key_sha256':key_hash}:
            raise ValueError('recorded verification disagrees with input')
        verify_snapshot(final['response'],expected_case=case,challenge=challenge,public_key=reader_key)
        known_cases.add(case)
        known_challenges.add(challenge)
    if len(known_cases)!=30:
        raise ValueError('incomplete release series')
    return {'cases':len(known_cases),'verified_signatures':len(known_cases),'distinct_challenges':len(known_challenges),
            'trusted_public_key_sha256':key_hash,'all_verified':True}


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    print(json.dumps(verify(parser.parse_args().directory),indent=2))
