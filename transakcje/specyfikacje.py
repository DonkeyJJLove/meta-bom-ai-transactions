"""Write the OpenAPI documents emitted by the three public HTTP services."""
import argparse
import json
from pathlib import Path
from transakcje.api import app as transaction
from transakcje.observer import app as observer
from transakcje.collector import app as collector


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true", help="fail if committed specifications differ")
    opts = cli.parse_args()
    root = Path(__file__).resolve().parent
    for name, app in (("transakcje", transaction), ("obserwator", observer), ("kolektor", collector)):
        path = root / f"openapi-{name}.json"
        spec = app.openapi()
        if opts.check:
            if json.loads(path.read_text()) != spec:
                raise SystemExit(f"{path.name} differs from current service")
        else:
            path.write_text(json.dumps(spec, ensure_ascii=False, indent=2, sort_keys=True)+"\n")
        print(path.name)


if __name__ == "__main__":
    main()
