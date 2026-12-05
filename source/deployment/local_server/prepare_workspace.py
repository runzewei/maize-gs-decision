#!/usr/bin/env python3
"""Copy versioned code and approved seed data into one private UNIX home."""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
from pathlib import Path, PurePosixPath
from zipfile import ZipFile


def copy_seed(source: Path, dest: Path, *, shared_reference: bool = False) -> None:
    if not source.is_dir():
        raise FileNotFoundError(source)
    marker = dest / '.maizegs_seed_complete'
    if marker.exists():
        return
    def ignore(directory: str, names: list[str]) -> set[str]:
        return {'reference'} if shared_reference and Path(directory) == source and 'reference' in names else set()
    shutil.copytree(source, dest, dirs_exist_ok=True, symlinks=False,
                    ignore=ignore if shared_reference else None)
    marker.touch()


def link_shared(source: Path, dest: Path) -> None:
    if not source.is_dir():
        raise FileNotFoundError(source)
    if dest.is_symlink():
        if dest.resolve() != source.resolve():
            raise RuntimeError(f'Unexpected shared link: {dest}')
    elif dest.exists():
        raise RuntimeError(f'Expected shared link, found existing path: {dest}')
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.symlink_to(source.resolve(), target_is_directory=True)


def link_reference(seed_inputs: Path, input_dir: Path) -> None:
    """Expose administrator-approved reference data without copying large genomes."""
    source = seed_inputs / 'reference'
    if not source.is_dir():
        return
    dest = input_dir / 'reference'
    if not dest.exists() and not dest.is_symlink():
        link_shared(source, dest)
        return
    if dest.is_symlink():
        link_shared(source, dest)
        return
    # Older workspaces already copied v3. Add only absent v4/v5 resources.
    for version in ('B73v4', 'B73v5'):
        target = source / version
        link = dest / version
        if target.is_dir() and not link.exists() and not link.is_symlink():
            link_shared(target, link)
    functional = source / 'functional_annotation'
    local_functional = dest / 'functional_annotation'
    if functional.is_dir():
        local_functional.mkdir(exist_ok=True)
        for version in ('v4', 'v5'):
            for prefix in ('GENE2GO', 'GENE2KEGG'):
                name = f'{prefix}_RefGen_{version}.tsv'
                target = functional / name
                link = local_functional / name
                if target.is_file() and not link.exists() and not link.is_symlink():
                    link.symlink_to(target.resolve())


def prepare(home: Path, archive: Path, seed_inputs: Path, seed_index: Path,
            papers: Path, model: Path) -> None:
    if home.is_symlink():
        raise RuntimeError('User home must not be a symlink')
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    home.chmod(0o700)
    app = home / 'app'
    app.mkdir(mode=0o700, exist_ok=True)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    marker = app / '.maizegs_source_sha256'
    if not marker.exists() or marker.read_text().strip() != digest:
        with ZipFile(archive) as release:
            for item in release.infolist():
                name = PurePosixPath(item.filename)
                if name.is_absolute() or '..' in name.parts:
                    raise RuntimeError(f'Unsafe source archive entry: {item.filename}')
                if item.is_dir():
                    continue
                target = app.joinpath(*name.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                # The archive is created by package_source.py and contains code,
                # never private runs, uploaded inputs, passwords, or certificates.
                with release.open(item) as src, target.open('wb') as dst:
                    shutil.copyfileobj(src, dst)
        marker.write_text(digest + '\n')
    for folder in ('runs', 'results'):
        (app / folder).mkdir(exist_ok=True)
    copy_seed(seed_inputs, app / '00_input', shared_reference=True)
    link_reference(seed_inputs, app / '00_input')
    copy_seed(seed_index, app / 'knowledge' / 'vector_db')
    link_shared(papers, app / 'knowledge' / 'papers')
    link_shared(model, app / 'models' / 'bge-m3')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ('home', 'archive', 'seed-inputs', 'seed-index', 'papers', 'model'):
        parser.add_argument('--' + name, required=True, type=Path)
    args = parser.parse_args()
    prepare(args.home, args.archive, args.seed_inputs, args.seed_index,
            args.papers, args.model)
