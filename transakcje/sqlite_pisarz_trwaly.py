"""One durable, process-local ledger-writer handle per isolated experiment block."""
from contextlib import contextmanager

from .engine import Engine


class SingleWriterEngine(Engine):
    """Single thread, one ledger, dedicated writer handle, one native commit per stage."""
    def __init__(self, path, key):
        super().__init__(path, key)
        self.writer = self._connect()
        if self.writer.execute("PRAGMA synchronous").fetchone()[0] != 2:
            self.writer.close()
            raise RuntimeError("expected native synchronous FULL")

    @contextmanager
    def _write(self):
        con = self.writer
        if con.in_transaction:
            raise RuntimeError("writer handle already in a transaction")
        with con:
            con.execute("BEGIN IMMEDIATE")
            yield con

    def close(self):
        if self.writer.in_transaction:
            self.writer.rollback()
            self.writer.close()
            raise RuntimeError("writer leaked transaction")
        self.writer.close()
