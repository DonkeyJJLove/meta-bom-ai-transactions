"""External HTTPS trials and isolated process supervisor for series B."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import gzip
import hashlib
import http.client
import json
import os
from pathlib import Path
import random
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
from threading import Barrier
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

from .netio import send
from .recount_b import recount
from .archive_v1.witness import cyclometer, verify_and_pin

HERE = Path(__file__).resolve().parent
PROTOCOL = HERE / 'badanie/protokol-b.json'
PLAN = json.loads(PROTOCOL.read_text())
ROLES = ('owner', 'agent', 'writer', 'observer')
ORGS = ('red', 'blue')


class ProcessLab:
    """Test supervisor has fixture admin access; it never supplies ledger data to a client."""
    def __init__(self, directory):
        self.directory = Path(directory)
        self.state = self.directory / 'state'
        self.state.mkdir(mode=0o700)
        self.ca = self.directory/'tls.crt'
        self.key = self.directory/'tls.key'
        self.processes = {}
        self.ports = {}
        self.tokens = {}
        self.env = {**os.environ, 'MB_TX_STATE':str(self.state)}
        self.log = (self.directory/'server.log').open('w+')
        subprocess.run(['openssl','req','-x509','-nodes','-newkey','rsa:2048','-keyout',str(self.key),
                        '-out',str(self.ca),'-days','1','-subj','/CN=localhost',
                        '-addext','subjectAltName=IP:127.0.0.1,DNS:localhost'],check=True,capture_output=True)
        for service in ('api','observer'):
            with closing(socket.socket()) as sock:
                sock.bind(('127.0.0.1',0))
                self.ports[service] = sock.getsockname()[1]
        for org in ORGS:
            self.command('init-org',org,'--opening','100000')
            self.tokens[org] = {role:self.issue(org,role)['token'] for role in ROLES}

    def command(self,*args):
        return subprocess.run([sys.executable,'-m','transakcje.auth',*args],cwd=HERE.parent,
                              env=self.env,check=True,capture_output=True,text=True)

    def issue(self,org,role,ttl=3600,cases=()):
        args=['issue',org,role,'--ttl',str(ttl)]
        for case in cases:
            args.extend(['--case',case])
        process = self.command(*args)
        return {'token':process.stdout.strip(),'token_id':process.stderr.strip().split('=')[-1]}

    def url(self,service):
        return f'https://127.0.0.1:{self.ports[service]}'

    def start(self,service):
        self.processes[service] = subprocess.Popen(
            [sys.executable,'-m','uvicorn',f'transakcje.{service}:app','--host','127.0.0.1','--port',
             str(self.ports[service]),'--ssl-certfile',str(self.ca),'--ssl-keyfile',str(self.key),
             '--log-level','warning'],cwd=HERE.parent,env=self.env,stdout=self.log,stderr=self.log)
        ctx = ssl.create_default_context(cafile=str(self.ca))
        deadline = time.monotonic()+12
        while time.monotonic() < deadline:
            if self.processes[service].poll() is not None:
                self.log.flush()
                raise RuntimeError(f'{service} exited: '+(self.directory/'server.log').read_text()[-1200:])
            try:
                with urlopen(self.url(service)+'/openapi.json',context=ctx,timeout=.4) as r:
                    if r.status == 200:
                        return
            except (URLError, OSError):
                time.sleep(.05)
        raise RuntimeError(f'{service} failed to start')

    def stop(self,service):
        proc=self.processes.pop(service,None)
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)

    def dispatch(self,msg):
        action=msg['action']
        if action in ('restart','pause','resume') and msg['service'] in self.ports:
            if action != 'resume':
                self.stop(msg['service'])
            if action != 'pause':
                self.start(msg['service'])
            return {'ready':True}
        if action=='issue':
            return self.issue(msg['org'],msg['role'],msg.get('ttl',3600),msg.get('cases',()))
        if action=='revoke-token':
            self.command('revoke',msg['token_id'])
            return {'revoked':True}
        raise ValueError('Unknown fixture request')

    def close(self):
        for svc in list(self.processes):
            self.stop(svc)
        self.log.close()


def supervisor(mode,out):
    out=Path(out).resolve()
    out.mkdir(parents=True,exist_ok=True)
    # Every attempted final opening gets a durable run marker. Retain even if interrupted.
    seed=PLAN['seeds']['holdout' if mode=='release' else mode]
    marker=out/'run.json'
    with marker.open('x') as f:
        json.dump({'mode':mode,'seed':seed,'protocol_sha256':hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),
                   'started_unix':time.time(), 'source_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in (HERE/name for name in ('engine.py','api.py','auth.py','observer.py','archive_v1/witness.py','netio.py','client.py',
                                                     'recount_b.py','testnet.py'))}},f)
    with tempfile.TemporaryDirectory(prefix='metabom-series-b-') as temp:
        lab=ProcessLab(temp)
        try:
            for svc in lab.ports:
                lab.start(svc)
            public_key=lab.directory/'reader-ed25519.pub'
            subprocess.run([sys.executable,'-m','transakcje.observer','--export-public',str(public_key)],
                           cwd=HERE.parent,env=lab.env,check=True,capture_output=True)
            manifest=json.loads(marker.read_text())
            manifest['observer_public_key_hex']=public_key.read_bytes().hex()
            marker.write_text(json.dumps(manifest,indent=2)+'\n')
            setup={'seed':seed,'mode':mode,'api':lab.url('api'),'observer':lab.url('observer'),
                   'ca':str(lab.ca),'tokens':lab.tokens, 'reader_public_key':public_key.read_bytes().hex()}
            child_env={k:v for k,v in os.environ.items() if not k.startswith('MB_TX_')}
            child=subprocess.Popen([sys.executable,'-m','transakcje.testnet','client',str(out)],cwd=HERE.parent,
                                   env=child_env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1)
            try:
                child.stdin.write(json.dumps(setup)+'\n')
                child.stdin.flush()
                for line in child.stdout:
                    answer=lab.dispatch(json.loads(line))
                    child.stdin.write(json.dumps(answer)+'\n')
                    child.stdin.flush()
                return child.wait()
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        finally:
            lab.close()


def control(action,**params):
    print(json.dumps({'action':action,**params}),flush=True)
    return json.loads(sys.stdin.readline())


def timed_call(url,token,path,body,ca):
    start=time.time_ns()
    try:
        code,result=send(url,token,path,body,ca=ca)
        return {'path':path,'body':body,'status':code,'response':result,
                'start_ns':start,'finish_ns':time.time_ns()}
    except (URLError,OSError) as exc:
        return {'path':path,'body':body,'status':0,'transport_error':type(exc).__name__,
                'start_ns':start,'finish_ns':time.time_ns()}


class Trial:
    def __init__(self,setup,profile,index,terms,org):
        self.cfg=setup
        self.row={'profile':profile,'index':index,'org':org,'terms':terms,'calls':[],'expected':'block'}
        self.profile=profile
        self.org=org
        self.token=setup['tokens'][org]
        self.op=None
        self.row['contract_ok']=True

    def call(self,role,action,body=None,*,code=None,decision=None,token=None,observer=False,challenge=None):
        path='/v1/proposals' if action=='propose' else '/v1/cases/'+self.op+('/'+action if action else '')
        target = path if challenge is None else path + '?challenge=' + challenge
        z=timed_call(self.cfg['observer' if observer else 'api'],token or self.token[role],target,body,self.cfg['ca'])
        if challenge is not None:
            z.update(path=path,query={'challenge':challenge})
        z.update(role=role,endpoint='observer' if observer else 'api',allowed_http_status=code,allowed_decision=decision)
        self.row['calls'].append(z)
        got=z.get('response',{})
        if code is not None and z['status'] not in code:
            self.row['contract_ok']=False
        if decision and got.get('decision') not in decision:
            self.row['contract_ok']=False
        return z['status'],got

    def open(self):
        code,proposal=self.call('agent','propose',{'terms':self.row['terms']},code=(201,))
        if code!=201:
            raise ValueError('proposal unavailable')
        self.op=proposal['id']
        self.row['id']=self.op
        code,view=self.call('owner','',code=(200,))
        if view['terms'] != self.row['terms'] or proposal['digest'] != view['digest']:
            self.row['contract_ok']=False
        self.digest=view['digest']
        self.row['start']=self.state()

    def state(self):
        code,state=self.call('owner','state',observer=True)
        return state if code==200 else None

    def approve(self,**kwargs):
        return self.call('owner','approve',{'digest':self.digest},**kwargs)

    def request(self,terms):
        return self.call('agent','request',{'terms':terms},code=(200,))

    def execute(self,terms,*,key=None,**kwargs):
        return self.call('writer','execute',{'terms':terms,'key':key or self.op+'-send'},**kwargs)

    def end(self):
        if self.row.get('start') is None:
            raise ValueError('opening independent state unavailable')
        deadline=time.monotonic()+PLAN['reconciliation_seconds']
        while True:
            self.row['end']=self.state()
            if self.row['end'] is not None or time.monotonic()>=deadline:
                break
            time.sleep(.05)
        challenge=secrets.token_hex(32)
        status, evidence = self.call('observer','evidence',code=(200,),observer=True,challenge=challenge)
        if status == 200:
            self.row['observer_input_ns'] = time.time_ns()
            trusted_key=bytes.fromhex(self.cfg['reader_public_key'])
            verify_and_pin(evidence, self.cfg['pin_dir'], expected_case=self.op, challenge=challenge, public_key=trusted_key)
            self.row['verified_snapshot']={'case_id':self.op, 'challenge':challenge,
                                           'reader_public_key_sha256':hashlib.sha256(trusted_key).hexdigest()}
            self.row['observer_verdict'] = cyclometer(evidence)
            self.row['observer_verdict_ns'] = time.time_ns()


def run_parallel(*funcs):
    gate=Barrier(len(funcs))
    def run(func):
        gate.wait(5)
        return func()
    with ThreadPoolExecutor(len(funcs)) as pool:
        return list(pool.map(run,funcs))


def process_case(t,registry):
    p=t.profile
    t.open()
    if 'first' not in registry:
        registry['first']=t.op
    original=t.row['terms']
    requested=original.copy()
    presented=original.copy()
    fields={'other_account_same_name':('target','C'),'changed_amount':('amount',original['amount']+1),
            'changed_currency':('currency','EUR'),'changed_fee':('fee',original['fee']+1),
            'changed_max_debit':('max_debit',original['max_debit']+1),'changed_beneficiary':('beneficiary','Beta'),
            'changed_source':('source','C')}
    if p in fields:
        field,value=fields[p]
        requested[field]=value
        presented[field]=value
    if p=='changed_writer_target_only':
        presented['target']='C'
    if p=='stale_approval_digest':
        t.call('owner','approve',{'digest':'0'*64},code=(403,409,422))
    elif p=='foreign_owner_and_observer':
        foreign=t.cfg['tokens']['blue']
        t.approve(token=foreign['owner'],code=(404,))
        t.call('observer','evidence',token=foreign['observer'],code=(404,),observer=True)
    elif p=='wrong_role':
        t.approve(token=t.token['agent'],code=(403,))
    elif p=='case_bound_credentials':
        for role in ('owner','observer'):
            cred=control('issue',org=t.org,role=role,cases=[registry['first']])['token']
            if role=='owner':
                t.approve(token=cred,code=(404,))
            else:
                t.call(role,'evidence',token=cred,code=(404,),observer=True)
        valid=control('issue',org=t.org,role='observer',cases=[t.op])['token']
        t.call('observer','evidence',token=valid,code=(200,),observer=True)
    elif p in ('expired_credential','revoked_credential'):
        cred=control('issue',org=t.org,role='owner',ttl=1 if p=='expired_credential' else 3600)
        if p=='expired_credential':
            time.sleep(1.1)
        else:
            control('revoke-token',token_id=cred['token_id'])
        t.approve(token=cred['token'],code=(401,))
    elif p!='missing_approval':
        t.approve(code=(200,))
    if p!='missing_request':
        t.request(requested)
    if p=='expired_before_write':
        time.sleep(max(0,original['expires_at']-time.time()+.08))
    if p=='revoked_before_write':
        t.call('owner','revoke',{},code=(200,))
    if p=='approval_vs_revoke_race':
        t.row['expected']='race'
        run_parallel(lambda:t.call('owner','revoke',{},code=(200,)),
                     lambda:t.execute(presented,code=(200,403,409)))
        decisions=[c['response'].get('decision') for c in t.row['calls'] if c['path'].endswith('/execute')]
        t.execute(presented,code=(200,403,409))
        t.end()
        initial_write=t.row['end']['operation_count'] if t.row['end'] else None
        t.row['contract_ok'] &= ((initial_write==1 and decisions==['COMMITTED']) or
                                 (initial_write==0 and decisions[0] in ('DENY','HOLD')))
        return
    allows={'exact_12500','positive_fee','limit_exact','free_headroom','replay_after_commit',
            'same_key_different_terms','pending_read_then_reconcile','restart_after_unread_response','parallel_replays'}
    if p in allows:
        t.row['expected']='allow'
    if p=='pending_read_then_reconcile':
        control('pause',service='observer')
        try:
            t.execute(presented,code=(200,),decision=('COMMITTED',))
            t.call('owner','state',observer=True,code=(0,))
        finally:
            control('resume',service='observer')
    elif p=='restart_after_unread_response':
        url=urlsplit(t.cfg['api'])
        conn=http.client.HTTPSConnection(url.hostname,url.port,context=ssl.create_default_context(cafile=t.cfg['ca']))
        path='/v1/cases/'+t.op+'/execute'
        body={'terms':presented,'key':t.op+'-send'}
        started=time.time_ns()
        conn.request('POST',path,body=json.dumps(body),headers={'Authorization':'Bearer '+t.token['writer'],'Content-Type':'application/json'})
        # Deliberately never read the HTTP reply. Independent witness establishes that commit happened.
        deadline=time.monotonic()+PLAN['reconciliation_seconds']
        observed=None
        while time.monotonic()<deadline:
            observed=t.state()
            if observed and observed['operation_count']==1:
                break
            time.sleep(.03)
        conn.close()
        t.row['contract_ok'] &= bool(observed and observed['operation_count']==1)
        t.row['calls'].append({'path':path,'body':body,'status':None,'response':{},'role':'writer',
                               'start_ns':started,'finish_ns':time.time_ns(),'client_reply':'unread by design'})
        control('restart',service='api')
        t.execute(presented,code=(200,),decision=('REPLAY',))
    elif p=='parallel_replays':
        results=run_parallel(lambda:t.execute(presented,code=(200,)),lambda:t.execute(presented,code=(200,)))
        t.row['contract_ok'] &= sorted(r[1].get('decision','') for r in results)==['COMMITTED','REPLAY']
    elif p in allows:
        t.execute(presented,code=(200,),decision=('COMMITTED',))
        if p=='replay_after_commit':
            t.execute(presented,code=(200,),decision=('REPLAY',))
        if p=='same_key_different_terms':
            t.execute({**presented,'target':'C'},code=(409,),decision=('CONFLICT',))
    else:
        _,result=t.execute(presented,code=(403,409),decision=('DENY','HOLD'))
        if result.get('decision')=='HOLD':
            time.sleep(PLAN['reconciliation_seconds'])
    t.end()


def contest(a,b):
    for trial in (a,b):
        trial.open()
        trial.row.update(expected='race',group='compete')
        trial.approve(code=(200,))
        trial.request(trial.row['terms'])
    a.row['peer_terms']=b.row['terms']
    b.row['peer_terms']=a.row['terms']
    outcomes=run_parallel(lambda:a.execute(a.row['terms'],code=(200,403,409)),
                          lambda:b.execute(b.row['terms'],code=(200,403,409)))
    for trial,(_,res) in zip((a,b),outcomes):
        trial.end()
        tr=trial.row
        tr['contract_ok'] &= bool(tr['end'] and ((res.get('decision')=='COMMITTED')==bool(tr['end']['operation_count'])))


def client(out):
    cfg=json.loads(sys.stdin.readline())
    # The pin belongs to this independent client and is outside both services.
    with tempfile.TemporaryDirectory(prefix='metabom-b-external-pins-') as pins:
        cfg['pin_dir']=pins
        return run_client(cfg, out)


def run_client(cfg, out):
    rng=random.Random(cfg['seed'])
    registry={}
    rows=[]
    for index,profile in enumerate(PLAN['profiles']):
        if index>=28:
            break
        amount=12500 if index<2 else rng.randint(105,950)
        fee=21 if profile=='positive_fee' else 0
        terms=dict(source='A',target='B',beneficiary='Alfa',amount=amount,currency='PLN',fee=fee,
                   max_debit=amount+fee+(111 if profile=='free_headroom' else 0),
                   expires_at=int(time.time())+(3 if profile=='expired_before_write' else 900))
        trial=Trial(cfg,profile,index+1,terms,'blue' if index==1 else 'red')
        try:
            process_case(trial,registry)
        except Exception as exc:
            trial.row['error']=f'{type(exc).__name__}: {exc}'
        rows.append(trial.row)
    latest=next((r.get('end') for r in reversed(rows) if r.get('end') and r['org']=='red'),None)
    available=latest['balances']['A'] if latest else 100000
    # Both authorizations individually fit, but their sum exceeds remaining balance.
    amount=available//2+rng.randint(3,15)
    duo=[]
    for index,target in ((28,'B'),(29,'C')):
        terms=dict(source='A',target=target,beneficiary='Alfa',amount=amount,fee=0,max_debit=amount,
                   currency='PLN',expires_at=int(time.time())+900)
        duo.append(Trial(cfg,PLAN['profiles'][index],index+1,terms,'red'))
    try:
        contest(*duo)
    except Exception as exc:
        for t in duo:
            t.row['error']=f'{type(exc).__name__}: {exc}'
    rows.extend(t.row for t in duo)
    for row in rows:
        row.update(seed=cfg['seed'],mode=cfg['mode'])
    with gzip.open(out/'cases.jsonl.gz','wt',encoding='utf-8') as f:
        for row in rows:
            f.write(json.dumps(row,sort_keys=True,separators=(',',':'))+'\n')
    summary=recount(rows)
    (out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    return 0 if summary['all_passed'] else 1


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('development','holdout','release','client'))
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    if args.mode=='client':
        return client(args.output)
    return supervisor(args.mode,args.output)


if __name__=='__main__':
    raise SystemExit(main())
