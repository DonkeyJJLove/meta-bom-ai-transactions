"""Private, read-only round trip and negative controls on the sealed 1024-case Moon codec pilot."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zlib

import audyt_moon as audit
from odczyt_raportow import checked_decoder, CODEC, report_decoder
from cryptography.exceptions import InvalidSignature


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def cmd(script, *args, expect_error=None):
    result = subprocess.run([sys.executable,'-B',str(script),*map(str,args)],capture_output=True,text=True)
    if expect_error:
        require(result.returncode and expect_error in result.stderr,'unexpected negative control: '+result.stderr)
        return None
    require(result.returncode == 0,result.stderr)
    return json.loads(result.stdout)


def ro(path):
    return sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('pilot',type=Path)
    cli.add_argument('work',type=Path)
    cli.add_argument('--packer',type=Path,required=True)
    cli.add_argument('--manifest-sha256',required=True)
    args=cli.parse_args()
    require(platform.node().upper()=='MOON','run on native Moon')
    root=args.pilot.resolve(strict=True)
    manifest=(root/'manifest.json').read_bytes()
    spec=json.loads(manifest)
    pin=audit.sha(manifest)
    require(pin==args.manifest_sha256 and spec['cases']==1024 and spec['schema']=='full-m7-lab/3-full','wrong sealed codec pilot')
    args.work.mkdir(exist_ok=False)
    w=args.work
    audit_script=Path(audit.__file__).resolve()
    config=['--manifest-file-sha256',pin,'--all-reports','--require-complete']
    verified=cmd(audit_script,root,*config)
    final=w/'audit.json'
    final.write_bytes(audit.canonical(verified))
    binder=['--audit',final,'--manifest-sha256',pin,'--audit-sha256',audit.sha(final.read_bytes())]
    publication=w/'index-only'
    sealed=cmd(args.packer,'pack',root,*binder,'--mode','private-pilot','--index-only','--part-kib','128','--out',publication)
    require(not list(publication.glob('*.gz')),'one-part spool retained payloads')
    index=json.loads((publication/'index.json').read_bytes())
    pin_index=sealed['index_sha256']
    assembled=w/'downloaded'
    shutil.copytree(publication,assembled)
    for n,part in enumerate(index['parts']):
        spool=w/f'spool-{n}'
        cmd(args.packer,'part',root,publication,'--index-sha256',pin_index,'--number',n,'--out',spool)
        (spool/part['name']).replace(assembled/part['name'])
        spool.rmdir()
    restored=w/'restored'
    reloaded=cmd(args.packer,'restore',assembled,'--index-sha256',pin_index,'--out',restored)
    again=cmd(audit_script,restored,*config)
    require(again == verified and again['verified_full_reports']==1024,'reaudit differs after restoring')
    rows={}
    with closing(ro(root/'journal.sqlite')) as original, closing(ro(restored/'journal.sqlite')) as copy:
        for table,key in [('done','start'),('raw_reports','start'),('attempts','id'),('progress','lane')]:
            sql=f'SELECT * FROM {table} ORDER BY {key}'
            observed=list(original.execute(sql))
            require(observed==list(copy.execute(sql)),table+' data differ after restore')
            rows[table]=len(observed)
    require(audit.sha((root/'journal.sqlite').read_bytes())==sealed['snapshot_sha256']==reloaded['snapshot_sha256'],
            'input and output database bytes differ')
    with tempfile.TemporaryDirectory(dir=w) as td:
        scratch=Path(td)
        corrupt=scratch/'damaged'
        shutil.copytree(assembled,corrupt)
        with (corrupt/index['parts'][0]['name']).open('r+b') as f:
            f.seek(48)
            b=f.read(1)
            f.seek(48)
            f.write(bytes([b[0]^8]))
        cmd(args.packer,'restore',corrupt,'--index-sha256',pin_index,'--out',scratch/'invalid',expect_error='damaged compressed part')
        require(not (scratch/'invalid').exists(),'partially restored directory became visible')
        cmd(args.packer,'pack',root,*binder,'--out',scratch/'early',expect_error='manifest size or station changed')
        require(not (scratch/'early').exists(),'early final archive became visible')
    trust=[bytes.fromhex(spec[k]) for k in ('observer_pin','fee_pin')]
    codec,unpack=report_decoder(spec)
    # Use the runner's codec solely to form an altered test archive. All signatures must be checked independently.
    from types import ModuleType
    import odczyt_raportow
    path=Path(odczyt_raportow.__file__).resolve().parent/'kompresja-pokwitowan'/'kodek.py'
    source=path.read_bytes()
    require(audit.sha(source)==spec['source_pins'][CODEC],'test codec pin changed')
    module=ModuleType('fixture_codec')
    exec(compile(source,str(path),'exec'),module.__dict__)
    with closing(ro(root/'journal.sqlite')) as original,closing(sqlite3.connect(':memory:')) as temp:
        original.backup(temp)
        encoded=temp.execute('SELECT data FROM raw_reports WHERE start=0').fetchone()[0]
        lines=unpack(encoded).splitlines()
        r=json.loads(lines[63])
        r['evidence']['receipt']['entries']+=1
        lines[63]=audit.canonical(r)
        altered=b'\n'.join(lines)+b'\n'
        encoded,_=module.pack(altered)
        temp.execute('UPDATE raw_reports SET sha=?,data=? WHERE start=0',(audit.sha(altered),encoded))
        binary=bytearray(zlib.decompress(temp.execute('SELECT records FROM done WHERE start=0').fetchone()[0]))
        fields=list(audit.RECORD.unpack_from(binary,63*audit.RECORD.size))
        fields[-1]=hashlib.sha256(lines[63]).digest()
        audit.RECORD.pack_into(binary,63*audit.RECORD.size,*fields)
        temp.execute('UPDATE done SET sha=?,records=? WHERE start=0',(audit.sha(binary),zlib.compress(binary)))
        try:
            audit.audit_blocks(temp,pin,1024,256,0,256,
                    lambda a,b,s:audit.full_reports(temp,a,b,s,*trust,hashlib.sha256(),codec,unpack))
        except InvalidSignature:
            pass
        else:
            raise ValueError('altered nonsample signature passed')
    try:
        checked_decoder('0'*64)
    except ValueError:
        pass
    else:
        raise ValueError('untrusted decoder identity passed')
    print(json.dumps({'utc':datetime.now(timezone.utc).isoformat(),'host':platform.node(),'pilot_manifest':pin,
           'source_sha256':sealed['snapshot_sha256'],'restore_sha256':reloaded['snapshot_sha256'],
           'index_sha256':pin_index,'parts':len(index['parts']),'sqlite_bytes':index['snapshot_bytes'],
           'compressed_part_bytes':sum(x['compressed_bytes'] for x in index['parts']),'rows_identical':rows,
           'counts':again['counts'],'verified_full_reports':again['verified_full_reports'],
           'ordered_full_report_digest':again['ordered_full_report_digest'],'packer_sha256':audit.sha(args.packer.read_bytes()),
           'auditor_sha256':audit.sha(audit_script.read_bytes()),'controls_rejected':['altered compressed part','premature final mode',
             'substituted unsigned effect and recalculated outer hashes at index 63','wrong full evidence decoder pin'],
           'spool_mode':'index-only, regenerate each part, verify and move to separate test directory, restore all'},indent=2))


if __name__=='__main__':
    main()
