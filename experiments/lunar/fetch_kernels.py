"""Explicit one-time acquisition of the five pinned NAIF files.

Run from the repository root after installing experiments/lunar/requirements.txt.
    python -m experiments.lunar.fetch_kernels --kernels build/lunar/kernels
    python -m experiments.lunar.fetch_kernels --kernels build/lunar/kernels --verify

The second command is offline. The scientific solver never invokes this module.
DE421 and IERS data files may be supplied by the two pinned data packages.
Each new file is checked before installation. Conflicting files are never replaced.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from http.client import HTTPException
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import build_opener, HTTPRedirectHandler

from . import jpl


class _DirectOnly(HTTPRedirectHandler):
    """The five manifest URLs are complete, no redirect is needed."""

    def redirect_request(self, *args, **kwargs):
        return None


def _download(folder: Path, name: str):
    url, expected = jpl.KERNELS[name]
    if not url.startswith('https://naif.jpl.nasa.gov/pub/naif/generic_kernels/'):
        raise ValueError(f'No direct NAIF source for {name}')
    pending = None
    try:
        # Keep the temporary file on the same filesystem for atomic publication.
        with NamedTemporaryFile(dir=folder, prefix='.llr-', delete=False) as out:
            pending = Path(out.name)
            digest = sha256()
            with build_opener(_DirectOnly()).open(url, timeout=90) as response:
                if response.status != 200 or response.geturl() != url:
                    raise ValueError(f'Unexpected HTTP response for {name}')
                for block in iter(lambda: response.read(1024*1024), b''):
                    if out.tell() + len(block) > 64*1024**2:
                        raise ValueError(f'Unexpectedly large response for {name}')
                    digest.update(block)
                    out.write(block)
        if digest.hexdigest() != expected:
            raise ValueError(f'Downloaded SHA-256 mismatch for {name}')
        # No overwrite, including in the event of another concurrent download.
        try:
            os.link(pending, folder / name)
        except FileExistsError:
            jpl._checked(folder, name)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def prepare(folder: Path, *, verify=False):
    """Check all existing inputs first, then acquire missing NAIF files only."""
    folder = Path(folder)
    missing = []
    for name, (url, _) in jpl.KERNELS.items():
        local = folder / name
        if local.is_symlink():
            raise ValueError(f'Refusing symbolic link: {local}')
        if verify or local.exists() or not url.startswith(jpl.NAIF):
            print('Verified', jpl._checked(folder, name), flush=True)
        else:
            missing.append(name)
    if missing:
        folder.mkdir(parents=True, exist_ok=True)
    for name in missing:
        print('Downloading', jpl.KERNELS[name][0], flush=True)
        _download(folder, name)
        print('Verified', jpl._checked(folder, name), flush=True)
    print(f'{len(jpl.KERNELS)} inputs verified, {len(missing)} downloaded.')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument('--kernels', type=Path, required=True, help='Local directory for the NAIF files')
    cli.add_argument('--verify', action='store_true', help='Only verify existing local inputs without network access')
    args = cli.parse_args()
    try:
        prepare(args.kernels, verify=args.verify)
    except (OSError, ValueError, HTTPException) as exc:
        cli.exit(1, f'Kernel verification failed: {exc}\n')
