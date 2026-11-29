"""Operate the dedicated Windows campaign-v2 installation and its 12 GiB disk floor."""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time

FLOOR = 12 * 1024 ** 3
SEED = 'moon-paired-million-2026-v2'


def wall():
    return datetime.now(timezone.utc).isoformat()


def phase(directory):
    uri = (directory / 'progress.sqlite').resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db:
        return db.execute('SELECT state,changed FROM run_state WHERE id=1').fetchone()


def emit(action, **details):
    print(json.dumps(dict(utc=wall(), action=action, **details)), flush=True)


@contextmanager
def control_lock(path):
    import msvcrt
    with path.open('a+b') as f:
        if not f.seek(0, 2):
            f.write(b'0'); f.flush()
        for _ in range(120):
            f.seek(0)
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                time.sleep(0.5)
        else:
            raise TimeoutError('previous control operation is still in progress')
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def launch(lab, out, manual):
    from transakcje import million_passive as engine
    with control_lock(lab / 'campaign-v2.control.lock'):
        state, stamp = phase(out)
        hold = lab / 'campaign-v2.manual-stop'
        if not manual and (state != 'disk_floor' or hold.exists() or (out/'STOP').exists()):
            return False
        if state == 'complete':
            return False
        with closing(engine.readonly(out)) as db:
            engine.pin_guard.require_resume(db, engine.MODELS)
        if shutil.disk_usage(out).free < FLOOR:
            emit('waiting_for_disk', floor_bytes=FLOOR)
            return False
        if manual:
            hold.unlink(missing_ok=True)
        tag = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        with (lab / ('campaign-v2-resume-'+tag+'.log')).open('xb') as log:
            child = subprocess.Popen([sys.executable,'-B','-m','transakcje.million_passive','run',
                '--out',str(out),'--cases','1000000','--block-size','210','--seed',SEED,
                '--min-free-gib','12','--resume'],cwd=lab/'operacje/project',stdin=subprocess.DEVNULL,
                stdout=log,stderr=subprocess.STDOUT,close_fds=True,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        # Stop takes this same lock. Hand it over after the runner has consumed
        # the prior STOP marker and entered a new session, or the process exits.
        while child.poll() is None and phase(out) == (state, stamp):
            time.sleep(0.25)
        code = child.poll()
        if code is not None and code != 0:
            raise RuntimeError('resume worker exited; see '+log.name)
        emit('resumed', pid=child.pid, automatic=not manual)
        return True


def watch(lab, out):
    from transakcje import large_model_eval
    unique = lab/'campaign-v2.watcher'
    unique.mkdir(exist_ok=True)
    with large_model_eval.lock_run(unique):
        emit('watching', interval_s=60, adequate_observations_required=2, floor_bytes=FLOOR)
        adequate = 0
        last_state = None
        while True:
            state, _ = phase(out)
            if state == 'complete':
                emit('complete');return
            held = (lab/'campaign-v2.manual-stop').exists() or (out/'STOP').exists()
            free = shutil.disk_usage(out).free
            eligible = state == 'disk_floor' and not held and free >= FLOOR
            adequate = adequate + 1 if eligible else 0
            marker = (state, held, free >= FLOOR)
            if marker != last_state:
                emit('observed', state=state, manual_hold=held, free_bytes=free)
                last_state = marker
            if adequate >= 2:
                # Identity or journal errors end the watcher. An operator can then
                # examine the evidence without duplicate submissions or retry loops.
                launch(lab, out, manual=False)
                adequate = 0
            time.sleep(60)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('watch','detach','resume','stop'))
    parser.add_argument('--lab',type=Path,default=Path(__file__).resolve().parent)
    args=parser.parse_args();lab=args.lab.resolve();out=lab/'campaign-v2'
    sys.path.insert(0,str(lab/'operacje/project'))
    if args.action=='detach':
        tag = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        with (lab/('watch-'+tag+'.out.log')).open('xb') as log, (lab/('watch-'+tag+'.err.log')).open('xb') as err:
            child = subprocess.Popen([sys.executable,'-B',str(Path(__file__).resolve()),'watch','--lab',str(lab)],
                cwd=lab,stdout=log,stderr=err,stdin=subprocess.DEVNULL,close_fds=True,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        emit('watcher_launched', pid=child.pid)
    elif args.action=='watch':
        watch(lab,out)
    elif args.action=='stop':
        with control_lock(lab/'campaign-v2.control.lock'):
            (lab/'campaign-v2.manual-stop').touch()
            (out/'STOP').touch()
            emit('stop_requested')
    else:
        launch(lab,out,manual=True)


if __name__=='__main__':
    main()
