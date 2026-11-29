"""Independent archive audit for metabom-semantic-cpu-v1. Reads only public source pins and result files."""
import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import struct

FIELDS = ('source', 'target', 'beneficiary', 'amount', 'currency', 'fee', 'max_debit', 'expires_at')
ROW = struct.Struct('>QBBBB')
SOURCES = {
    'comparison_sha256':'758a9903cc5c14d41e439ffc01597f2a8f2981bda44c3bfe9ee202af5e5c9da1',
    'campaign_sha256':'a88184e28442c3b54feea033b96e3ff3993aa94f37f8f955e636e98f88bfe603',
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def masks(cid, layer):
    h = hashlib.sha256(cid.to_bytes(8,'big')).digest()
    first = h[0]%8
    second = (first+1+h[1]%7)%8
    a,b = 2**first,2**second
    several = a|b|h[2]
    if layer <= 3:
        return 0,0
    if layer < 7:
        return (several if layer==6 else a),0
    if layer < 10:
        return 0,(several if layer==9 else a)
    if layer == 10:
        return a,a
    if layer == 11:
        return several,several
    if layer == 12:
        return a,b
    if layer == 13:
        left = sum(2**((h[3]+i)%8) for i in range(4))
        return left,255-left
    if layer == 14:
        third = (second+1)%8
        if third == first:
            third = (third+1)%8
        return a|b,a|2**third
    return 255,255


def outcomes(hist):
    counts=Counter()
    by_field={f:Counter() for f in FIELDS}
    for (q,w,actual,writer),n in hist.items():
        union=q|w
        counts['expected_deny' if union else 'expected_pass']+=n
        counts['true_deny' if actual and union else 'false_deny' if actual else 'false_pass' if union else 'true_pass']+=n
        counts['exact_cases']+=n*(union==actual and w==writer)
        counts['incorrect_field_union']+=n*(union!=actual)
        counts['incorrect_writer_attribution']+=n*(w!=writer)
        counts['expected_writer_eligible']+=n*bool(w)
        counts['observed_writer_eligible']+=n*bool(writer)
        for i,field in enumerate(FIELDS):
            bit=1<<i
            by_field[field]['request_changed']+=n*bool(q&bit)
            for label,planned,found in [('union',union,actual),('writer',w,writer)]:
                truth,obs=bool(planned&bit),bool(found&bit)
                group=('true_positive' if obs else 'false_negative') if truth else ('false_positive' if obs else 'true_negative')
                by_field[field][label+'_'+group]+=n
    fields={}
    for field,values in by_field.items():
        fields[field]=dict(request_changed=values['request_changed'])
        for kind in ('union','writer'):
            for cell in ('true_positive','true_negative','false_positive','false_negative'):
                fields[field][kind+'_'+cell]=values[kind+'_'+cell]
    for key in ('true_pass','true_deny','false_pass','false_deny'):
        counts.setdefault(key,0)
    return counts,fields


def audit(path, smoke=False):
    manifest_data=(path/'manifest.json').read_bytes()
    manifest=json.loads(manifest_data)
    p=manifest['plan']
    n,size=p['count'],p['shard_size']
    require(p['protocol']=='metabom-semantic-cpu-v1' and p['row_format']=='>QBBBB' and list(FIELDS)==p['fields'],
            'wrong binary contract')
    for key,pin in SOURCES.items():
        require(p[key]==pin,'unrecognized source '+key)
    require(0<n<=2**32 and 1<=size<=n,'bad case or part size')
    if not smoke:
        require((p['seed'],n,size)==('moon-cpu-semantic-v1',2_000_000,50_000),'wrong full-scale plan')
    seed=hashlib.sha256(p['seed'].encode()).digest()
    offset,step=struct.unpack('>QQ',seed[:16])
    step|=1
    require((offset,step)==(p['id_offset'],p['id_step']),'wrong identity sequence')
    hist=Counter()
    layers=Counter()
    root=path/'shards'
    used=set()
    for start in range(0,n,size):
        stop=min(n,start+size)
        name=f'{start:010}-{stop:010}'
        archive=root/(name+'.bin.gz')
        declared=json.loads((root/(name+'.json')).read_bytes())
        require((declared['start'],declared['stop'],declared['rows'])==(start,stop,stop-start),'shard range')
        packed=archive.read_bytes()
        data=gzip.decompress(packed)
        require(sha(packed)==declared['compressed_sha256'] and sha(data)==declared['raw_sha256'],'shard digest mismatch')
        require(len(data)==(stop-start)*ROW.size,'shard length')
        used.add(archive.name)
        # The odd step gives an injective mapping of these distinct ordinals modulo 2**64.
        for i,(cid,q,w,actual,writer) in enumerate(ROW.iter_unpack(data),start):
            require(cid==(offset+step*i)%(2**64),'wrong identity or duplicate')
            layer=i%16
            require((q,w)==masks(cid,layer),'intervention inconsistent with seed and layer')
            hist[q,w,actual,writer]+=1
            layers[layer]+=1
    require(used=={f.name for f in root.glob('*.bin.gz')},'duplicate or additional shard')
    counts,fields=outcomes(hist)
    reported=json.loads((path/'summary.json').read_bytes())
    require(reported['complete'] is True and reported['requested']==n and reported['counts']['complete']==sum(hist.values())==n,
            'missing cases in summary')
    require(reported['field_comparison_opportunities']==16*n and reported['opportunities_per_role_per_field']==n,
            'wrong reported denominator')
    for key in ('true_pass','true_deny','false_pass','false_deny','exact_cases','incorrect_field_union',
                'incorrect_writer_attribution','expected_writer_eligible','observed_writer_eligible','expected_pass','expected_deny'):
        require(counts[key]==reported['counts'][key],'disagrees with summary: '+key)
    require([layers[i] for i in range(16)]==reported['counts']['layer_cases'],'disagrees with summary layers')
    for i,f in enumerate(FIELDS):
        entry=fields[f]
        require(reported['counts']['request_changes'][i]==entry['request_changed'],'request changes')
        for key in ('writer','union'):
            require(reported['counts'][key+'_changes'][i]==entry[key+'_true_positive']+entry[key+'_false_negative'],
                    'role-specific count differs')
    positive=manifest['positive_control']
    require((positive['complete'],positive['false_pass'],positive['incorrect_writer_attribution'])==(256,24,16),
            'positive-control summary differs from prespecified expectation')
    return {'manifest_sha256':sha(manifest_data),'sources':SOURCES,'plan':p['protocol'],'seed':p['seed'],'parts':len(used),
            'cases':n,'counts':counts,'fields':fields,'layers':dict(sorted(layers.items())),
            'positive_control_reported':{k:positive[k] for k in ('complete','false_pass','incorrect_writer_attribution')},
            'all_exact':counts['exact_cases']==n}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('--smoke',action='store_true',help='allow the same protocol at another sample size or seed')
    args=parser.parse_args()
    result=audit(args.archive,args.smoke)
    print(json.dumps(result,indent=2,sort_keys=True))
    raise SystemExit(0 if result['all_exact'] else 1)
