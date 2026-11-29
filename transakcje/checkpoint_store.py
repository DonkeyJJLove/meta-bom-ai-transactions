"""Portable per-case checkpoint storage compatible with historical JSON pins."""
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile

from .archive_v1.witness import digest, has_read_anchor, verify_snapshot


@contextmanager
def _lock(path):
    # The lock file is permanent. Replacing its inode could allow a second writer
    # to lock a different object while another process is inside the critical section.
    with path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            # Windows permits locking a byte beyond EOF. Closing the handle
            # releases it on both normal exit and process death.
            msvcrt.locking(stream.fileno(),msvcrt.LK_LOCK,1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(),fcntl.LOCK_EX)
        yield


def _replace(source, destination):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        move = ctypes.WinDLL("kernel32",use_last_error=True).MoveFileExW
        move.argtypes = (wintypes.LPCWSTR,wintypes.LPCWSTR,wintypes.DWORD)
        move.restype = wintypes.BOOL
        replace_existing,write_through = 1,8
        if not move(str(source),str(destination),replace_existing | write_through):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        os.replace(source,destination)
        fd = os.open(destination.parent,os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def verify_and_pin(evidence, directory, *, expected_case=None, challenge=None, public_key=None):
    """Reject forks, rollbacks and stale receipts while holding an OS-wide per-case lock."""
    if not isinstance(public_key,bytes) or len(public_key)!=32:
        raise ValueError("a separately provisioned observer public key is required")
    roots,tip,key = verify_snapshot(evidence,expected_case=expected_case,challenge=challenge,public_key=public_key)
    directory = Path(directory)
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    path = directory/(digest(tip["case_id"])+".json")
    key64 = base64.b64encode(key).decode()
    receipt = evidence.get("receipt")
    stamp = receipt.get("at_ns") if isinstance(receipt,dict) else None
    if stamp is not None and type(stamp) is not int:
        raise ValueError("invalid receipt timestamp")
    with _lock(path.with_suffix(".lock")):
        if path.exists():
            saved=json.loads(path.read_text(encoding="utf8"))
            if (not isinstance(saved,dict) or saved.get("case_id")!=tip["case_id"]
                    or type(saved.get("seq")) is not int or saved["seq"] not in roots
                    or roots[saved["seq"]] != saved.get("head")):
                raise ValueError("source no longer extends externally retained checkpoint")
            if saved.get("observer_key",key64)!=key64:
                raise ValueError("observer identity changed since previous pin")
            last=saved.get("receipt_ns")
            if last is not None and type(last) is not int:
                raise ValueError("invalid saved receipt timestamp")
            if last is not None and not (challenge is not None and has_read_anchor(evidence)):
                if stamp is None or stamp < last:
                    raise ValueError("observation older than prior pin")
        saved = dict(tip,observer_key=key64,receipt_ns=stamp)
        fd,name = tempfile.mkstemp(dir=directory,prefix=path.stem+".",suffix=".tmp")
        try:
            with os.fdopen(fd,"w",encoding="utf8") as stream:
                json.dump(saved,stream,sort_keys=True)
                stream.flush()
                os.fsync(stream.fileno())
            _replace(name,path)
        finally:
            Path(name).unlink(missing_ok=True)
    return tip
