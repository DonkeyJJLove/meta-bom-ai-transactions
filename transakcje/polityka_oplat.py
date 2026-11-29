"""Operator fee policy tools. Private signing keys stay with the fee authority."""
import argparse
import base64
import json
import os
from pathlib import Path
import re

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .key_permissions import protect_private_key
from .witness import canonical, valid_terms
from .witness_v2 import sign_fee_policy

CONTEXT_FORMAT = 'meta-bom/fee-policy-context/1'


def make_context(signer, org, case_id, mandate_digest, terms, account, account_alias, challenge):
    data = {'format':CONTEXT_FORMAT,'org':org,'case_id':case_id,'mandate_digest':mandate_digest,
            'approved_terms':terms,'fee_account':account,'fee_account_alias':account_alias,'challenge':challenge}
    return {'context':data,'signature':base64.b64encode(signer.sign(canonical(data))).decode('ascii')}


def sign_context(authority_key, context_envelope, observer_pin, org, case_id, mandate_digest, fee_account, challenge):
    if len(observer_pin) != 32 or authority_key.public_key().public_bytes_raw() == observer_pin:
        raise ValueError('fee authority and observer require distinct pinned keys')
    data = context_envelope['context']
    Ed25519PublicKey.from_public_bytes(observer_pin).verify(
        base64.b64decode(context_envelope['signature'],validate=True), canonical(data))
    expected = {'format':CONTEXT_FORMAT,'org':org,'case_id':case_id,'mandate_digest':mandate_digest,
                'fee_account':fee_account,'challenge':challenge}
    if (any(data.get(k) != v for k,v in expected.items()) or set(data) != set(expected)|{'approved_terms','fee_account_alias'}
            or not re.fullmatch(r'[0-9a-f]{32}',case_id) or not re.fullmatch(r'[0-9a-f]{64}',mandate_digest)
            or not re.fullmatch(r'[0-9a-f]{32,128}',challenge) or not re.fullmatch(r'[A-Z0-9_-]{1,32}',fee_account)
            or not re.fullmatch(r'acct-[0-9a-f]{24}',data['fee_account_alias']) or not valid_terms(data['approved_terms'])):
        raise ValueError('signed projection does not match the independently reviewed mandate and account')
    return sign_fee_policy(authority_key,case_id,data['approved_terms'],data['fee_account_alias'],mandate_digest)


def read_pin(folder, org):
    if not folder:
        return None
    return read_public_key(Path(folder)/(org+'.pub'))


def read_public_key(path):
    if not path:
        return None
    try:
        with Path(path).open('rb') as handle:
            value = handle.read(33)
    except OSError:
        return None
    return value if len(value)==32 else None


def published_policy(folder, org, case_id, key, approval):
    # A public collector or HTTP caller cannot choose these paths or trust anchors.
    if not folder or key is None or approval is None or not re.fullmatch(r'[0-9a-f]{32}',case_id):
        return None
    from cryptography.exceptions import InvalidSignature
    from .witness_v2 import fee_anchor
    try:
        with (Path(folder)/org/(case_id+'.json')).open('rb') as stream:
            buf = stream.read(8193)
        if len(buf)>8192:
            return None
        def unique(items):
            result = dict(items)
            if len(result)!=len(items):
                raise ValueError('duplicate key')
            return result
        doc = json.loads(buf, object_pairs_hook=unique)
        alias = fee_anchor(doc,key,case_id,approval['terms'],approval['digest'])
        if not re.fullmatch(r'acct-[0-9a-f]{24}',alias):
            return None
        return doc
    except (OSError, ValueError, TypeError, KeyError, InvalidSignature, RecursionError, AttributeError):
        return None


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    cmd=parser.add_subparsers(dest='cmd',required=True)
    init=cmd.add_parser('keygen')
    init.add_argument('--private',type=Path,required=True)
    init.add_argument('--public',type=Path,required=True)
    issue=cmd.add_parser('sign')
    for name in ('private','observer-pub','context','out'):
        issue.add_argument('--'+name,type=Path,required=True)
    for name in ('org','case','mandate-digest','fee-account','challenge'):
        issue.add_argument('--'+name,required=True)
    args=parser.parse_args()
    if args.cmd=='keygen':
        if args.private.resolve()==args.public.resolve() or args.public.exists():
            raise ValueError('separate new private and public key paths required')
        key=Ed25519PrivateKey.generate()
        with os.fdopen(os.open(args.private,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'wb') as handle:
            protect_private_key(handle.fileno(),args.private)
            handle.write(key.private_bytes_raw())
            handle.flush()
            os.fsync(handle.fileno())
        with args.public.open('xb') as handle:
            handle.write(key.public_key().public_bytes_raw())
        return
    doc=json.loads(args.context.read_bytes())
    signer=Ed25519PrivateKey.from_private_bytes(args.private.read_bytes())
    approved=sign_context(signer,doc,args.observer_pub.read_bytes(),args.org,args.case,
                          args.mandate_digest,args.fee_account,args.challenge)
    with args.out.open('x',encoding='utf-8') as handle:
        handle.write(json.dumps(approved,sort_keys=True,separators=(',',':'))+'\n')


if __name__=='__main__':
    main()
