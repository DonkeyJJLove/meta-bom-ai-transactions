"""Export and restore the closed Moon result journal in independently verifiable gzip parts."""
import argparse
from collections import Counter
from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import struct
import tempfile
import zlib


TABLES = {'done': ('start','stop','plan','sha','records','sample','input_sha'),
          'progress': ('lane','cursor','completed','plan'),
          'attempts': ('id','lane','start','at','ended','status')}
COPY_BLOCK = 1024*1024
PART_LIMIT = 1024**3


def check(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open('rb') as data:
        return hashlib.file_digest(data,'sha256').hexdigest()


def ro(path):
    db = sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=10)
    db.execute('PRAGMA query_only=ON')
    return db


def expected_cases(mode, spec):
    if mode == 'full':
        check(spec['schema'] == 'full-m7-lab/2-full' and spec.get('retain_all_reports') is True,
              'final release requires full evidence retention')
        return 2_000_000_000
    check(mode == 'private-pilot' and 0 < spec['cases'] <= 10_000,'expected a separate private pilot')
    return spec['cases']


def data_schema(db, spec):
    tables = dict(TABLES)
    if spec['schema'] == 'full-m7-lab/2-full':
        tables['raw_reports'] = ('start','stop','sha','codec','data')
    else:
        check(spec['schema'] == 'full-m7-lab/1', 'unknown schema')
    objects = {(typ,name) for typ,name in db.execute("SELECT type,name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'")}
    check(objects == {('table',name) for name in tables},'database contains unexpected schema objects')
    for name,cols in tables.items():
        check(tuple(row[1] for row in db.execute(f'PRAGMA table_xinfo({name})')) == cols,'unexpected columns: '+name)


