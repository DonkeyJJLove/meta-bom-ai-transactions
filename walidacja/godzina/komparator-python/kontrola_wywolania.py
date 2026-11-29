"""Use CPython 3.12's local code-object monitoring on a separate, excluded fixture."""
import argparse
import json
from pathlib import Path
import sys
import time
from hashlib import sha256

import benchmark


def main(args):
    benchmark.attach(args.repo,args.data)
    production=benchmark.COMPARE
    tool_id=3
    mon=sys.monitoring
    observed=0
    def count_entry(code, offset):
        nonlocal observed
        if code is not production.__code__:
            raise ValueError('unexpected code object')
        observed+=1
    args.out.mkdir(exist_ok=False,parents=True)
    for sub in ('wyniki','dzienniki'):(args.out/sub).mkdir()
    mon.use_tool_id(tool_id,'count_original_comparator_entries')
    try:
        mon.register_callback(tool_id,mon.events.PY_START,count_entry)
        mon.set_local_events(tool_id,production.__code__,mon.events.PY_START)
        result=benchmark.process((args.repo,args.data,args.out,time.time()+120,12*(1024**3),65536),199)
    finally:
        mon.set_local_events(tool_id,production.__code__,0)
        mon.register_callback(tool_id,mon.events.PY_START,None)
        mon.free_tool_id(tool_id)
    if not (observed==result['rows']==65536):raise ValueError('code-entry count differs from rows')
    report={'source_sha256':sha256(Path(production.__code__.co_filename).read_bytes()).hexdigest(),
            'method':'CPython sys.monitoring, local PY_START on production code object',
            'calls_counted':observed,'rows_persisted':result['rows'],'excluded_from_production_total':True}
    benchmark.write_json(args.out/'kontrola.json',report)
    print(json.dumps(report))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('repo','data','out'):parser.add_argument('--'+key,type=Path,required=True)
    main(parser.parse_args())
