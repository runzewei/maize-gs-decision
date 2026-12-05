#!/usr/bin/env python3
"""Fetch an optional local KEGG ID/name table for IDs used by GENE2KEGG.

Run explicitly on a networked academic host. The analysis pipeline itself stays offline.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
IDS = re.compile(r'(?<![A-Za-z0-9])(?:K\d{5}|(?:ko|map)\d{5})(?![A-Za-z0-9])', re.I)

def parse_list(data: str) -> dict[str, str]:
    names = {}
    for line in data.splitlines():
        cells = line.split('\t', 1)
        if len(cells) != 2:
            continue
        ident = cells[0].strip().split(':')[-1]
        label = cells[1].strip()
        if IDS.fullmatch(ident) and label:
            names[ident] = label
            if re.fullmatch(r'(?:map|ko)\d{5}', ident, re.I):
                names['ko'+ident[-5:]] = label
                names['map'+ident[-5:]] = label
    return names

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mapping', type=Path, default=ROOT/'00_input/reference/functional_annotation/GENE2KEGG_RefGen_v3.tsv')
    parser.add_argument('--out', type=Path, default=ROOT/'00_input/reference/functional_annotation/KEGG_ID_TO_NAME.tsv')
    args = parser.parse_args()
    if not args.mapping.is_file():
        parser.error(f'GENE2KEGG file not found: {args.mapping}')
    needed = set(IDS.findall(args.mapping.read_text(encoding='utf-8', errors='replace')))
    if not needed:
        parser.error('No KEGG identifiers found in the mapping file')
    names = {}
    for database in ('ko', 'pathway'):
        with urlopen(f'https://rest.kegg.jp/list/{database}', timeout=120) as response:
            names.update(parse_list(response.read().decode('utf-8')))
    rows = [(ident, names[ident]) for ident in sorted(needed) if ident in names]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.out.with_suffix(args.out.suffix+'.tmp')
    temporary.write_text(''.join(f'{ident}\t{label}\n' for ident, label in rows), encoding='utf-8')
    temporary.replace(args.out)
    print(f'{args.out}: {len(rows)}/{len(needed)} identifiers named')

if __name__ == '__main__':
    main()