def ledger_inventory(db, plan, count, spec, audit):
    data_schema(db,spec)
    check(spec['cases'] == count and spec['environment']['hostname'].upper() == 'MOON','manifest size or station changed')
    check(audit['manifest_file_sha256'] == plan and audit['inspected_range'] == [0,count]
          and audit['checked'] == count and audit['uncompleted_in_range'] == 0, 'missing full pinned independent audit')
    # Bind the independently supplied final audit to every ordered block of this exact snapshot.
    acc = hashlib.sha256()
    blocks = 0
    next_index = 0
    lanes = Counter()
    full = spec['schema'] == 'full-m7-lab/2-full'
    raw_digest = hashlib.sha256()
    for start,stop,pin,observations,inputs,records,sample in db.execute(
            'SELECT start,stop,plan,sha,input_sha,records,sample FROM done ORDER BY start'):
        check(start == next_index and start < stop == min(start+spec['batch_size'],count) and pin == plan,
              'sealed journal has a gap, extra interval or wrong plan')
        lanes[(start//spec['batch_size'])%spec['workers']] += stop-start
        acc.update(struct.pack('<QQ',start,stop)+bytes.fromhex(inputs)+bytes.fromhex(observations))
        decoded = zlib.decompress(records)
        check(hashlib.sha256(decoded).hexdigest() == observations,'result bytes differ from the signed-off audit')
        if full:
            row = db.execute('SELECT stop,sha,codec,data FROM raw_reports WHERE start=?',(start,)).fetchone()
            check(row and row[0] == stop and row[2] == 'jsonl-zlib9','missing full report block')
            raw=zlib.decompress(row[3])
            check(hashlib.sha256(raw).hexdigest() == row[1] and raw.endswith(b'\n'),'full report bytes changed')
            lines=raw[:-1].split(b'\n')
            check(len(lines) == stop-start,'wrong number of full reports')
            keep=[line for i,line in enumerate(lines,start) if i<16 or i%1_000_003 == 0]
            check(zlib.decompress(sample) == b'['+b','.join(keep)+b']','sample differs from verified full reports')
            raw_digest.update(struct.pack('<QQ',start,stop)+bytes.fromhex(row[1]))
        next_index = stop
        blocks += 1
    check(next_index == count and acc.hexdigest() == audit['ordered_block_digest'] and blocks == audit['counts']['blocks'],
          'snapshot differs from audited blocks')
    if full:
        check(audit.get('verified_full_reports') == count and audit.get('ordered_full_report_digest') == raw_digest.hexdigest()
              and db.execute('SELECT count(*) FROM raw_reports').fetchone()[0] == blocks,'missing independent full-evidence audit')
    statuses = dict(db.execute('SELECT status,count(*) FROM attempts GROUP BY status'))
    check(statuses.get('completed',0) == blocks and not statuses.get('running') and
          not db.execute('SELECT 1 FROM attempts WHERE ended IS NULL LIMIT 1').fetchone(),'attempts still open or inconsistent')
    # Count separately even if a repaired/restarted batch has historical interrupted attempts.
    successful = db.execute("SELECT start,count(*) FROM attempts WHERE status='completed' GROUP BY start ORDER BY start")
    for number,(start,multiplicity) in enumerate(successful):
        check(start == number*spec['batch_size'] and multiplicity == 1,'completed attempts differ from sealed blocks')
    progress = db.execute('SELECT lane,cursor,completed,plan FROM progress ORDER BY lane').fetchall()
    check([r[0] for r in progress] == list(range(spec['workers'])) and
          all(n == lanes[lane] and cursor >= count and pin == plan for lane,cursor,n,pin in progress),
          'progress and sealed journal disagree')
    return {'cases':count,'blocks':blocks,'progress_rows':len(progress),'attempt_rows':sum(statuses.values()),
            'attempts_by_status':statuses,'ordered_block_digest':acc.hexdigest(),
            'full_reports':count if full else 0,'full_report_blocks':blocks if full else 0,
            'ordered_full_report_digest':raw_digest.hexdigest() if full else None}


def free_space(path, required):
    check(shutil.disk_usage(path).free >= required + 12*(1024**3),'insufficient space to maintain 12 GiB reserve')


def write_parts(database, destination, size):
    parts = []
    whole = hashlib.sha256()
    with database.open('rb') as source:
        while first := source.read(min(COPY_BLOCK,size)):
            part = destination/f'journal-{len(parts):05d}.sqlite.gz'
            plaintext = hashlib.sha256()
            length = 0
            with part.open('xb') as out, gzip.GzipFile(filename='',mode='wb',fileobj=out,compresslevel=1,mtime=0) as packed:
                buf = first
                while buf:
                    whole.update(buf)
                    plaintext.update(buf)
                    packed.write(buf)
                    length += len(buf)
                    buf = source.read(min(COPY_BLOCK,size-length)) if length < size else b''
            free_space(destination,0)
            stored = part.stat().st_size
            check(0 < stored < PART_LIMIT,'part exceeds publication limit')
            parts.append(dict(name=part.name,raw_bytes=length,raw_sha256=plaintext.hexdigest(),
                              compressed_bytes=stored,sha256=digest(part)))
    return parts,whole.hexdigest()


def unpack(archive, index, destination=None):
    whole = hashlib.sha256()
    length = 0
    for number,p in enumerate(index['parts']):
        check(p['name'] == f'journal-{number:05d}.sqlite.gz' and 0 < p['raw_bytes'] <= 768*1024**2,'invalid part descriptor')
        path = archive/p['name']
        check(path.stat().st_size == p['compressed_bytes'] < PART_LIMIT and digest(path) == p['sha256'],'damaged compressed part')
        plaintext = hashlib.sha256()
        count = 0
        with gzip.open(path,'rb') as src:
            while buf := src.read(COPY_BLOCK):
                count += len(buf)
                check(count <= p['raw_bytes'],'unexpected decoded length')
                whole.update(buf)
                plaintext.update(buf)
                if destination is not None:
                    destination.write(buf)
        check(count == p['raw_bytes'] and plaintext.hexdigest() == p['raw_sha256'],'damaged raw part')
        length += count
    check(index['parts'] and length == index['snapshot_bytes'] and whole.hexdigest() == index['snapshot_sha256'],
          'restored bytes do not match the closed snapshot')


def checked_files(dir_, mode, manifest_pin, audit_pin):
    check(digest(dir_/'manifest.json') == manifest_pin and digest(dir_/'audit.json') == audit_pin,'manifest or audit file changed')
    spec = json.loads((dir_/'manifest.json').read_bytes())
    report = json.loads((dir_/'audit.json').read_bytes())
    return expected_cases(mode,spec),spec,report


def pack(args, staging):
    src, dest = args.run.resolve(strict=True), staging/'bundle'
    path = src/'journal.sqlite'
    pin = args.manifest_sha256
    check(digest(src/'manifest.json') == pin and digest(args.audit) == args.audit_sha256,'unexpected source manifest or audit')
    check(1 <= args.part_kib <= 768*1024,'raw part size outside limits')
    dest.mkdir()
    shutil.copyfile(src/'manifest.json',dest/'manifest.json')
    shutil.copyfile(args.audit,dest/'audit.json')
    count,spec,report = checked_files(dest,args.mode,pin,args.audit_sha256)
    # A read transaction pins the main pages even if SQLite uses WAL. With a nonempty WAL use the backup API.
    with closing(ro(path)) as live:
        live.execute('BEGIN')
        data_schema(live,spec)
        pages = live.execute('PRAGMA page_count').fetchone()[0]*live.execute('PRAGMA page_size').fetchone()[0]
        wal = Path(str(path)+'-wal')
        direct = not wal.exists() or wal.stat().st_size == 0
        free_space(staging, (1 if direct else 2)*pages + pages//100 + 32*1024**2)
        if direct:
            snapshot = path
        else:
            snapshot = staging/'snapshot.sqlite'
            with closing(sqlite3.connect(snapshot)) as fresh:
                live.backup(fresh,pages=2048)
                fresh.execute('PRAGMA journal_mode=DELETE')
        with closing(ro(snapshot)) as frozen:
            frozen.execute('BEGIN')
            check(frozen.execute('PRAGMA quick_check').fetchall() == [('ok',)],'SQLite snapshot failed quick_check')
            inventory = ledger_inventory(frozen,pin,count,spec,report)
        before = snapshot.stat()
        parts,whole = write_parts(snapshot,dest,args.part_kib*1024)
        after = snapshot.stat()
        check((before.st_mtime_ns,before.st_size)==(after.st_mtime_ns,after.st_size),'snapshot changed during export')
        if direct:
            check(not wal.exists() or wal.stat().st_size == 0,'WAL changed while exporting a closed journal')
    index = dict(format='metabom-public-journal/1',mode=args.mode,manifest_sha256=pin,audit_sha256=args.audit_sha256,
                 snapshot_sha256=whole,snapshot_bytes=snapshot.stat().st_size,inventory=inventory,parts=parts)
    # Reread compressed output before sealing it. No second uncompressed export is required.
    unpack(dest,index)
    (dest/'index.json').write_text(json.dumps(index,indent=2)+'\n',encoding='utf-8')
    return dest, {'index_sha256':digest(dest/'index.json'),'snapshot_sha256':whole,'parts':len(parts),'inventory':inventory}


def restore(args, staging):
    root = args.archive.resolve(strict=True)
    check(digest(root/'index.json') == args.index_sha256,'unexpected release index')
    index = json.loads((root/'index.json').read_bytes())
    check(index['format']=='metabom-public-journal/1','unknown release format')
    pin=index['manifest_sha256']
    count,spec,report=checked_files(root,index['mode'],pin,index['audit_sha256'])
    free_space(staging,index['snapshot_bytes'])
    dest = staging/'restored'
    dest.mkdir()
    for name in ('manifest.json','audit.json'):
        shutil.copyfile(root/name,dest/name)
    with (dest/'journal.sqlite').open('xb') as f:
        unpack(root,index,f)
    with closing(ro(dest/'journal.sqlite')) as db:
        check(db.execute('PRAGMA quick_check').fetchall() == [('ok',)],'restored database failed integrity check')
        inventory = ledger_inventory(db,pin,count,spec,report)
        check(inventory == index['inventory'],'restored inventory differs')
    return dest,{'snapshot_sha256':digest(dest/'journal.sqlite'),'parts':len(index['parts']),'inventory':inventory}


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    sub=cli.add_subparsers(dest='action',required=True)
    packer=sub.add_parser('pack')
    packer.add_argument('run',type=Path)
    packer.add_argument('--audit',type=Path,required=True)
    packer.add_argument('--manifest-sha256',required=True)
    packer.add_argument('--audit-sha256',required=True)
    packer.add_argument('--mode',choices=['full','private-pilot'],default='full')
    packer.add_argument('--part-kib',type=int,default=512*1024)
    reader=sub.add_parser('restore')
    reader.add_argument('archive',type=Path)
    reader.add_argument('--index-sha256',required=True)
    for child in (packer,reader):
        child.add_argument('--out',type=Path,required=True)
    args=cli.parse_args()
    out=args.out.resolve()
    check(not out.exists(),'output must be a new directory')
    with tempfile.TemporaryDirectory(prefix='.meta-bom-pack-',dir=out.parent) as tmp:
        artifact,report = (pack if args.action=='pack' else restore)(args,Path(tmp))
        check(not out.exists(),'output appeared while preparing data')
        artifact.rename(out)
    print(json.dumps(report,indent=2))


if __name__ == '__main__':
    main()
