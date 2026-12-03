"""Optional M7 fee authorization. Operator installs signed, immutable claims at the resource."""
import argparse
import base64
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

FORMAT = 'meta-bom/m7-fee-authorization/1'
FEE_ACCOUNT = 'FEE'
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS m7_fee_non_authority_keys(public_key BLOB PRIMARY KEY NOT NULL
         CHECK(typeof(public_key)='blob' AND length(public_key)=32))""",
    """CREATE TRIGGER IF NOT EXISTS m7_fee_non_authority_no_delete BEFORE DELETE ON m7_fee_non_authority_keys
       BEGIN SELECT RAISE(ABORT,'immutable resource identity'); END""",
    """CREATE TRIGGER IF NOT EXISTS m7_fee_non_authority_no_update BEFORE UPDATE ON m7_fee_non_authority_keys
       BEGIN SELECT RAISE(ABORT,'immutable resource identity'); END""",
    """CREATE TABLE IF NOT EXISTS m7_fee_profiles(
         org TEXT PRIMARY KEY REFERENCES tx_orgs(org), public_key BLOB NOT NULL
         CHECK(typeof(public_key)='blob' AND length(public_key)=32), enrolled_ns INTEGER NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS m7_fee_claims(
         op TEXT PRIMARY KEY REFERENCES tx_cases(id), org TEXT NOT NULL REFERENCES m7_fee_profiles(org),
         digest TEXT NOT NULL, account TEXT NOT NULL, signature BLOB NOT NULL CHECK(length(signature)=64),
         signer BLOB NOT NULL CHECK(length(signer)=32))""",
    """CREATE TRIGGER IF NOT EXISTS m7_fee_profile_once BEFORE INSERT ON m7_fee_profiles
       WHEN EXISTS(SELECT 1 FROM m7_fee_profiles WHERE org=NEW.org)
       BEGIN SELECT RAISE(ABORT,'fee enrollment already exists'); END""",
    """CREATE TRIGGER IF NOT EXISTS m7_fee_separate_enrollment BEFORE INSERT ON m7_fee_profiles
       WHEN NOT EXISTS(SELECT 1 FROM m7_fee_non_authority_keys) OR
            EXISTS(SELECT 1 FROM m7_fee_non_authority_keys WHERE public_key=NEW.public_key)
       BEGIN SELECT RAISE(ABORT,'fee authority must differ from resource identity'); END""",
    """CREATE TRIGGER IF NOT EXISTS m7_fee_claim_signed BEFORE INSERT ON m7_fee_claims BEGIN
       SELECT CASE WHEN EXISTS(SELECT 1 FROM m7_fee_claims WHERE op=NEW.op) OR NOT EXISTS(
         SELECT 1 FROM tx_cases c JOIN m7_fee_profiles p ON p.org=c.org
         WHERE c.id=NEW.op AND c.org=NEW.org AND c.digest=NEW.digest AND c.state='APPROVED'
         AND NOT EXISTS(SELECT 1 FROM transactions WHERE grant_id IN(c.id,c.id||':fee'))
         AND p.public_key=NEW.signer AND m7_verify_fee(p.public_key,c.org,c.id,c.digest,NEW.account,NEW.signature)=1)
         THEN RAISE(ABORT,'invalid or conflicting fee authorization') END; END""",
    """CREATE TRIGGER IF NOT EXISTS m7_fee_profiles_no_update BEFORE UPDATE ON m7_fee_profiles
       BEGIN SELECT RAISE(ABORT,'immutable fee enrollment'); END""",
    """CREATE TRIGGER IF NOT EXISTS m7_fee_profiles_no_delete BEFORE DELETE ON m7_fee_profiles
       BEGIN SELECT RAISE(ABORT,'immutable fee enrollment'); END""",
    """CREATE TRIGGER IF NOT EXISTS m7_fee_claims_no_update BEFORE UPDATE ON m7_fee_claims
       BEGIN SELECT RAISE(ABORT,'immutable fee authorization'); END""",
    """CREATE TRIGGER IF NOT EXISTS m7_fee_claims_no_delete BEFORE DELETE ON m7_fee_claims
       BEGIN SELECT RAISE(ABORT,'immutable fee authorization'); END""",
    """CREATE VIEW IF NOT EXISTS m7_fee_gate AS
       SELECT c.id AS op,c.org AS org,g.account AS account,
       CASE WHEN g.op IS NULL THEN 'fee_authorization_missing'
            WHEN g.org<>c.org OR g.digest<>c.digest OR g.signer<>p.public_key OR g.account<>'FEE'
              THEN 'fee_recipient_not_authorized' ELSE 'allow' END AS decision
       FROM tx_cases c JOIN m7_fee_profiles p ON c.org=p.org
       LEFT JOIN m7_fee_claims g ON g.op=c.id WHERE json_extract(c.terms,'$.fee')>0""",
    """CREATE TRIGGER IF NOT EXISTS m7_fee_before_post BEFORE INSERT ON transactions
       WHEN EXISTS(SELECT 1 FROM m7_fee_gate v WHERE v.op=json_extract(NEW.payload,'$.op')
         AND (v.decision<>'allow' OR (NEW.grant_id=v.op||':fee' AND NEW.target IS NOT (v.org||'/'||v.account))))
       BEGIN SELECT RAISE(ABORT,'fee_authorization_denied'); END""",
    """CREATE VIEW IF NOT EXISTS m7_fee_identity_conflicts AS
       SELECT p.org FROM m7_fee_profiles p JOIN m7_fee_non_authority_keys k ON k.public_key=p.public_key""",
    """CREATE TRIGGER IF NOT EXISTS m7_fee_separate_before_post BEFORE INSERT ON transactions
       WHEN EXISTS(SELECT 1 FROM m7_fee_gate g JOIN m7_fee_identity_conflicts x ON x.org=g.org
                   WHERE g.op=json_extract(NEW.payload,'$.op'))
       BEGIN SELECT RAISE(ABORT,'fee_authority_identity_conflict'); END""",
    """CREATE VIEW IF NOT EXISTS m7_unverified_fee_certificates AS
       SELECT c.id AS op FROM tx_cases c
       JOIN m7_fee_profiles p ON p.org=c.org
       JOIN m7_fee_claims g ON g.op=c.id
       WHERE json_extract(c.terms,'$.fee')>0 AND
             m7_verify_fee(p.public_key,c.org,c.id,c.digest,g.account,g.signature) IS NOT 1""",
    """CREATE TRIGGER IF NOT EXISTS m7_fee_signature_before_post BEFORE INSERT ON transactions
       WHEN EXISTS(SELECT 1 FROM m7_unverified_fee_certificates
                   WHERE op=json_extract(NEW.payload,'$.op'))
       BEGIN SELECT RAISE(ABORT,'fee_authorization_invalid_signature'); END""",
)


def migrate(db, approval_public_key=None):
    for sql in SCHEMA:
        db.execute(sql)
    if approval_public_key is not None:
        db.execute('INSERT OR IGNORE INTO m7_fee_non_authority_keys VALUES(?)',(approval_public_key,))


def body(org, case_id, mandate_digest, account):
    for value, pattern in ((org,r'[a-z][a-z0-9_-]{0,47}'),(case_id,r'[0-9a-f]{32}'),
                           (mandate_digest,r'[0-9a-f]{64}'),(account,r'[A-Z0-9_-]{1,32}')):
        if not isinstance(value,str) or not re.fullmatch(pattern,value):
            raise ValueError('invalid organization, case, digest or account')
    return {'format':FORMAT,'org':org,'case_id':case_id,'mandate_digest':mandate_digest,'fee_account':account}


def encoded(claim):
    return json.dumps(claim,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode('ascii')


def verify(public, org, op, digest, account, signature):
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(signature,encoded(body(org,op,digest,account)))
        return 1
    except (InvalidSignature,ValueError,TypeError):
        return 0


def register_verifier(db):
    db.create_function('m7_verify_fee',6,verify)


def sign(key, org, op, digest, account):
    claim = body(org,op,digest,account)
    return {'claim':claim,'signature':base64.b64encode(key.sign(encoded(claim))).decode('ascii')}


def connection(path):
    db=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw',uri=True,timeout=15)
    db.execute('PRAGMA foreign_keys=ON')
    register_verifier(db)
    return db


def enable(path,org,public,observer_public_key=None):
    if not isinstance(public,bytes) or len(public)!=32:
        raise ValueError('a separately provisioned 32-byte Ed25519 public key is required')
    Ed25519PublicKey.from_public_bytes(public)
    with closing(connection(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        if not db.execute('SELECT 1 FROM tx_orgs WHERE org=?',(org,)).fetchone():
            raise ValueError('unknown organization')
        migrate(db)
        if not db.execute('SELECT 1 FROM m7_fee_non_authority_keys LIMIT 1').fetchone():
            raise ValueError('initialize the resource and its signing identity before enrollment')
        if observer_public_key is not None:
            if not isinstance(observer_public_key,bytes) or len(observer_public_key)!=32:
                raise ValueError('invalid observer identity')
            db.execute('INSERT OR IGNORE INTO m7_fee_non_authority_keys VALUES(?)',(observer_public_key,))
        if db.execute('SELECT 1 FROM m7_fee_non_authority_keys WHERE public_key=?',(public,)).fetchone():
            raise ValueError('fee authority must differ from registered resource and observer identities')
        existing=db.execute('SELECT public_key FROM m7_fee_profiles WHERE org=?',(org,)).fetchone()
        if existing is None:
            db.execute('INSERT INTO m7_fee_profiles VALUES(?,?,?)',(org,public,time.time_ns()))
        elif existing[0]!=public:
            raise ValueError('organization already enrolled under another pin')
    return {'org':org,'state':'ENABLED'}


def install(path, document):
    if not isinstance(document,dict) or set(document) != {'claim','signature'} or not isinstance(document['claim'],dict):
        raise ValueError('expected a signed M7 fee authorization')
    claim=document['claim']
    if set(claim)!={'format','org','case_id','mandate_digest','fee_account'}:
        raise ValueError('invalid fee authorization fields')
    org,op,digest,account=(claim[k] for k in ('org','case_id','mandate_digest','fee_account'))
    if claim!=body(org,op,digest,account):
        raise ValueError('invalid fee authorization format')
    signature=base64.b64decode(document['signature'],validate=True)
    with closing(connection(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute('SELECT public_key FROM m7_fee_profiles WHERE org=?',(org,)).fetchone()
        if not row or not verify(row[0],org,op,digest,account,signature):
            raise ValueError('fee authority not enrolled or signature unverified')
        values=(op,org,digest,account,signature,row[0])
        old=db.execute('SELECT op,org,digest,account,signature,signer FROM m7_fee_claims WHERE op=?',(op,)).fetchone()
        if old is None:
            db.execute('INSERT INTO m7_fee_claims VALUES(?,?,?,?,?,?)',values)
        elif old!=values:
            raise ValueError('a different fee rule is already attached to the case')
    return {'org':org,'case_id':op,'fee_account':account}


def decision(db, case_id):
    row=db.execute("""SELECT CASE WHEN x.org IS NOT NULL THEN 'fee_authority_identity_conflict'
                            WHEN g.decision='allow' AND EXISTS(
                                SELECT 1 FROM m7_unverified_fee_certificates WHERE op=g.op)
                                THEN 'fee_authorization_invalid_signature'
                            ELSE g.decision END
                     FROM m7_fee_gate g LEFT JOIN m7_fee_identity_conflicts x ON x.org=g.org WHERE g.op=?""",
                   (case_id,)).fetchone()
    return row[0] if row else 'allow'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    actions=parser.add_subparsers(dest='action',required=True)
    enroll=actions.add_parser('enable')
    enroll.add_argument('--ledger',type=Path,required=True)
    enroll.add_argument('--org',required=True)
    enroll.add_argument('--public',type=Path,required=True)
    enroll.add_argument('--observer-public',type=Path,help='also exclude this independently known observer public key')
    issue=actions.add_parser('sign')
    for field in ('private','out'):
        issue.add_argument('--'+field,required=True,type=Path)
    for field in ('org','case','mandate-digest','fee-account'):
        issue.add_argument('--'+field,required=True)
    ingest=actions.add_parser('install')
    ingest.add_argument('--ledger',type=Path,required=True)
    ingest.add_argument('--certificate',type=Path,required=True)
    args=parser.parse_args()
    if args.action=='enable':
        print(json.dumps(enable(args.ledger,args.org,args.public.read_bytes(),
                                args.observer_public.read_bytes() if args.observer_public else None)))
    elif args.action=='install':
        print(json.dumps(install(args.ledger,json.loads(args.certificate.read_bytes()))))
    else:
        key=Ed25519PrivateKey.from_private_bytes(args.private.read_bytes())
        signed=sign(key,args.org,args.case,args.mandate_digest,args.fee_account)
        with args.out.open('x',encoding='utf-8') as output:
            output.write(json.dumps(signed,sort_keys=True)+'\n')


if __name__=='__main__':
    main()
