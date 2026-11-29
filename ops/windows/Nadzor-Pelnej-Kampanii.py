"""Keep the native Moon 2-billion-case run above its disk floor and log each runner exit."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

TOTAL = 2_000_000_000
FLOOR = 12 * 1024 ** 3
INPUT = Path(r"E:\MetaBOM-AI-Transactions\pelna-2mld-20261129\wejscia-v1\data")


def write_event(root, event, **fields):
    line = {"utc": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
    with (root / "supervision.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")
        f.flush()


def validate_install(root):
    manifest = json.loads((root / "installed.json").read_text(encoding="utf-8-sig"))
    for name, digest in manifest["runtime_files"].items():
        path = (root / "src" / name).resolve()
        if not path.is_relative_to((root / "src").resolve()):
            raise ValueError("unexpected source path")
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise ValueError("installed source digest changed: " + name)


def run(root, retain_all_reports=False, workers=4, report_codec=None):
    import msvcrt
    if workers <= 0:
        raise ValueError("worker count must be positive")
    if report_codec and not retain_all_reports:
        raise ValueError("select complete report retention when selecting a report codec")
    out = root / "campaign"
    with (root / "supervisor.lock").open("a+b") as lock:
        if lock.seek(0, os.SEEK_END) == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        while True:
            validate_install(root)
            if (out / "STOP").exists():
                write_event(root, "manual_stop")
                return 76
            if (root / "done.json").exists():
                return 0
            if any(out.glob("FAIL-*")):
                write_event(root, "prior_failure")
                return 1
            free = shutil.disk_usage(root).free
            if free < FLOOR:
                write_event(root, "disk_floor", free_bytes=free)
                while shutil.disk_usage(root).free < FLOOR:
                    if (out / "STOP").exists():
                        return 76
                    time.sleep(60)
                continue
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            cmd = [sys.executable, "-B", "-m", "transakcje.kampania_pelna", "run",
                   str(out), "--cases", str(TOTAL), "--batch-size", "256",
                   "--min-free-gib", "12", "--workers", str(workers), "--input-dir", str(INPUT)]
            if retain_all_reports:
                cmd.append("--retain-all-reports")
            if report_codec:
                cmd.extend(("--report-codec", report_codec))
            write_event(root, "starting", cases=TOTAL, workers=workers, free_bytes=free,
                        retain_all_reports=retain_all_reports, report_codec=report_codec)
            with (root / ("runner-" + stamp + ".log")).open("xb") as f:
                code = subprocess.run(cmd, cwd=root / "src", stdin=subprocess.DEVNULL,
                                      stdout=f, stderr=subprocess.STDOUT,
                                      creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS).returncode
            write_event(root, "runner_exit", code=code)
            if code == 0:
                with (root / "done.json").open("x", encoding="utf-8") as f:
                    json.dump({"runner_exit": 0, "utc":datetime.now(timezone.utc).isoformat()}, f)
                return 0
            if code != 75:
                return code
            time.sleep(60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--report-codec", help="Frozen codec selected for complete report retention")
    parser.add_argument("--retain-all-reports", action="store_true",
                        help="Keep the full signed evidence and report for every case in a separate campaign")
    args = parser.parse_args()
    run_root = args.root.resolve(strict=True)
    if not run_root.drive or shutil.disk_usage(run_root).total <= FLOOR:
        raise SystemExit("expected dedicated campaign volume")
    sys.exit(run(run_root, args.retain_all_reports, args.workers, args.report_codec))
