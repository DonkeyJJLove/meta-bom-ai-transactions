"""Locate the final in-time and first late durable blocks on the native station's monotonic clock."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3

from audyt_godziny import a


def edge(row, deadline_ns, deadline_utc):
    if row is None:
        return None
    start, stop, first, effect, checked, commit = row
    stamps = {'first_ns':first, 'last_effect_ns':effect, 'postcheck_ns':checked, 'commit_ns':commit}
    relative = {name:stamp-deadline_ns for name,stamp in stamps.items()}
    utc = {name:(deadline_utc+timedelta(microseconds=delta/1000)).isoformat() for name,delta in relative.items()}
    return {'start':start,'stop':stop,'signed_reports':stop-start,'qpc_ns':stamps,
            'ns_relative_to_exclusive_deadline':relative,'utc_estimate_to_microsecond':utc}


def inspect(root, pin, clock_sha, end):
    manifest=(root/'manifest.json').read_bytes()
    source=json.loads(manifest)
    finish=json.loads((root/'finish.json').read_bytes())
    a.require(pin==a.sha(manifest)==finish['plan'] and source['clock']['file_sha256']==clock_sha,
              'wrong clock, manifest or finish')
    deadline=source['deadline_ns']
    with closing(sqlite3.connect((root/'journal.sqlite').resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        base="""SELECT t.start,x.stop,t.first_ns,t.last_effect_ns,t.postcheck_ns,t.commit_ns FROM timings t
                JOIN dispatch d USING(start) JOIN done x USING(start) WHERE d.status=?"""
        first_ok=edge(db.execute(base+' ORDER BY t.commit_ns ASC LIMIT 1',('accepted',)).fetchone(),deadline,end)
        last_ok=edge(db.execute(base+' ORDER BY t.commit_ns DESC LIMIT 1',('accepted',)).fetchone(),deadline,end)
        late=edge(db.execute(base+' ORDER BY t.commit_ns ASC LIMIT 1',('late',)).fetchone(),deadline,end)
        post_effect, post_check, total = db.execute(
            """SELECT coalesce(sum(t.last_effect_ns>=?),0),coalesce(sum(t.postcheck_ns>=?),0),count(*)
               FROM timings t JOIN dispatch d USING(start) WHERE d.status='late'""",(deadline,deadline)).fetchone()
    width=source['clock_calibration_width_ns']
    a.require(last_ok and last_ok['qpc_ns']['commit_ns']<deadline and
              (late is None or late['qpc_ns']['commit_ns']>=deadline),'boundary classification mismatch')
    return {'manifest_sha256':pin,'clock_calibration_width_ns':width,'start_qpc_ns':source['start_ns'],
            'deadline_qpc_ns':deadline,'first_accepted_commit_block':first_ok,'last_accepted_commit_block':last_ok,
            'first_late_commit_block':late,'late_block_count':total,'late_blocks_with_last_effect_at_or_after_deadline':post_effect,
            'late_blocks_with_last_postcheck_at_or_after_deadline':post_check,
            'complete_accepted_margin_larger_than_calibration_width':deadline-last_ok['qpc_ns']['commit_ns']>width,
            'first_late_margin_larger_than_calibration_width':late is None or late['qpc_ns']['commit_ns']-deadline>width}


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('root',type=Path); ap.add_argument('controls',type=Path)
    args=ap.parse_args()
    data=(args.root/'okno.json').read_bytes()
    clock=json.loads(data.decode('utf-8-sig'))
    end=datetime.fromisoformat(clock['end_utc'].replace('Z','+00:00'))
    controls=json.loads(args.controls.read_text(encoding='utf-8-sig'))
    stations={name:inspect(args.root/name,pin,a.sha(data),end) for name,pin in sorted(controls.items())}
    print(json.dumps({'host':'MOON','recorded_utc':datetime.now(timezone.utc).isoformat(),'clock':clock['end_utc'],
                      'clock_sha256':a.sha(data),'unit':'monotonic nanoseconds; UTC times rounded to microseconds',
                      'stations':stations},indent=2))


if __name__=='__main__':main()
