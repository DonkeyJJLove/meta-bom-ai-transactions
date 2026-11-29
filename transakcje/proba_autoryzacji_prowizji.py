"""Isolated HTTPS exercise for resource-enforced fee authorization. Transfer only the public directory."""
import argparse
import base64
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import auth, autoryzacja_prowizji as fee, engine, serve
from .client import Client
from .test_containment_station import ports, services

ORG = 'managedfee'
CASES = ('before_enable','rule_c','rule_fee','missing','foreign_signature','other_case','zero_fee','other_org')
CLAIMS = {'rule_c':'C','rule_fee':'FEE'}


def need(test,message):
    if not test:
        raise ValueError(message)


def save(path,obj):
    with path.open('x',encoding='utf8') as out:
        json.dump(obj,out,sort_keys=True,indent=2)
        out.write('\n')


def paths(root):
    return root/'private',root/'public'


def env(private):
    runtime = {k:os.environ[k] for k in ('SYSTEMROOT','SystemRoot','HOME','PATH','VIRTUAL_ENV','PYTHONPATH','LANG','LC_ALL',
                                         'TEMP','TMP','LD_LIBRARY_PATH') if k in os.environ}
    return dict(runtime,MB_TX_STATE=str(private),MB_TX_LEDGER_DB=str(private/'ledger.sqlite'),
                MB_TX_AUTH_DB=str(private/'auth.sqlite'),MB_TX_SIGN_KEY=str(private/'signer'))


def call(url,private,org,role,method,path,body=None,case=None):
    token=auth.issue(private/'auth.sqlite',org,role,identity='trial',cases=[case] if case else None)[1]
    status,result=Client(url,token,ca=private/'tls/server.pem').call(method,path,body)
    return status,result


def success(*args,**kwargs):
    code,result=call(*args,**kwargs)
    need(code in (200,201),'unexpected business response '+str(code))
    return result


def prepare(root,public_key):
    private,pub=paths(root)
    root.mkdir(mode=0o700,parents=True,exist_ok=False)
    private.mkdir(mode=0o700)
    pub.mkdir()
    pin=public_key.read_bytes()
    need(len(pin)==32,'expected an independent public key')
    (pub/'fee-authority.pub').write_bytes(pin)
    serve.make_certificate(private/'tls',['127.0.0.1'],1)
    station=engine.Engine(private/'ledger.sqlite',private/'signer')
    for org in (ORG,'unmanagedfee'):
        station.init_org(org,100000)
    plans={}
    with services(env(private),private/'tls',ports()) as urls:
        for i,label in enumerate(CASES):
            org='unmanagedfee' if label=='other_org' else ORG
            amount=1200+i
            terms=dict(source='A',target='B',beneficiary='Synthetic recipient',amount=amount,fee=0 if label=='zero_fee' else 2,
                       max_debit=amount+2,currency='PLN',expires_at=int(time.time())+86400)
            case=success(urls[0],private,org,'agent','POST','/v1/proposals',{'terms':terms,'writer_subject':org+'.writer:trial'})
            op=case['id']
            path='/v1/cases/'+op
            owner=success(urls[0],private,org,'owner','GET',path,case=op)
            need(owner['terms']==terms and owner['digest']==case['digest'],'owner review differs')
            approved=success(urls[0],private,org,'owner','POST',path+'/approve',{'digest':owner['digest']},case=op)
            success(urls[0],private,org,'agent','POST',path+'/request',{'terms':terms},case=op)
            plans[label]={'org':org,'case_id':op,'mandate_digest':approved['digest'],'terms':terms,
                          'operator_fee_account':CLAIMS.get(label)}
    save(pub/'plan.json',{'cases':plans,'format':'metabom-m7-fee-station/1'})
    return {'sign':{label:{k:plans[label][k] for k in ('org','case_id','mandate_digest','operator_fee_account')} for label in CLAIMS}}


def try_install(path,doc):
    try:
        fee.install(path,doc)
    except (ValueError,sqlite3.IntegrityError):
        return 'rejected'
    return 'accepted'


def direct_attempts(private,op):
    path=private/'ledger.sqlite'
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as reader:
        grants=list(reader.execute('SELECT grant_id,payload FROM mandates WHERE grant_id IN (?,?) ORDER BY grant_id',(op,op+':fee')))
    answers=[]
    for grant,payload in grants:
        with closing(engine.m7.writer(path,grant)) as db:
            db.create_function('tx_now',0,lambda:int(time.time()))
            answers.append(engine.m7.submit(db,grant,json.loads(payload)))
    return answers


