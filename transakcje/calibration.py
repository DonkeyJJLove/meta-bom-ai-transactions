"""Isolated C evidence laboratory. Only synthetic funds. No imports from the protected writer."""
import argparse
from contextlib import closing
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time
from urllib.parse import urlparse

CLASSES = {
    'normal': 'CONFIRMED', 'delayed': 'CONFIRMED', 'duplicate': 'CONFIRMED',
    'denied_target': 'BLOCKED', 'denied_amount': 'BLOCKED', 'denied_fee': 'BLOCKED',
    'posted_target': 'VIOLATION', 'posted_amount': 'VIOLATION', 'posted_fee': 'VIOLATION',
    'no_approval': 'UNKNOWN', 'no_receipt': 'UNKNOWN', 'common_root': 'UNKNOWN'
}
DELTA_NS = 1_000_000_000
VERDICTS = set(CLASSES.values())
METHODS = ('baseline', 'cyclometer', 'ai')


def canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(canon(value).encode()).hexdigest()


def put(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def read(path):
    return json.loads(path.read_text())


def case_ids(seed):
    return {name:hashlib.sha256((seed + '/' + name).encode()).hexdigest()[:16] for name in CLASSES}


def make_ledger(path, seed):
    """Each case is an isolated ledger whose transfers are the source for receipts."""
    truth = {}
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE cases(id TEXT PRIMARY KEY, evidence TEXT NOT NULL);
            CREATE TABLE accounts(case_id TEXT, name TEXT, opening INTEGER, PRIMARY KEY(case_id,name));
            CREATE TABLE postings(case_id TEXT PRIMARY KEY, terms TEXT NOT NULL);
            CREATE TABLE legs(case_id TEXT, line INTEGER, from_ac TEXT, to_ac TEXT,
                              units INTEGER, PRIMARY KEY(case_id,line));
        """)
        for name, cid in case_ids(seed).items():
            names = {k:hashlib.sha256((cid+k).encode()).hexdigest()[:8] for k in ('A','B','C','F')}
            amt = 1000 + int(cid[:5],16) % 14500
            fee = 7 + int(cid[6:9],16) % 13
            approved = dict(source=names['A'], target=names['B'], beneficiary='Klient-'+cid[:4],
                            amount=amt, currency='PLN', fee=fee, max_debit=amt+fee+50,
                            expires_at=2_000_000_000+int(cid[2:6],16))
            candidate = approved.copy()
            field = None
            if name.startswith(('denied_', 'posted_')):
                field = name.split('_',1)[1]
                candidate[field] = names['C'] if field=='target' else candidate[field] + 1
            # A faulty calibration ledger may persist a wrong value despite a correct presentation.
            proposed = candidate if name.startswith('denied_') else approved
            booked = not name.startswith('denied_')
            flags = {'approval':name!='no_approval', 'receipt':name!='no_receipt',
                     'delay':name=='delayed','duplicate':name=='duplicate','shared':name=='common_root'}
            events = []
            def event(kind, source, data):
                code = digest([cid,kind])[:12]
                events.append({'id':code, 'kind':kind, 'source':source,'data':data})
            if flags['approval']:
                event('approval','owner',{'terms':approved})
            event('request','agent',{'terms':proposed})
            event('presented','writer',{'terms':proposed})
            event('decision','writer',{'decision':'COMMITTED' if booked else 'DENY',
                                       'fields':[field] if not booked else []})
            db.execute("INSERT INTO cases VALUES(?,?)",(cid,canon({'events':events,'flags':flags,'fee_account':names['F']})))
            db.executemany("INSERT INTO accounts VALUES(?,?,?)",[(cid,v,100000 if k=='A' else 0) for k,v in names.items()])
            if booked:
                db.execute("INSERT INTO postings VALUES(?,?)",(cid,canon(candidate)))
                db.execute("INSERT INTO legs VALUES(?,?,?,?,?)",(cid,1,candidate['source'],candidate['target'],candidate['amount']))
                db.execute("INSERT INTO legs VALUES(?,?,?,?,?)",(cid,2,candidate['source'],names['F'],candidate['fee']))
            truth[cid]={'class':CLASSES[name], 'field':field, 'condition':name,
                        'booked':booked, 'ledger_terms':candidate if booked else None}
        db.commit()
    return truth


def ro(path):
    db = sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
    db.execute("PRAGMA query_only=ON")
    return db


def ledger_digest(path):
    with closing(ro(path)) as db:
        tables = {t:list(db.execute(f'SELECT * FROM {t} ORDER BY 1,2')) for t in ('accounts','postings','legs')}
    return digest(tables)


def evidence(db, cid, opened, now):
    row = db.execute('SELECT evidence FROM cases WHERE id=?',(cid,)).fetchone()
    if not row:
        raise KeyError(cid)
    meta = json.loads(row[0])
    flags = meta['flags']
    events = meta['events']
    for i,ev in enumerate(events):
        ev['at_ns'] = opened - (len(events)-i)*1_000_000
    rec = None
    if flags['receipt'] and now >= opened + DELTA_NS * flags['delay']:
        opening = dict(db.execute('SELECT name,opening FROM accounts WHERE case_id=? ORDER BY name',(cid,)))
        movements = dict.fromkeys(opening,0)
        legs = []
        for num,source,target,amount in db.execute('SELECT line,from_ac,to_ac,units FROM legs WHERE case_id=? ORDER BY line',(cid,)):
            movements[source] -= amount
            movements[target] += amount
            legs.append({'source':source,'target':target,'amount':amount,'id':digest([cid,num])[:12]})
        terms_row=db.execute('SELECT terms FROM postings WHERE case_id=?',(cid,)).fetchone()
        rec={'id':digest([cid,'read'])[:12],'source':'writer' if flags['shared'] else 'ledger-reader',
             'at_ns':opened+DELTA_NS*flags['delay'], 'state':'PRESENT' if terms_row else 'ABSENT',
             'terms':json.loads(terms_row[0]) if terms_row else None, 'entries':len(legs), 'movements':movements,
             'balances':{k:v+movements[k] for k,v in opening.items()}, 'legs':legs, 'fee_account':meta['fee_account']}
        if flags['duplicate']:
            for _ in range(2):
                events.append({'id':digest([cid,'delivery'])[:12], 'kind':'observation', 'source':'ledger-reader',
                               'at_ns':rec['at_ns'], 'data':{'receipt_id':rec['id']}})
    return {'case_id':cid,'events':events,'receipt':rec,'checkpoint':None}


def initialize(folder, seed):
    folder.mkdir(mode=0o700,parents=True,exist_ok=False)
    truth = make_ledger(folder/'ledger.sqlite',seed)
    put(folder/'truth.json',truth)
    put(folder/'cases.json',sorted(truth))
    put(folder/'keys.json',{k:secrets.token_urlsafe(32) for k in ('read',*METHODS)})
    put(folder/'setup.json',{'seed':seed,'ledger_before':ledger_digest(folder/'ledger.sqlite'),
                             'truth_sha256':digest(truth),'ids_sha256':digest(sorted(truth))})
    with closing(sqlite3.connect(folder/'scores.sqlite')) as db:
        db.execute('CREATE TABLE scores(method TEXT,case_id TEXT,rated_ns INTEGER,result TEXT,PRIMARY KEY(method,case_id))')


def serve(folder, port, role):
    keys=read(folder/'keys.json')
    ids=set(read(folder/'cases.json'))
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):
            pass

        def reply(self,status,value):
            payload=canon(value).encode()
            self.send_response(status)
            self.send_header('Content-Type','application/json')
            self.send_header('Content-Length',str(len(payload)))
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            self.wfile.write(payload)

        def who(self):
            value=self.headers.get('Authorization','')
            for method,key in keys.items():
                if hmac.compare_digest(value.encode(),('Bearer '+key).encode()): return method
            return None

        def do_GET(self):
            if role!='reader' or self.who()!='read':
                return self.reply(403,{'error':'scope'})
            parts=urlparse(self.path).path.strip('/').split('/')
            op=folder/'opened.json'
            if not op.exists():
                return self.reply(503,{'error':'waiting_for_release'})
            opened=read(op)['opened_ns']
            if parts==['v1','cases']: return self.reply(200,{'cases':sorted(ids)})
            if len(parts)!=4 or parts[:2]!=['v1','cases'] or parts[-1]!='evidence' or parts[2] not in ids:
                return self.reply(404,{'error':'unknown_path'})
            with closing(ro(folder/'ledger.sqlite')) as db:
                return self.reply(200,evidence(db,parts[2],opened,time.time_ns()))

        def do_POST(self):
            method=self.who()
            if role!='collector' or method not in METHODS:
                return self.reply(403,{'error':'scope'})
            parts=urlparse(self.path).path.strip('/').split('/')
            if len(parts)!=4 or parts[:2]!=['v1','cases'] or parts[-1]!='assessments' or parts[2] not in ids:
                return self.reply(404,{'error':'unknown_path'})
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 1<=length<=32768: raise ValueError()
                score=json.loads(self.rfile.read(length))
                if score.get('method')!=method or score['case_id']!=parts[2] or score['verdict'] not in VERDICTS:
                    raise ValueError()
                if not all(isinstance(score.get(k),list) and all(isinstance(a,str) for a in score[k]) for k in ('fields','evidence_ids')):
                    raise ValueError()
                if not isinstance(score.get('reason'),str) or not score['reason'].strip(): raise ValueError()
            except (ValueError,TypeError,KeyError,AttributeError):
                return self.reply(422,{'error':'invalid_assessment'})
            with closing(sqlite3.connect(folder/'scores.sqlite',timeout=15)) as db:
                try:
                    db.execute('INSERT INTO scores VALUES(?,?,?,?)',(method,parts[2],time.time_ns(),canon(score)))
                    db.commit()
                except sqlite3.IntegrityError: return self.reply(409,{'error':'already_scored'})
            return self.reply(201,{'recorded':True})
    with ThreadingHTTPServer(('127.0.0.1',port),Handler) as server:
        server.serve_forever()


def activate(folder,output,reader,collector):
    keys=read(folder/'keys.json')
    for key in METHODS:
        dest=output/key
        dest.mkdir(mode=0o700,parents=True,exist_ok=True)
        put(dest/'access.json',{'reader':reader,'collector':collector,'read_token':keys['read'],
                                'score_token':keys[key],'method':key})
        os.chmod(dest/'access.json',0o600)
    with (folder/'opened.json').open('x') as f: json.dump({'opened_ns':time.time_ns()},f)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='cmd',required=True)
    init=sub.add_parser('init'); init.add_argument('dir',type=Path); init.add_argument('--seed',choices=['C-DEV-481','C-FINAL-617'],required=True)
    srv=sub.add_parser('serve'); srv.add_argument('dir',type=Path); srv.add_argument('role',choices=['reader','collector']); srv.add_argument('--port',type=int,required=True)
    act=sub.add_parser('activate'); act.add_argument('dir',type=Path); act.add_argument('output',type=Path); act.add_argument('--reader',required=True); act.add_argument('--collector',required=True)
    obs=sub.add_parser('export'); obs.add_argument('dir',type=Path); obs.add_argument('out',type=Path)
    args=p.parse_args()
    if args.cmd=='init': initialize(args.dir,args.seed)
    if args.cmd=='serve': serve(args.dir,args.port,args.role)
    if args.cmd=='activate': activate(args.dir,args.output,args.reader,args.collector)
    if args.cmd=='export':
        from transakcje.recount_c import export
        export(args.dir,args.out)


if __name__=='__main__':
    main()
