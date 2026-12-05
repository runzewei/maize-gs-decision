"""Join an Ensembl Plants BioMart gene export to B73 candidates.

Coordinates from different assemblies remain in separate, labeled columns.
Packaged MaizeGDB crosswalks are used only for unambiguous gene ID matches.
"""
from __future__ import annotations

import csv
import io
import re
from collections import Counter
from pathlib import Path

import pandas as pd

FIELDS = {
    'Gene stable ID': 'biomart_gene_id',
    'Chromosome/scaffold name': 'biomart_chromosome',
    'Gene start (bp)': 'biomart_start_bp',
    'Gene end (bp)': 'biomart_end_bp',
    'Gene name': 'biomart_gene_name',
    'Strand': 'biomart_strand',
    'Gene description': 'biomart_description',
    'Gene type': 'biomart_gene_type',
}
PACKAGED_BIOMART = Path(__file__).resolve().parents[1] / 'knowledge/reference/B73v5_Ensembl_Plants_BioMart.tsv'


def canonical_integer(value: object) -> str:
    """Display integral chromosome/coordinate values without a pandas .0 suffix."""
    if pd.isna(value):
        return ''
    text = str(value).strip()
    match = re.fullmatch(r'(\d+)\.0+', text)
    return match.group(1) if match else text


def normalize_coordinates(frame: pd.DataFrame) -> pd.DataFrame:
    result = frame.copy()
    for column in result.columns:
        if column == 'chromosome' or column.endswith(('_chromosome', '_start_bp', '_end_bp')):
            result[column] = result[column].map(canonical_integer)
    return result


def _raw_crosswalk(rows) -> tuple[pd.DataFrame, set[str]]:
    """Keep only bidirectionally unique links from MaizeGDB raw xrefs."""
    candidates: dict[str, set[str]] = {}
    reverse = Counter()
    for row in rows:
        if len(row) < 2:
            continue
        source_id = row[0].strip().removeprefix('gene:')
        targets = {part.strip() for part in row[1].split(',') if part.strip()}
        if source_id and targets:
            candidates.setdefault(source_id, set()).update(targets)
    for targets in candidates.values():
        for target in targets:
            reverse[target] += 1
    unique = [(source_id, next(iter(targets))) for source_id, targets in candidates.items()
              if len(targets) == 1 and reverse[next(iter(targets))] == 1]
    ambiguous = set(candidates) - {source_id for source_id, _ in unique}
    return pd.DataFrame(unique, columns=['source_gene_id', 'biomart_gene_id']), ambiguous


def packaged_crosswalk(version: str, directory: Path | None = None) -> tuple[pd.DataFrame, set[str]]:
    if version not in {'v3', 'v4'}:
        raise ValueError('内置对应表只支持 v3→v5 或 v4→v5')
    base = directory or Path(__file__).resolve().parents[1] / 'config/reference_maps'
    path = base / f'B73{version}_to_B73v5.tsv'
    with path.open(encoding='utf-8-sig', newline='') as source:
        return _raw_crosswalk(csv.reader(source, delimiter='\t'))


def read_crosswalk(source) -> tuple[pd.DataFrame, set[str]]:
    """Accept either a verified two-column table or the original MaizeGDB xref."""
    if isinstance(source, (str, Path)):
        raw = Path(source).read_bytes()
    else:
        source.seek(0)
        raw = source.read()
    text = raw.decode('utf-8-sig')
    first = text.splitlines()[0] if text.splitlines() else ''
    # MaizeGDB's second TSV field can itself contain many comma-separated IDs.
    delimiter = '\t' if '\t' in first else ','
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    if not rows:
        raise ValueError('对应表为空')
    header = [value.strip() for value in rows[0]]
    if {'source_gene_id', 'biomart_gene_id'} <= set(header):
        old = header.index('source_gene_id'); new = header.index('biomart_gene_id')
        return _raw_crosswalk((row[old], row[new]) for row in rows[1:] if len(row) > max(old, new))
    if len(rows[0]) < 2 or not rows[0][1].strip().startswith('Zm'):
        raise ValueError('对应表需要 source_gene_id、biomart_gene_id 表头，或 MaizeGDB 原始两列 TSV')
    return _raw_crosswalk(rows)


