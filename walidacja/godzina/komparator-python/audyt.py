"""Independently read all emitted two-byte results, verify the journal, and round-trip ZIP64."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import time
import zipfile

ROWS = 10_000_000
# Eight columns in the deployed comparator, represented here independently.
# Each pair is the union of differences and the subset presented by the writer.
EXPECTED = bytes.fromhex('0000 0000 0000 0000 4040 8080 0202 0101 0404 1010 2020 0808 8000 0000 0000 0000')


def file_sha(path):
    digest=sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(4*1024*1024),b''): digest.update(block)
    return digest.hexdigest()


def atomic_json(p, value):
    if p.exists():raise FileExistsError(p)
    tmp=p.with_suffix('.new')
    with tmp.open('x',encoding='utf8',newline='\n') as f:
        json.dump(value,f,indent=2,ensure_ascii=False)
        f.write('\n');f.flush();os.fsync(f.fileno())
    os.replace(tmp,p)


def verify_one(source, idx, global_output, cutoff, expected):
    name=f'{idx:03}'
    log=source/'dzienniki'/(name+'.jsonl')
    result=source/'dzienniki'/(name+'.json')
    output=source/'wyniki'/(name+'.bin')
    proof=json.loads(result.read_bytes())
    if proof['raw_input_sha256']!=expected or proof['shard']!=idx:
        raise ValueError(f'{name}: input provenance')
    digest=sha256(); count=before=changes=writer=total_chunks=0
    with output.open('rb') as data,log.open('rb') as records:
        for row in records:
            r=json.loads(row);n=r['stop']-r['start']
            if r['start']!=idx*ROWS+count or not 0<n<=65536 or count+n>ROWS:
                raise ValueError(f'{name}: overlapping or missing index')
            block=data.read(2*n)
            if len(block)!=2*n or sha256(block).hexdigest()!=r['result_sha256']:
                raise ValueError(f'{name}: result block hash or length')
            pos=2*(count%16)
            oracle=(EXPECTED*((pos+len(block)+31)//32))[pos:pos+len(block)]
            if oracle!=block:raise ValueError(f'{name}: wrong mask within [{count},{count+n})')
            changes+=n-block[::2].count(0)
            writer+=n-block[1::2].count(0)
            timely=r['finished_unix']<cutoff
            if timely!=r['before_deadline']:raise ValueError('deadline marker')
            if timely:before+=n
            count+=n;total_chunks+=1;digest.update(block);global_output.update(block)
        if data.read(1):raise ValueError(f'{name}: trailing bytes')
    profiles=[count//16+int(p<count%16) for p in range(16)]
    if (count!=proof['rows'] or profiles!=proof['profiles'] or any(proof['incorrect'])
        or digest.hexdigest()!=proof['actual_output_sha256']):
        raise ValueError(f'{name}: reported totals differ')
    return dict(shard=idx,rows=count,within_deadline=before,changed=changes,writer_changed=writer,
                request_only_changed=changes-writer,unchanged=count-changes,blocks=total_chunks,
                masks_sha256=digest.hexdigest(),input_sha256=expected,profiles=profiles)


def run(args):
    source=args.run
    plan=json.loads((source/'plan.json').read_bytes())
    summary=json.loads((source/'wynik.json').read_bytes())
    if plan['pilot'] or plan['shards']!=200 or plan['rows_per_shard_target']!=ROWS:
        raise ValueError('expected production plan')
    manifest=args.input_manifest.read_bytes()
    if sha256(manifest).hexdigest()!=plan['input_shards_pin']:raise ValueError('input manifest pin')
    pieces=[line.split() for line in manifest.decode().splitlines()]
    if len(pieces)!=200 or any(name!=f'{i:03}.bin' for i,(_,name) in enumerate(pieces)):raise ValueError('input list')
    cutoff=datetime.fromisoformat(plan['window']['end_utc'].replace('Z','+00:00')).timestamp()
    global_output=sha256()
    rows=[verify_one(source,i,global_output,cutoff,pieces[i][0]) for i in range(200) if (source/'dzienniki'/f'{i:03}.json').exists()]
    fields=('rows','within_deadline','changed','writer_changed','request_only_changed','unchanged','blocks')
    totals={key:sum(x[key] for x in rows) for key in fields}
    if (summary['actual_completed_durable']!=totals['rows'] or totals['within_deadline']!=summary['completed_blocks_within_deadline']
        or len(list((source/'wyniki').glob('*.bin')))!=len(rows)):
        raise ValueError('inconsistent completion or incomplete shard journals')
    stamp=lambda:datetime.now(timezone.utc).isoformat()
    report={'host':platform.node(),'verified_at':stamp(),'result_sha256_in_index_order':global_output.hexdigest(),
            'verified_shards':len(rows),'totals':totals,'complete':totals['within_deadline']==2_000_000_000 and len(rows)==200,
            'profiles':[sum(x['profiles'][p] for x in rows) for p in range(16)],'shards':rows,
            'source_pin':plan['source_pin'],'runner_pin':plan['script_pin'],'audit_pin':file_sha(Path(__file__)),
            'producer_manifest_sha256':file_sha(source/'plan.json')}
    args.out.mkdir(exist_ok=False,parents=True)
    atomic_json(args.out/'odczyt.json',report)
    names=[p for p in sorted(source.rglob('*')) if p.is_file()]
    zip_path=args.out/'komparator-moon-wyniki.zip'
    # Every byte is preserved, including each two-byte return and its block digest.
    with zipfile.ZipFile(zip_path,'x',zipfile.ZIP_DEFLATED,compresslevel=1,allowZip64=True) as z:
        for p in names:z.write(p,p.relative_to(source).as_posix())
        z.write(args.out/'odczyt.json','odczyt.json')
    with zipfile.ZipFile(zip_path,'r') as z:
        if len(z.namelist())!=len(names)+1:raise ValueError('archive entry count')
        for ix,row in enumerate(rows):
            digest=sha256()
            with z.open(f'wyniki/{row["shard"]:03}.bin') as f:
                for block in iter(lambda:f.read(4*1024*1024),b''):digest.update(block)
            if digest.hexdigest()!=row['masks_sha256']:raise ValueError('ZIP result differs')
        for p in [p for p in names if p.parent.name!='wyniki']:
            if sha256(z.read(p.relative_to(source).as_posix())).hexdigest()!=file_sha(p):
                raise ValueError('ZIP journal differs')
        if sha256(z.read('odczyt.json')).hexdigest()!=file_sha(args.out/'odczyt.json'):
            raise ValueError('ZIP audit differs')
        sizes=sum(x.file_size for x in z.infolist())
    archive=dict(checked_at=stamp(),sha256=file_sha(zip_path),bytes=zip_path.stat().st_size,
                 original_file_bytes=sizes,full_result_bytes=2*totals['rows'],
                 verified_entries=len(names)+1,roundtrip_all_entries=True)
    atomic_json(args.out/'archiwum.json',archive)
    print(json.dumps({'totals':totals,'archive':archive}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--input-manifest',type=Path,required=True)
    run(parser.parse_args())
