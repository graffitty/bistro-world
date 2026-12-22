"""Extract the official source archive for either scene exporter."""
import hashlib
import json
from pathlib import Path
import shutil
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]


def extract(build):
    config = json.loads((ROOT / 'pipeline.json').read_text())
    archive = ROOT / config['archive']
    with archive.open('rb') as source:
        digest = hashlib.file_digest(source, 'sha256').hexdigest()
    destination = ROOT / '.build' / 'source'
    destination.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as z:
        for member in z.infolist():
            target = (destination / member.filename).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise ValueError(f'Unsafe archive path: {member.filename}')
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                crc = 0
                if target.exists() and target.stat().st_size == member.file_size:
                    with target.open('rb') as existing:
                        for block in iter(lambda: existing.read(1024*1024), b''):
                            crc = zlib.crc32(block, crc)
                    if crc == member.CRC:
                        continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(member) as source, target.open('wb') as out:
                    shutil.copyfileobj(source, out)
    (build / 'source.json').write_text(json.dumps({'archive': config['archive'], 'sha256': digest,
        'sources': config['sources']}, indent=2) + '\n')
