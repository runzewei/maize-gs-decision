"""Explicit B73 assembly resources shared by the UI and pipeline launcher."""
from __future__ import annotations

from pathlib import Path

VERSIONS = ('v3', 'v4', 'v5')
FILES = {
    'v3': ('B73_RefGen_v3.fa', 'geno_annotation_v3.gff3',
           'GENE2GO_RefGen_v3.tsv', 'GENE2KEGG_RefGen_v3.tsv'),
    'v4': ('B73v4/B73v4.fa', 'B73v4/B73v4_Zm00001d.2.gff3.gz',
           'GENE2GO_RefGen_v4.tsv', 'GENE2KEGG_RefGen_v4.tsv'),
    'v5': ('B73v5/B73v5.fa', 'B73v5/B73v5_Zm00001eb.1.gff3.gz',
           'GENE2GO_RefGen_v5.tsv', 'GENE2KEGG_RefGen_v5.tsv'),
}


def paths(root: Path, version: str) -> dict[str, Path]:
    if version not in FILES:
        raise ValueError(f'不支持的 B73 参考版本：{version}；请选择 v3、v4 或 v5')
    fasta, gff, go, kegg = FILES[version]
    ref = root / '00_input/reference'
    return {
        'fasta': ref / fasta,
        'gff3': ref / gff,
        'gene2go': ref / 'functional_annotation' / go,
        'gene2kegg': ref / 'functional_annotation' / kegg,
    }


def missing(root: Path, version: str) -> list[Path]:
    return [path for path in paths(root, version).values()
            if not path.is_file() or path.stat().st_size == 0]


def available(root: Path) -> list[str]:
    """Offer only assemblies with complete analysis resources; no liftover implied."""
    return [version for version in VERSIONS if not missing(root, version)]
