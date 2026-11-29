"""Run paired finite native M7 reference calibrations during the user-defined window."""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def run(root):
    start = dt.datetime.now(dt.UTC)
    window = json.loads((root/"clock.json").read_bytes())
    deadline = dt.datetime.fromisoformat(window["deadline_utc"])
    src = root/"src"
    inputs = Path(r"E:\MetaBOM-AI-Transactions\pelna-2mld-20261129\wejscia-v1\data")
    os.environ["TMP"] = os.environ["TEMP"] = str(root/"tmp")
    for workers in (1, 4, 8, 12):
        if dt.datetime.now(dt.UTC) + dt.timedelta(minutes=2) > deadline:
            return
        dest = root/f"run-m7-ref-{workers}"
        if dest.exists():
            raise ValueError(f"benchmark destination exists: {dest.name}")
        clock = time.perf_counter()
        begin = dt.datetime.now(dt.UTC)
        args = [sys.executable, "-B", "-m", "transakcje.kampania_pelna", "run", str(dest),
                "--cases", "384", "--batch-size", "32", "--workers", str(workers), "--min-free-gib", "12",
                "--input-dir", str(inputs), "--retain-all-reports", "--report-codec", "mbom-semantic-v1"]
        so = root/(dest.name+".stdout")
        with so.open("xb") as out, (root/(dest.name+".stderr")).open("xb") as err:
            result = subprocess.run(args, cwd=src, stdout=out,stderr=err, stdin=subprocess.DEVNULL)
        elapsed = time.perf_counter()-clock
        if result.returncode:
            raise SystemExit(result.returncode)
        state = json.loads(so.read_bytes())
        if not state["finished"] or state["completed"] != 384 or state["failures"]:
            raise ValueError("Incomplete calibration")
        doc = {"host":"MOON","begin":begin.isoformat(),"end":dt.datetime.now(dt.UTC).isoformat(),
               "cases":384,"workers":workers,"batch_size":32,"seconds":elapsed,"cases_per_s":384/elapsed,
               "manifest":state["manifest_sha256"],"hour_begin":window["start_utc"],
               "calibration_series_begin":start.isoformat()}
        with (root/(dest.name+".json")).open("x") as f:
            json.dump(doc,f)


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(strict=True))
