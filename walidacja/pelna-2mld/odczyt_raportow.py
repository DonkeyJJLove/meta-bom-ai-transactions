"""Decode full report blocks using the codec pinned by the independently frozen manifest."""
from functools import lru_cache
import hashlib
from pathlib import Path
from types import ModuleType
import zlib


FULL_SCHEMAS = {'full-m7-lab/2-full':'jsonl-zlib9','full-m7-lab/3-full':'mbom-semantic-v1'}
CODEC = 'walidacja/pelna-2mld/kompresja-pokwitowan/kodek.py'


@lru_cache(maxsize=4)
def checked_decoder(pin):
    path = Path(__file__).resolve().parent / 'kompresja-pokwitowan' / 'kodek.py'
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != pin:
        raise ValueError('installed full-report decoder differs from independently pinned source')
    module = ModuleType('pinned_report_codec')
    module.__file__ = str(path)
    exec(compile(source,str(path),'exec'),module.__dict__)
    return module.unpack


def zlib_bytes(value):
    decoder=zlib.decompressobj()
    result=decoder.decompress(value)+decoder.flush()
    if not decoder.eof or decoder.unused_data:
        raise ValueError('truncated or excess bytes in report block')
    return result


def report_decoder(manifest):
    codec = FULL_SCHEMAS[manifest['schema']]
    archive={'table':'raw_reports','codec':codec,'digest':'sha256(uncompressed-jsonl)','framing':'canonical-json+LF'}
    if manifest.get('retain_all_reports') is not True or manifest.get('report_archive') != archive:
        raise ValueError('invalid full retention manifest')
    unpack = zlib_bytes if codec=='jsonl-zlib9' else checked_decoder(manifest['source_pins'][CODEC])
    return codec,unpack
