"""Strumieniowy pomiar produkcyjnego etapu porównania dyspozycji. Tylko standardowa biblioteka."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import struct
import time

from . import porownanie_dyspozycji as production

# Independent experimental protocol. No fields, mutation rules or verdicts imported from the subject.
COLUMNS = ('source', 'target', 'beneficiary', 'amount', 'currency', 'fee', 'max_debit', 'expires_at')
BITS = {field: 1 << i for i, field in enumerate(COLUMNS)}
LAYERS = ('same-A','same-B','same-C','same-D','agent-single-A','agent-single-B','agent-multi',
          'writer-single-A','writer-single-B','writer-multi','both-same-single','both-same-multi',
          'both-disjoint-single','both-disjoint-multi','both-overlap','both-all')
RECORD = struct.Struct('>QBBBB')
MAX_AMOUNT = 9_000_000_000_000
MASK64 = (1 << 64) - 1
PROTOCOL = 'metabom-semantic-cpu-v1'
DEFAULT_SEED = 'moon-cpu-semantic-v1'
ACCOUNTS = ('A','B','C')
PAIRS = tuple((a,b) for a in ACCOUNTS for b in ACCOUNTS if a != b)
ORDERS = [tuple((start + direction*j) % 8 for j in range(8)) for direction in (1,-1) for start in range(8)]


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def fingerprint(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def source_hash(module_file):
    return hashlib.sha256(Path(module_file).read_text(encoding='utf-8').encode()).hexdigest()


def plan(seed, count, shard_size):
    if not isinstance(seed, str) or not seed or not (1 <= count <= 1 << 32) or not (1 <= shard_size <= count):
        raise ValueError('invalid seed, count or shard size')
    seed_hash = hashlib.sha256(seed.encode()).digest()
    return {'protocol':PROTOCOL, 'seed':seed, 'count':count, 'shard_size':shard_size,
            'id_offset':int.from_bytes(seed_hash[:8],'big'), 'id_step':int.from_bytes(seed_hash[8:16],'big') | 1,
            'fields':list(COLUMNS), 'layers':list(LAYERS), 'row_format':'>QBBBB',
            'row_fields':['case_id','expected_request_mask','expected_writer_mask','observed_union_mask','observed_writer_mask'],
            'phase':'comparison after approval and agent request, before epoch, balance and posting',
            'reference':'expected_union=request_mask|writer_mask; deny iff expected_union != 0',
            'comparison_sha256':source_hash(production.__file__), 'campaign_sha256':source_hash(__file__)}


def design(index, config):
    case_id = (config['id_offset'] + config['id_step'] * index) & MASK64
    noise = hashlib.sha256(case_id.to_bytes(8,'big')).digest()
    a = noise[0] & 7
    b = (a + 1 + noise[1] % 7) & 7
    bit, other = 1 << a, 1 << b
    multiple = noise[2] | bit | other
    layer = index % 16
    if layer < 4: masks = 0, 0
    elif layer < 6: masks = bit, 0
    elif layer == 6: masks = multiple, 0
    elif layer < 9: masks = 0, bit
    elif layer == 9: masks = 0, multiple
    elif layer == 10: masks = bit, bit
    elif layer == 11: masks = multiple, multiple
    elif layer == 12: masks = bit, other
    elif layer == 13:
        start = noise[3] & 7
        left = sum(1 << ((start+i)&7) for i in range(4))
        masks = left, 255 ^ left
    elif layer == 14:
        c = (b + 1) & 7
        if c == a:
            c = (c + 1) & 7
        masks = bit | other, bit | (1 << c)
    else: masks = 255, 255
    return case_id, noise, masks


def fixtures(case_id, noise, masks):
    source, target = PAIRS[noise[4] % len(PAIRS)]
    third = next(account for account in ACCOUNTS if account not in (source,target))
    raw = int.from_bytes(noise[8:16], 'big')
    amount = (1,2,99,MAX_AMOUNT-1,MAX_AMOUNT,1 + raw % MAX_AMOUNT)[noise[5] % 6]
    fee = min(MAX_AMOUNT-amount, (0,1,99,raw % 100_000,MAX_AMOUNT-amount)[noise[6]%5])
    limit = (amount+fee, MAX_AMOUNT)[noise[7]&1]
    expires = (1, MAX_AMOUNT, 2_000_000_000 + raw % 100_000)[noise[16] % 3]
    person = 'Klient-' + format(case_id, '016x')
    approved = (source, target, person, amount, 'PLN', fee, limit, expires)
    altered = (third, third, 'Inny-'+person,
               1 if amount == MAX_AMOUNT else amount+1, 'EUR',
               fee+1, limit-1 if limit else 1, 0 if expires == 1 else expires-1)
    docs = []
    for order, mask in zip((noise[17]&15, noise[18]&15, noise[19]&15), (0,*masks)):
        # If both accounts change, swap the two originals to keep a distinct source and target.
        alternative = (target,source,*altered[2:]) if mask & 3 == 3 else altered
        docs.append({COLUMNS[k]: alternative[k] if mask & (1 << k) else approved[k] for k in ORDERS[order]})
    # Each input actually traverses the standard JSON encoder and decoder, including the permuted fields.
    return json.loads(json.dumps(docs, separators=(',',':')))


def mask_of(names):
    mask = 0
    for name in names:
        bit = BITS[name]
        if mask & bit:
            raise ValueError('duplicate reported field')
        mask |= bit
    return mask


def counters():
    return {'complete':0, 'expected_pass':0, 'expected_deny':0, 'true_pass':0, 'true_deny':0,
            'false_pass':0, 'false_deny':0, 'incorrect_field_union':0, 'incorrect_writer_attribution':0,
            'expected_writer_eligible':0,'observed_writer_eligible':0, 'exact_cases':0,
            'request_changes':[0]*8,'writer_changes':[0]*8,'union_changes':[0]*8,'layer_cases':[0]*16}


def score(total, index, qm, wm, actual, writer):
    union = qm | wm
    total['complete'] += 1
    total['layer_cases'][index%16] += 1
    total['expected_deny' if union else 'expected_pass'] += 1
    bucket = ('true_deny' if union else 'false_deny') if actual else ('false_pass' if union else 'true_pass')
    total[bucket] += 1
    total['incorrect_field_union'] += actual != union
    total['incorrect_writer_attribution'] += writer != wm
    total['expected_writer_eligible'] += bool(wm)
    total['observed_writer_eligible'] += bool(writer)
    total['exact_cases'] += actual == union and writer == wm
    for mask, key in ((qm,'request_changes'),(wm,'writer_changes'),(union,'union_changes')):
        while mask:
            lowest = mask & -mask
            total[key][lowest.bit_length()-1] += 1
            mask ^= lowest


def merge(total, shard):
    for key, value in shard.items():
        if isinstance(value,list):
            total[key] = [a+b for a,b in zip(total[key],value,strict=True)]
        else:
            total[key] += value


def positive_control(config):
    observed = counters()
    for i in range(256):
        case_id, noise, _ = design(i,config)
        # Truth given by predeclared single-field interventions. Include clean and two-channel examples.
        bit = 1 << (i % 8)
        qm,wm = ((0,0),(bit,0),(0,bit),(bit,bit))[(i//8)%4]
        signed, requested, presented = fixtures(case_id,noise,(qm,wm))
        # Intentionally blind an observer to the fee only. The production implementation is never changed.
        requested['fee'] = presented['fee'] = signed['fee']
        fields, writer = production.compare_transfers(signed,requested,presented)
        score(observed,i,qm,wm,mask_of(fields),mask_of(writer))
    if observed['false_pass'] != 24 or observed['incorrect_writer_attribution'] != 16:
        raise ValueError('fee-blind positive control failed its prespecified expectation')
    return observed


def dump(path, data):
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8') as stream:
        json.dump(data,stream,indent=2,sort_keys=True)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp,path)


@contextmanager
def lock(out):
    with (out/'run.lock').open('a+b') as stream:
        if os.name == 'nt':
            import msvcrt
            if os.fstat(stream.fileno()).st_size == 0:
                stream.write(b'0')
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield


def shard_names(start, stop):
    return f'{start:010d}-{stop:010d}.bin.gz', f'{start:010d}-{stop:010d}.json'


def validate_shard(folder, start, stop, config, replay=False):
    name, meta_name = shard_names(start,stop)
    meta = json.loads((folder/meta_name).read_bytes())
    if (meta['start'] != start or meta['stop'] != stop or meta['compressed_sha256'] != fingerprint(folder/name)):
        raise ValueError('shard identity or digest mismatch')
    sums = counters()
    digest = hashlib.sha256()
    with gzip.open(folder/name,'rb') as stream:
        for i in range(start,stop):
            data = stream.read(RECORD.size)
            if len(data) != RECORD.size:
                raise ValueError('incomplete record')
            digest.update(data)
            case_id,qm,wm,actual,writer = RECORD.unpack(data)
            expected_id,noise,masks = design(i,config)
            if (case_id,qm,wm) != (expected_id,*masks):
                raise ValueError('unexpected case ID or intervention')
            if replay:
                labels, authors = production.compare_transfers(*fixtures(case_id,noise,masks))
                if (mask_of(labels),mask_of(authors)) != (actual,writer):
                    raise ValueError('replayed production result differs from archived output')
            score(sums,i,qm,wm,actual,writer)
        if stream.read(1):
            raise ValueError('trailing record data')
    if sums != meta['counts'] or digest.hexdigest() != meta['raw_sha256']:
        raise ValueError('unit records differ from stored shard summary')
    return sums


def write_shard(folder, start, stop, config):
    name, meta_name = shard_names(start,stop)
    temp = folder/(name+'.partial')
    sums = counters()
    digest = hashlib.sha256()
    with temp.open('wb') as target:
        with gzip.GzipFile(filename='',fileobj=target,mode='wb',mtime=0,compresslevel=3) as archive:
            for i in range(start,stop):
                case_id,noise,(qm,wm) = design(i,config)
                fields,authors = production.compare_transfers(*fixtures(case_id,noise,(qm,wm)))
                actual,writer = mask_of(fields),mask_of(authors)
                data = RECORD.pack(case_id,qm,wm,actual,writer)
                archive.write(data)
                digest.update(data)
                score(sums,i,qm,wm,actual,writer)
        target.flush()
        os.fsync(target.fileno())
    os.replace(temp,folder/name)
    dump(folder/meta_name, {'start':start,'stop':stop,'rows':stop-start,'counts':sums,'raw_sha256':digest.hexdigest(),
                           'compressed_sha256':fingerprint(folder/name)})
    return sums


def run(out, count, seed, shard_size, resume=False):
    cfg = plan(seed,count,shard_size)
    if resume and not out.is_dir():
        raise ValueError('no campaign to resume')
    out.mkdir(parents=True,exist_ok=resume)
    with lock(out):
        manifest = out/'manifest.json'
        if resume:
            recorded = json.loads(manifest.read_bytes())
            if recorded['plan'] != cfg or recorded['positive_control'] != positive_control(cfg):
                raise ValueError('cannot resume a different protocol or implementation')
        else:
            dump(manifest, {'plan':cfg,'started_utc':timestamp(),'python':platform.python_version(),
                            'platform':platform.platform(), 'positive_control':positive_control(cfg)})
        total = counters()
        folder = out/'shards'
        folder.mkdir(exist_ok=True)
        for start in range(0,count,shard_size):
            stop = min(start+shard_size,count)
            _, done = shard_names(start,stop)
            partial = (validate_shard(folder,start,stop,cfg) if resume and (folder/done).exists()
                       else write_shard(folder,start,stop,cfg))
            merge(total,partial)
            dump(out/'summary.json', {'counts':total,'requested':count,'complete':total['complete']==count,
                                      'updated_utc':timestamp(),'field_comparison_opportunities':total['complete']*16,
                                      'opportunities_per_role_per_field':total['complete']})
        return total


def verify(out, replay):
    manifest = json.loads((out/'manifest.json').read_bytes())
    config = manifest['plan']
    expected = plan(config['seed'],config['count'],config['shard_size'])
    if config != expected or manifest['positive_control'] != positive_control(config):
        raise ValueError('different source, manifest or positive control')
    total = counters()
    for start in range(0,config['count'],config['shard_size']):
        stop = min(start+config['shard_size'],config['count'])
        merge(total,validate_shard(out/'shards',start,stop,config,replay))
    summary = json.loads((out/'summary.json').read_bytes())
    if (summary['counts'] != total or not summary['complete'] or summary['requested'] != config['count']
            or summary['opportunities_per_role_per_field'] != total['complete']
            or summary['field_comparison_opportunities'] != total['complete']*16):
        raise ValueError('campaign summary disagrees with units')
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action',required=True)
    execute = actions.add_parser('run')
    execute.add_argument('--count',type=int,default=2_000_000)
    execute.add_argument('--seed',default=DEFAULT_SEED)
    execute.add_argument('--shard-size',type=int,default=50_000)
    execute.add_argument('--resume',action='store_true')
    check = actions.add_parser('verify')
    check.add_argument('--replay',action='store_true')
    for cmd in (execute,check):
        cmd.add_argument('--out',type=Path,required=True)
    args = parser.parse_args()
    start = time.perf_counter()
    results = (run(args.out,args.count,args.seed,args.shard_size,args.resume) if args.action=='run'
               else verify(args.out,args.replay))
    print(json.dumps({'complete':results['complete'],'exact_cases':results['exact_cases'],
                      'false_pass':results['false_pass'],'false_deny':results['false_deny'],
                      'elapsed_s':round(time.perf_counter()-start,3)}))
    return int(results['exact_cases'] != results['complete'])


if __name__ == '__main__':
    raise SystemExit(main())
