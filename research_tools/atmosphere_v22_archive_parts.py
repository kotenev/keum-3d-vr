"""Split or reconstruct an unchanged evidence archive with checked SHA-256 parts."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import tempfile


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def preserve(path, raw):
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError('Refusing to overwrite different evidence: ' + str(path))
    else:
        with path.open('xb') as stream:
            stream.write(raw)


def split_archive(source, manifest_path, part_bytes=8_000_000):
    source, manifest_path = Path(source), Path(manifest_path)
    if type(part_bytes) is not int or not 1 <= part_bytes <= 12_000_000:
        raise ValueError('part_bytes must be an integer from 1 to 12,000,000')
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    parts, total, digest = [], 0, hashlib.sha256()
    with source.open('rb') as stream:
        while raw := stream.read(part_bytes):
            filename = source.name + '.part' + str(len(parts) + 1).zfill(3)
            preserve(manifest_path.parent / filename, raw)
            parts.append({'path': filename, 'bytes': len(raw), 'sha256': sha(raw)})
            total += len(raw)
            digest.update(raw)
    if not parts:
        raise ValueError('Cannot split an empty evidence archive')
    manifest = {
        'schema': 'keum.archive-parts.v1',
        'archive': {'path': source.name, 'bytes': total, 'sha256': digest.hexdigest()},
        'parts': parts,
        'maximum_part_bytes': part_bytes,
        'reconstruction': 'Concatenate the listed part bytes in their listed order',
        'splitter_sha256': sha(Path(__file__).read_bytes()),
        'original_archive_bytes_changed': False,
    }
    preserve(manifest_path, (json.dumps(manifest, indent=2, allow_nan=False) + '\n').encode())
    verify_parts(manifest_path)
    return manifest


def verify_parts(manifest_path, output=None):
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_bytes())
    if manifest.get('schema') != 'keum.archive-parts.v1':
        raise ValueError('Unknown archive-parts schema')
    parts = manifest['parts']
    if not isinstance(parts, list) or not parts:
        raise ValueError('Parts must be a nonempty ordered list')
    digest, total, seen = hashlib.sha256(), 0, set()
    # A spooled file avoids writing an unverified archive to its final path.
    with tempfile.TemporaryFile() as staging:
        for part in parts:
            name = part['path']
            if not isinstance(name, str) or name in ('', '.', '..') or Path(name).name != name or name in seen:
                raise ValueError('Invalid or duplicate archive-part path')
            seen.add(name)
            raw = (manifest_path.parent / name).read_bytes()
            if type(part['bytes']) is not int or len(raw) != part['bytes'] or sha(raw) != part['sha256']:
                raise ValueError('Archive part hash or size mismatch: ' + name)
            total += len(raw)
            digest.update(raw)
            staging.write(raw)
        archive = manifest['archive']
        if type(archive['bytes']) is not int or total != archive['bytes'] or digest.hexdigest() != archive['sha256']:
            raise ValueError('Reconstructed archive hash or size mismatch')
        if output is not None:
            output = Path(output)
            output.parent.mkdir(parents=True, exist_ok=True)
            staging.seek(0)
            if output.exists():
                with output.open('rb') as existing:
                    while raw := staging.read(1_048_576):
                        if existing.read(len(raw)) != raw:
                            raise ValueError('Existing output differs from verified archive')
                    if existing.read(1):
                        raise ValueError('Existing output is longer than verified archive')
            else:
                with output.open('xb') as destination:
                    while raw := staging.read(1_048_576):
                        destination.write(raw)
    return {'verified': True, 'archive': archive, 'parts_verified': len(parts),
            'bytes_changed': False, 'output': str(output) if output is not None else None}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    split = commands.add_parser('split')
    split.add_argument('--source', type=Path, required=True)
    split.add_argument('--manifest', type=Path, required=True)
    split.add_argument('--part-bytes', type=int, default=8_000_000)
    verify = commands.add_parser('verify')
    verify.add_argument('--manifest', type=Path, required=True)
    verify.add_argument('--output', type=Path)
    args = parser.parse_args(argv)
    if args.command == 'split':
        result = split_archive(args.source, args.manifest, args.part_bytes)
        print(json.dumps({'archive': result['archive'], 'parts_written': len(result['parts'])}))
    else:
        print(json.dumps(verify_parts(args.manifest, args.output)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
