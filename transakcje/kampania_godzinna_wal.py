"""Physical WAL/FULL variant of the native Moon hourly protocol."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import hashlib
from pathlib import Path
import platform
import sys
from unittest.mock import patch

from . import kampania_godzinna as hour
from .sqlite_pisarz_trwaly import SingleWriterEngine


# These are captured during import, before the parent process selects this experiment.
# On Windows each worker is a fresh Python process. It calls execute_block below.
_FULL_BLOCK = hour.execute_block
_SOURCE_PINS = hour.k.source_pins
_STATION = "wal-anchor"


class DurableTimedEngine(SingleWriterEngine, hour.TimedEngine):
    """Preserve the reference perf-counter observation immediately after execute()."""


def execute_block(start, stop):
    # The reference function constructs a new engine for each work directory.
    # This one worker owns the handle; the ASGI thread opens its own read-only DB.
    if hour.TEMPLATE[1]["station"] != _STATION:
        raise ValueError("wrong experiment station")
    with ExitStack() as cleanup:
        def new_engine(ledger, key):
            engine = DurableTimedEngine(ledger, key)
            cleanup.callback(engine.close)
            if engine.writer.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                raise ValueError("durable writer requires WAL")
            return engine

        with patch.object(hour, "TimedEngine", new_engine):
            return _FULL_BLOCK(start, stop)


def source_pins():
    sources = _SOURCE_PINS()
    here = Path(__file__).resolve().parent
    for name in ("sqlite_pisarz_trwaly.py", "kampania_godzinna_wal.py"):
        sources["transakcje/" + name] = hashlib.sha256((here/name).read_bytes()).hexdigest()
    return sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--clock", required=True, type=Path)
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--workers", type=int, required=True)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--offset", type=int, required=True)
    parser.add_argument("--limit", type=int, required=True)
    args = parser.parse_args()
    if sys.platform != "win32" or platform.node().upper() != "MOON" or args.directory.resolve().drive.upper() != "E:":
        raise ValueError("dedicated physical volume E on Moon required")
    args.station = _STATION
    # Only the private coordinator process sees these changes. All schema creation,
    # dispatch, timing, persistence, and deadline accounting remain in hour.run.
    with patch.object(hour.k, "source_pins", source_pins), patch.object(hour, "execute_block", execute_block):
        return hour.run(args.directory.resolve(), args)


if __name__ == "__main__":
    sys.exit(main())