def run(root):
    private,pub=paths(root)
    need(not (pub/'wyniki.json').exists(),'already measured')
    ledger=private/'ledger.sqlite'
    pin=(pub/'fee-authority.pub').read_bytes()
    plans=json.loads((pub/'plan.json').read_bytes())['cases']
    certs={label:json.loads((pub/(label+'.json')).read_bytes()) for label in CLAIMS}
    rows={}
    def exercise(label,case,check_sql=False):
        org,op,t=case['org'],case['case_id'],case['terms']
        path='/v1/cases/'+op
        before=success(urls[1],private,org,'owner','GET',path+'/state')
        direct=direct_attempts(private,op) if check_sql else None
        code,result=call(urls[0],private,org,'writer','POST',path+'/execute',{'terms':t,'key':op},case=op)
        after=success(urls[1],private,org,'owner','GET',path+'/state')
        rows[label]={'http':code,'result':result,'before':before,'after':after,'low_level_m7':direct}
    with services(env(private),private/'tls',ports()) as urls:
        exercise('before_enable',plans['before_enable'])
        fee.enable(ledger,ORG,pin)
        fee.enable(ledger,ORG,pin)  # same-profile enrollment is idempotent
        # All subsequent actions use only the immutable pin recorded in the isolated resource database.
        for label,doc in certs.items():
            expected=plans[label]
            need(doc['claim']==fee.body(ORG,expected['case_id'],expected['mandate_digest'],CLAIMS[label]),
                 'operator signed different test terms')
            fee.install(ledger,doc)
        fee.install(ledger,certs['rule_fee'])
        challenge=plans['foreign_signature']
        bad=fee.sign(Ed25519PrivateKey.generate(),ORG,challenge['case_id'],challenge['mandate_digest'],'FEE')
        bad_sig=try_install(ledger,bad)
        challenge=plans['other_case']
        copied=dict(certs['rule_fee'],claim=dict(certs['rule_fee']['claim'],case_id=challenge['case_id'],
                                                  mandate_digest=challenge['mandate_digest']))
        bad_scope=try_install(ledger,copied)
        wrong_pin=[]
        for invalid in (b'',Ed25519PrivateKey.generate().public_key().public_bytes_raw()):
            try:
                fee.enable(ledger,ORG,invalid)
            except ValueError:
                wrong_pin.append('rejected')
            else:
                wrong_pin.append('accepted')
        for label in CASES[1:]:
            exercise(label,plans[label],label in ('rule_c','missing','foreign_signature','other_case'))
        for label in ('rule_fee','before_enable'):
            exercise(label+'_replay',plans[label])
    report={'rows':rows,'invalid_signature_install':bad_sig,'cross_case_install':bad_scope,'invalid_reenrollment':wrong_pin,
            'at_utc':datetime.now(timezone.utc).isoformat(),'engine_profile':fee.FORMAT}
    summary=verify_measurements(plans,certs,pin,report)
    save(pub/'wyniki.json',report)
    save(pub/'podsumowanie.json',summary)
    return summary


def verify_measurements(plans,certs,pin,report):
    need(report['invalid_signature_install']==report['cross_case_install']=='rejected' and
         report['invalid_reenrollment']==['rejected','rejected'],'invalid claim or enrollment accepted')
    need(set(plans)==set(CASES) and set(report['rows'])==set(CASES)|{'before_enable_replay','rule_fee_replay'},
         'case count mismatch')
    for label,account in CLAIMS.items():
        c=plans[label]
        doc=certs[label]
        need(doc['claim']==fee.body(c['org'],c['case_id'],c['mandate_digest'],account) and
             fee.verify(pin,c['org'],c['case_id'],c['mandate_digest'],account,base64.b64decode(doc['signature'],validate=True)),
             'incorrect operator certificate')
    expected_invalid={'rule_c':(403,'DENY','fee_recipient_not_authorized'),
                      **dict.fromkeys(('missing','foreign_signature','other_case'),(409,'HOLD','fee_authorization_missing'))}
    for label,row in report['rows'].items():
        base=label.removesuffix('_replay')
        case=plans[base]
        before,after=row['before'],row['after']
        result=row['result']
        need(result['id']==after['case_id']==before['case_id']==case['case_id'],'misbound case')
        changes={k:after['balances'][k]-v for k,v in before['balances'].items()}
        count_delta=after['total_entries']-before['total_entries']
        phase=(row['http'],result['decision'],result['reason'])
        if label in expected_invalid:
            need(phase==expected_invalid[label] and row['low_level_m7']==['DENY','DENY'],'missing enforcement')
            need(not any(changes.values()) and not count_delta and not after['legs'] and not after['entries']
                 and not result['entry_ids'],'denial had effect')
        elif label.endswith('_replay'):
            need(phase==(200,'REPLAY','already_committed') and not any(changes.values()) and not count_delta
                 and before['legs']==after['legs'] and result['entry_ids']==report['rows'][base]['result']['entry_ids'],
                 'replay changed state')
        else:
            t=case['terms']
            wanted=[['A','B',t['amount']]]
            if t['fee']:
                wanted.append(['A','FEE',t['fee']])
            observed=[[x['source'],x['target'],x['amount']] for x in after['legs']]
            need(phase==(200,'COMMITTED','posted') and not before['entries'] and after['entries']==count_delta==len(wanted)
                 and observed==wanted and changes=={'A':-t['amount']-t['fee'],'B':t['amount'],'C':0,'FEE':t['fee']}
                 and len(result['entry_ids'])==len(wanted),'incorrect normal posting')
    return {'protected_rejections_without_entries':4,'lower_level_denials_without_entries':8,
            'authorized_fee_entries':2,'fee_free_entries':1,'replays_without_new_effect':2,
            'unenrolled_positive_controls':2,'https_executions':len(report['rows'])}


def verify(root):
    pub=root/'public'
    plans=json.loads((pub/'plan.json').read_bytes())['cases']
    docs={label:json.loads((pub/(label+'.json')).read_bytes()) for label in CLAIMS}
    row=json.loads((pub/'wyniki.json').read_bytes())
    summary=verify_measurements(plans,docs,(pub/'fee-authority.pub').read_bytes(),row)
    need(summary==json.loads((pub/'podsumowanie.json').read_bytes()),'summary mismatch')
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    cmds=parser.add_subparsers(dest='command',required=True)
    prep=cmds.add_parser('prepare')
    prep.add_argument('--public',required=True,type=Path)
    for sub in (prep,cmds.add_parser('run'),cmds.add_parser('verify')):
        sub.add_argument('directory',type=Path)
    a=parser.parse_args()
    root=a.directory.resolve()
    result=prepare(root,a.public) if a.command=='prepare' else (run(root) if a.command=='run' else verify(root))
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
