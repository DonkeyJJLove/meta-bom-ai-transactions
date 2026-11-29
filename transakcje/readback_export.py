"""Expose previously captured public witness responses for a blind read-only offline review."""
import argparse
import json
from pathlib import Path


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("trials",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    with args.output.open('x') as out:
        for line in args.trials.read_text().splitlines():
            doc=json.loads(line)['evidence']
            out.write(json.dumps(doc, ensure_ascii=False)+'\n')

if __name__=='__main__':
    main()
