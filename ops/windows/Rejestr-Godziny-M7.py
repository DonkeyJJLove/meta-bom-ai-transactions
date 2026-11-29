"""Sample committed blocks, disk space, memory and Windows CPU load during a fixed test."""
from contextlib import closing
import ctypes
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import time
from ctypes import wintypes


class Memory(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD),("load", wintypes.DWORD)] + [
        (n, ctypes.c_ulonglong) for n in ("total", "free", "swap_total", "swap_free", "virt_total", "virt_free","extended")]


def resources():
    memory=Memory()
    memory.length=ctypes.sizeof(memory)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
        raise ctypes.WinError()
    idle,kernel,user=(wintypes.FILETIME() for _ in range(3))
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle),ctypes.byref(kernel),ctypes.byref(user)):
        raise ctypes.WinError()
    ticks = [(x.dwHighDateTime << 32) + x.dwLowDateTime for x in (idle,kernel,user)]
    return memory.free, ticks


def read_run(folder):
    path=folder/"journal.sqlite"
    blob=(folder/"manifest.json").read_bytes()
    spec=json.loads(blob)
    if spec.get("schema")!="full-m7-hour/1":
        return None
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        rows=db.execute("SELECT d.status,count(*),sum(coalesce(x.stop-x.start,0)) FROM dispatch d LEFT JOIN done x USING(start) GROUP BY d.status").fetchall()
        n=db.execute("SELECT count(*) FROM failures").fetchone()[0]
    return dict(manifest=hashlib.sha256(blob).hexdigest(),station=spec["station"],workers=spec["workers"],
                start=spec["offset"],counts=rows,failures=n,finished=(folder/"finish.json").exists())


def observe(root):
    clk=json.loads((root/"clock.json").read_bytes())
    deadline=datetime.fromisoformat(clk["deadline_utc"]).timestamp()
    history=root/"stan-minutowy.jsonl"
    previous=None
    with history.open("a",encoding="utf8") as f:
        while True:
            ts=time.time()
            free,ticks=resources()
            cpu=None
            if previous:
                idle,kernel,user=[a-b for a,b in zip(ticks,previous)]
                if kernel+user>0:cpu=100*(1-idle/(kernel+user))
            previous=ticks
            report=dict(utc=datetime.now(timezone.utc).isoformat(),free_ram_bytes=free,free_disk_bytes=shutil.disk_usage(root).free,
                        cpu_percent_last_interval=cpu,station={})
            for folder in sorted(root.glob("run-m7-*")):
                if (folder/"journal.sqlite").is_file() and (folder/"manifest.json").is_file():
                    try:state=read_run(folder)
                    except sqlite3.Error as err:
                        report["station"][folder.name]={"unavailable":str(err)}
                        continue
                    if state:report["station"][folder.name]=state
            f.write(json.dumps(report)+"\n");f.flush()
            if ts>=deadline+30:
                return
            time.sleep(min(60,max(1,deadline+30-time.time())))

if __name__=="__main__":
    observe(Path(sys.argv[1]).resolve(strict=True))