def read_delimited(source) -> pd.DataFrame:
    if isinstance(source, (str, Path)):
        raw = Path(source).read_bytes()
    else:
        source.seek(0)
        raw = source.read()
    text = raw.decode('utf-8-sig')
    header = text.splitlines()[0] if text.splitlines() else ''
    delimiter = '\t' if header.count('\t') > header.count(',') else ','
    return pd.read_csv(io.StringIO(text), sep=delimiter, dtype=str, keep_default_na=False)


def enrich(candidates: pd.DataFrame, snp_genes: pd.DataFrame, biomart: pd.DataFrame,
           assembly: str, crosswalk: pd.DataFrame | None = None,
           source_version: str = 'v3', ambiguous_ids: set[str] | None = None) -> pd.DataFrame:
    required = {'Gene stable ID', 'Chromosome/scaffold name', 'Gene start (bp)', 'Gene end (bp)',
                'Gene name', 'Strand', 'Gene description', 'Gene type'}
    if not required.issubset(biomart.columns):
        raise ValueError('BioMart 导出缺少列：' + ', '.join(sorted(required-set(biomart.columns))))
    if not assembly.strip():
        raise ValueError('必须填写 BioMart 导出所用的参考基因组版本')
    catalog = biomart[list(FIELDS)].rename(columns=FIELDS).copy()
    if (catalog['biomart_gene_id'].astype(str).str.strip() == '').any():
        raise ValueError('BioMart 导出含空 Gene stable ID')
    duplicate = catalog[catalog.duplicated('biomart_gene_id', keep=False)]
    if not duplicate.empty and duplicate.groupby('biomart_gene_id').nunique().gt(1).any(axis=None):
        raise ValueError('BioMart 导出中同一稳定 ID 对应冲突的注释')
    catalog = catalog.drop_duplicates('biomart_gene_id')
    output = candidates.copy()
    output['source_gene_id'] = output['gene_id'].astype(str).str.removeprefix('gene:')
    output['biomart_lookup_id'] = output['source_gene_id']
    output['biomart_match_status'] = 'exact_id'
    if crosswalk is not None:
        if not {'source_gene_id', 'biomart_gene_id'} <= set(crosswalk):
            raise ValueError('跨版本对应表必须包含 source_gene_id、biomart_gene_id')
        mapping = crosswalk[['source_gene_id', 'biomart_gene_id']].drop_duplicates().copy()
        if mapping['source_gene_id'].duplicated().any():
            raise ValueError('跨版本对应表中一个旧 ID 对应多个新 ID；请先人工核定')
        output = output.merge(mapping.rename(columns={'biomart_gene_id':'mapped_biomart_id'}),
                              on='source_gene_id', how='left')
        mapped = output['mapped_biomart_id'].fillna('').ne('')
        output.loc[mapped, 'biomart_lookup_id'] = output.loc[mapped, 'mapped_biomart_id']
        output.loc[mapped, 'biomart_match_status'] = 'id_crosswalk'
        output.drop(columns='mapped_biomart_id', inplace=True)
    output = output.merge(catalog, left_on='biomart_lookup_id', right_on='biomart_gene_id', how='left')
    output.loc[output['biomart_gene_id'].isna(), 'biomart_match_status'] = 'unmatched'
    if ambiguous_ids:
        output.loc[output['source_gene_id'].isin(ambiguous_ids) & output['biomart_gene_id'].isna(),
                   'biomart_match_status'] = 'ambiguous_crosswalk'
    output['biomart_assembly'] = assembly.strip()
    if not snp_genes.empty and {'gene_id','chromosome','gene_start','gene_end','strand'} <= set(snp_genes):
        local = snp_genes[['gene_id','chromosome','gene_start','gene_end','strand']].drop_duplicates('gene_id')
        local = local.rename(columns={'chromosome':f'refgen_{source_version}_chromosome',
                                      'gene_start':f'refgen_{source_version}_start_bp', 'gene_end':f'refgen_{source_version}_end_bp',
                                      'strand':f'refgen_{source_version}_strand'})
        output = output.merge(local, on='gene_id', how='left')
    return normalize_coordinates(output)
