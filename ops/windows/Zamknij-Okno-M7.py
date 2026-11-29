"""Close only the admitted M7 directories belonging to one native Moon time window."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time


def utc():
    return datetime.now(timezone.utc)


def create_marker(path, value):
    try:
        with path.open("x", encoding="utf8") as f:
            json.dump(value, f)
    except FileExistsError:
        pass


def main(root):
    clock_file = root / "clock.json"
    clock = json.loads(clock_file.read_bytes())
    deadline = datetime.fromisoformat(clock["deadline_utc"])
    while True:
        left = (deadline - utc()).total_seconds()
        if left <= 0:
            break
        time.sleep(min(left, 30))
    event = {"utc": utc().isoformat(), "deadline_utc": clock["deadline_utc"],
             "clock_sha256": hashlib.sha256(clock_file.read_bytes()).hexdigest()}
    create_marker(root / "DEADLINE", event)
    for run in root.glob("run-m7-*"):
        manifest = run / "manifest.json"
        if not manifest.is_file() or (run / "finish.json").is_file():
            continue
        spec = json.loads(manifest.read_bytes())
        if spec.get("schema") == "full-m7-hour/1" and spec.get("clock", {}).get("deadline_utc") == clock["deadline_utc"]:
            create_marker(run / "STOP", event)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("directory", type=Path)
    main(ap.parse_args().directory.resolve(strict=True))
