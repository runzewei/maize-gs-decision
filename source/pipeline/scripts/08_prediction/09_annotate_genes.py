#!/usr/bin/env python3
"""Map model-explanation SNPs to B73 RefGen_v3 genes and run GO/KEGG over-representation tests.

The foreground is the top SNP set already produced by 08_explain.py. The enrichment
background is model-specific: all polymorphic SNPs retained by the corresponding full
training model are mapped to genes with the same window. This avoids using all maize
genes as an unrelated background.

Important: P-component effects from GP/FULL are prior-weighted by design. Enrichment
from those rows is descriptive and not independent validation of the prior gene set.
"""
from __future__ import annotations

import argparse
import bisect
import gzip
import json
import math
import os
import pickle
import re
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote

# This file is launched by run_all.sh as a standalone script. Put the packaged
# application root on the import path before loading shared plotting helpers.
PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import numpy as np
import pandas as pd
from pipeline.reference import paths as reference_paths


def log(msg: str) -> None:
    print(f"[GENE-ANNOTATION] {msg}", flush=True)


def resolve_annotation_path(project_root: Path, value: str | None) -> Path | None:
    """Resolve project-global annotation resources.

    Annotation files live under the project-level 00_input/reference even when analysis
    results live under runs/<run_id>/results. For backward compatibility, both
    {project_root} and {root} placeholders mean the project root here.
    """
    if not value:
        return None
    text = str(value).replace('{project_root}', str(project_root)).replace('{root}', str(project_root))
    return Path(text).expanduser().resolve()


def discover_one(folder: Path, patterns: list[str]) -> Path | None:
    hits: list[Path] = []
    if folder.is_dir():
        for pattern in patterns:
            hits.extend(folder.rglob(pattern))
    hits = sorted({p.resolve() for p in hits if p.is_file()})
    return hits[0] if len(hits) == 1 else None


def norm_chrom(value: object) -> str:
    s = str(value).strip()
    s = re.sub(r'^(chromosome|chr)', '', s, flags=re.I)
    return s.lstrip('0') or '0'


def gene_variants(value: object) -> list[str]:
    s = unquote(str(value or '')).strip().strip('"')
    if not s or s in {'.', 'NA', 'nan', 'None'}:
        return []
    out = [s]
    for prefix in ('gene:', 'Gene:', 'transcript:', 'rna:'):
        if s.startswith(prefix):
            out.append(s[len(prefix):])
    # RefGen identifiers are often versioned in one file but unversioned in another.
    out.extend(re.sub(r'\.\d+$', '', x) for x in list(out))
    seen = set(); result = []
    for x in out:
        if x and x not in seen:
            seen.add(x); result.append(x)
    return result


def parse_attrs(text: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for item in text.strip().split(';'):
        item = item.strip()
        if not item:
            continue
        if '=' in item:
            k, v = item.split('=', 1)
            attrs[k.strip()] = unquote(v.strip().strip('"'))
        else:  # tolerate GTF-like key "value"
            m = re.match(r'([^\s]+)\s+"?(.+?)"?$', item)
            if m:
                attrs[m.group(1)] = m.group(2).strip('"')
    return attrs


KEGG_ID = re.compile(r'^(?:K\d{5}|(?:ko|map|[a-z]{3})\d{5})$', re.I)


def kegg_entries(raw: str) -> tuple[set[str], dict[str, str]]:
    """Pair adjacent KEGG identifiers and labels instead of testing them twice."""
    tokens = [x.strip() for x in re.split(r'[;,|]+', raw) if x.strip()]
    terms: set[str] = set()
    names: dict[str, str] = {}
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if KEGG_ID.fullmatch(token):
            terms.add(token)
            if i+1 < len(tokens) and not KEGG_ID.fullmatch(tokens[i+1]):
                label = tokens[i+1]
                if label.lower() not in {'na','none','nan','-'} and len(label) <= 160:
                    names[token] = label
                    i += 1
        elif token.lower() not in {'na','none','nan','-'} and len(token) <= 120:
            # Name-only annotations remain searchable and explicitly lack an ID.
            terms.add(token)
        i += 1
    return terms, names


def read_kegg_names(path: Path | None) -> dict[str, str]:
    """Optional two-column KEGG ID/name table, including KEGG list/ko exports."""
    if path is None or not path.is_file():
        return {}
    result = {}
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8', errors='replace') as fh:
        for line in fh:
            cells = line.rstrip('\n').split('\t')
            if len(cells) < 2:
                continue
            key = cells[0].strip().split(':')[-1]
            name = cells[1].strip()
            if KEGG_ID.fullmatch(key) and name:
                result[key] = name
                if re.fullmatch(r'(?:map|ko)\d{5}', key, re.I):
                    result['ko'+key[-5:]] = name
                    result['map'+key[-5:]] = name
    return result


def read_functional_map(path: Path | None, database: str,
                        term_names: dict[str, str] | None = None,
                        ko_pathways: dict[str, dict[str, str]] | None = None) -> dict[str, set[str]]:
    if path is None or not path.is_file():
        return {}
    first = ''
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if line.strip() and not line.startswith('#'):
                first = line.rstrip('\n')
                break
    if not first:
        return {}
    first_cells = [x.strip().lower() for x in first.split('\t')]
    has_header = any(('gene' in x or 'query' in x or 'go' in x or 'kegg' in x or 'pathway' in x) for x in first_cells)
    frame = pd.read_csv(path, sep='\t', comment='#', dtype=str, header=0 if has_header else None,
                        keep_default_na=False, na_filter=False)
    if frame.empty:
        return {}
    names = [str(c) for c in frame.columns]
    lower = [x.lower() for x in names]
    columns = {x.strip().lower(): n for x, n in zip(lower, names)}
    candidates = [i for i, x in enumerate(lower) if any(k in x for k in ('gene', 'query', 'locus'))]
    gene_col = names[candidates[0]] if candidates else names[0]
    if database == 'GO':
        term_cols = [n for n in names if n != gene_col and ('go' in str(n).lower() or 'term' in str(n).lower())]
    else:
        term_cols = [n for n in names if n != gene_col and any(k in str(n).lower() for k in ('kegg','path','ko','term'))]
    if not term_cols:
        term_cols = [n for n in names if n != gene_col]
    result: dict[str, set[str]] = defaultdict(set)
    for _, row in frame.iterrows():
        gids = gene_variants(row[gene_col])
        if not gids:
            continue
        raw = ';'.join(str(row[c]) for c in term_cols if str(row[c]).strip())
        if database == 'GO':
            terms = sorted(set(re.findall(r'GO:\d+', raw, flags=re.I)))
            # eggNOG's GENE2GO table already contains the official English term name.
            term_id = str(row[columns['termid']]).strip() if 'termid' in columns else ''
            term_name = str(row[columns['termname']]).strip() if 'termname' in columns else ''
            if term_names is not None and re.fullmatch(r'GO:\d+', term_id, flags=re.I) and term_name:
                term_names.setdefault(term_id.upper(), term_name)
        else:
            if {'ko', 'pathwayid', 'pathwayname'} <= columns.keys():
                ko = str(row[columns['ko']]).strip()
                pathway = str(row[columns['pathwayid']]).strip()
                pathway_name = str(row[columns['pathwayname']]).strip()
                terms = [x for x in (ko, pathway) if KEGG_ID.fullmatch(x)]
                labels = {pathway: pathway_name} if KEGG_ID.fullmatch(pathway) and pathway_name else {}
                if (ko_pathways is not None and re.fullmatch(r'K\d{5}', ko)
                        and re.fullmatch(r'(?:ko|map)\d{5}', pathway, re.I)):
                    linked = ko_pathways.setdefault(ko, {})
                    if pathway_name or pathway not in linked:
                        linked[pathway] = pathway_name
                if 'koname' in columns:
                    ko_name = str(row[columns['koname']]).strip()
                    if KEGG_ID.fullmatch(ko) and ko_name:
                        labels[ko] = ko_name
            else:
                found, labels = kegg_entries(raw)
                terms = sorted(found)
            if term_names is not None:
                term_names.update(labels)
        if not terms:
            continue
        for gid in gids:
            result[gid].update(terms)
    log(f"loaded {database}: genes={len(result)} from {path}")
    return dict(result)


def functional_gene_ids(*maps: dict[str, set[str]]) -> set[str]:
    out = set()
    for m in maps:
        out.update(m)
    return out


def choose_gene_id(attrs: dict[str, str], functional_ids: set[str]) -> tuple[str, str, list[str]]:
    raw = []
    for key in ('gene_id', 'ID', 'Name', 'gene', 'locus_tag'):
        raw.extend(gene_variants(attrs.get(key, '')))
    seen = set(); aliases = []
    for x in raw:
        if x not in seen:
            seen.add(x); aliases.append(x)
    if not aliases:
        return '', '', []
    canonical = next((x for x in aliases if x in functional_ids), aliases[0])
    name = attrs.get('Name') or attrs.get('gene_name') or canonical
    return canonical, name, aliases


def read_gff(path: Path, functional_ids: set[str]) -> dict[str, dict[str, object]]:
    opener = gzip.open if path.suffix == '.gz' else open
    genes_by_chr: dict[str, list[dict[str, object]]] = defaultdict(list)
    with opener(path, 'rt', encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if not line or line.startswith('#'):
                continue
            x = line.rstrip('\n').split('\t')
            if len(x) != 9 or x[2].lower() != 'gene':
                continue
            attrs = parse_attrs(x[8])
            gid, gname, aliases = choose_gene_id(attrs, functional_ids)
            if not gid:
                continue
            try:
                start, end = int(x[3]), int(x[4])
            except ValueError:
                continue
            if end < start:
                start, end = end, start
            genes_by_chr[norm_chrom(x[0])].append(dict(
                gene_id=gid, gene_name=gname, aliases=';'.join(aliases), start=start,
                end=end, strand=x[6] if x[6] in {'+','-'} else '.', source_chrom=x[0]))
    index: dict[str, dict[str, object]] = {}
    for chrom, genes in genes_by_chr.items():
        genes.sort(key=lambda g: (int(g['start']), int(g['end']), str(g['gene_id'])))
        starts = [int(g['start']) for g in genes]
        max_span = max((int(g['end']) - int(g['start']) for g in genes), default=0)
        index[chrom] = {'genes': genes, 'starts': starts, 'max_span': max_span}
    log(f"loaded GFF genes={sum(len(x['genes']) for x in index.values())} chromosomes={len(index)} from {path}")
    return index


def parse_marker(marker: str) -> tuple[str, int, str, str]:
    parts = str(marker).rsplit(':', 3)
    if len(parts) != 4:
        raise ValueError(f'Invalid marker, expected CHROM:POS:REF:ALT: {marker}')
    chrom, pos, ref, alt = parts
    return norm_chrom(chrom), int(pos), ref, alt


def relation_for(gene: dict[str, object], pos: int) -> tuple[str, int]:
    start, end, strand = int(gene['start']), int(gene['end']), str(gene['strand'])
    if start <= pos <= end:
        return 'intragenic', 0
    if pos < start:
        distance = start - pos
        relation = 'upstream' if strand != '-' else 'downstream'
    else:
        distance = pos - end
        relation = 'downstream' if strand != '-' else 'upstream'
    return relation, distance


def map_marker(marker: str, index: dict[str, dict[str, object]], window: int) -> list[dict[str, object]]:
    chrom, pos, ref, alt = parse_marker(marker)
    bucket = index.get(chrom)
    if not bucket:
        return []
    genes = bucket['genes']; starts = bucket['starts']; max_span = int(bucket['max_span'])
    lo = bisect.bisect_left(starts, pos - window - max_span)
    hi = bisect.bisect_right(starts, pos + window)
    rows = []
    for gene in genes[lo:hi]:
        if int(gene['end']) < pos - window:
            continue
        relation, distance = relation_for(gene, pos)
        if distance <= window:
            rows.append({**gene, 'marker': marker, 'chromosome': chrom, 'position': pos,
                         'ref': ref, 'alt': alt, 'relation': relation, 'distance_bp': distance})
    rows.sort(key=lambda r: (int(r['distance_bp']), 0 if r['relation']=='intragenic' else 1, str(r['gene_id'])))
    return rows


def load_pickle(path: Path):
    with path.open('rb') as fh:
        return pickle.load(fh)


def model_background_markers(root: Path, train_batch: str, trait: str, model: str) -> list[str]:
    model_path = root/'results/08_prediction/models'/f'full_{train_batch}'/trait/model/'model.pkl'
    if not model_path.is_file():
        return []
    obj = load_pickle(model_path)
    state = obj.get('state', {})
    markers = np.asarray(state.get('markers', []), dtype=object)
    keep = np.asarray(state.get('keep', []), dtype=bool)
    if len(markers) and len(keep) == len(markers):
        return [str(x) for x in markers[keep]]
    return [str(x) for x in markers]


def log_choose(n: int, k: int) -> float:
    if k < 0 or k > n:
        return float('-inf')
    return math.lgamma(n+1) - math.lgamma(k+1) - math.lgamma(n-k+1)


def hypergeom_sf(k_minus_1: int, N: int, K: int, n: int) -> float:
    k0 = k_minus_1 + 1
    upper = min(K, n)
    if k0 > upper:
        return 0.0
    logs = [log_choose(K, k) + log_choose(N-K, n-k) - log_choose(N, n)
            for k in range(k0, upper+1) if 0 <= n-k <= N-K]
    if not logs:
        return 0.0
    m = max(logs)
    return float(min(1.0, math.exp(m) * sum(math.exp(x-m) for x in logs)))


def bh_fdr(pvalues: list[float]) -> list[float]:
    if not pvalues:
        return []
    p = np.asarray(pvalues, dtype=float)
    order = np.argsort(p)
    ranked = p[order]
    q = np.empty_like(ranked)
    running = 1.0
    m = len(p)
    for i in range(m-1, -1, -1):
        running = min(running, ranked[i] * m / (i+1))
        q[i] = running
    out = np.empty_like(q); out[order] = np.minimum(q, 1.0)
    return out.tolist()


def enrichment_rows(foreground: set[str], background: set[str], mapping: dict[str, set[str]],
                    metadata: dict[str, object], min_hits: int = 2) -> list[dict[str, object]]:
    background = {g for g in background if g in mapping}
    foreground = {g for g in foreground if g in background and g in mapping}
    if len(foreground) < max(2, min_hits) or len(background) < len(foreground):
        return []
    term_to_bg: dict[str, set[str]] = defaultdict(set)
    term_to_fg: dict[str, set[str]] = defaultdict(set)
    for g in background:
        for term in mapping.get(g, set()):
            term_to_bg[term].add(g)
    for g in foreground:
        for term in mapping.get(g, set()):
            term_to_fg[term].add(g)
    N, n = len(background), len(foreground)
    rows = []
    for term, fg_genes in term_to_fg.items():
        k = len(fg_genes); K = len(term_to_bg[term])
        if k < min_hits or K == 0:
            continue
        p = hypergeom_sf(k-1, N, K, n)
        fold = (k/n) / (K/N) if n and K else float('nan')
        rows.append({**metadata, 'term': term, 'foreground_hits': k, 'foreground_annotated': n,
                     'background_hits': K, 'background_annotated': N, 'fold_enrichment': fold,
                     'p_value': p, 'genes': ';'.join(sorted(fg_genes))})
    fdr = bh_fdr([float(r['p_value']) for r in rows])
    for r, q in zip(rows, fdr):
        r['fdr_bh'] = q
    rows.sort(key=lambda r: (float(r['fdr_bh']), float(r['p_value']), -int(r['foreground_hits'])))
    return rows


def write_empty(path: Path, columns: list[str]) -> None:
    pd.DataFrame(columns=columns).to_csv(path, sep='\t', index=False)


def decorate_enrichment_terms(frame: pd.DataFrame, database: str,
                              names: dict[str, str],
                              ko_pathways: dict[str, dict[str, str]] | None = None) -> pd.DataFrame:
    """Attach source-table English labels without changing enrichment statistics."""
    frame = frame.copy()
    if database == 'KEGG':
        frame['term_id'] = frame['term'].where(frame['term'].str.fullmatch(KEGG_ID), '')
        frame['term_name'] = frame.apply(
            lambda r: names.get(r['term_id'], '') if r['term_id'] else r['term'], axis=1)
        links = ko_pathways or {}
        frame['linked_pathways'] = frame['term_id'].map(
            lambda term: '; '.join(f'{pid}: {name}' if name else pid
                                   for pid, name in sorted(links.get(term, {}).items())))
        frame['term_type'] = frame['term_id'].map(
            lambda x: 'KO' if re.fullmatch(r'K\d{5}', x) else
                      ('pathway' if x else 'name_only'))
    else:
        frame['term_id'] = frame['term']
        frame['term_name'] = frame['term_id'].map(
            lambda term: names.get(str(term).upper(), 'GO name unavailable'))
        frame['term_type'] = 'GO'
        frame['linked_pathways'] = ''
    frame['term_display'] = frame.apply(
        lambda r: ' | '.join(x for x in (r['term_id'], r['term_name'],
                                        f"linked pathways: {r['linked_pathways']}" if r['linked_pathways'] else '')
                           if x) if r['term_id'] else r['term_name'], axis=1)
    return frame


def plot_enrichment(frame: pd.DataFrame, outdir: Path, database: str) -> None:
    for old in outdir.glob(f'*__{database}_enrichment.png'):
        old.unlink()
    for old in outdir.glob(f'*__{database}_enrichment.pdf'):
        old.unlink()
    if frame.empty:
        return
    from decision.enrichment_plot import plot_bytes
    for keys, z in frame.groupby(['trait','model','component'], dropna=False):
        stem = f'{keys[0]}__{keys[1]}__{keys[2]}__{database}_enrichment'
        title = f'{keys[0]} | {keys[1]} | {keys[2]} | {database} enrichment'
        for fmt in ('png', 'pdf'):
            content = plot_bytes(z, database, title, fmt)
            if content:
                (outdir/f'{stem}.{fmt}').write_bytes(content)


def available_gwas_tests(root: Path) -> list[dict[str, str]]:
    """Use only completed, observed-phenotype GWAS tests from this run."""
    manifest = root/'results/07_gwas/tables/run_manifest_all.tsv'
    if not manifest.is_file():
        return []
    rows = pd.read_csv(manifest, sep='\t', dtype=str, keep_default_na=False)
    required = {'Batch', 'Location', 'Trait', 'Model', 'Status'}
    if not required <= set(rows):
        raise ValueError(f'GWAS manifest lacks {sorted(required-set(rows))}: {manifest}')
    return rows[rows.Status.isin(['ok', 'reused'])][list(required)].to_dict('records')


def write_gwas_site_evidence(root: Path, outdir: Path, tests: list[dict[str, str]],
                             marker_map: dict[str, list[dict[str, object]]],
                             go_map: dict[str, set[str]], kegg_map: dict[str, set[str]],
                             go_names: dict[str, str], kegg_names: dict[str, str],
                             ko_pathways: dict[str, dict[str, str]], window: int,
                             min_hits: int) -> dict[str, int]:
    """Annotate Bonferroni hits per batch/site/trait/GWAS model.

    Background genes come from every SNP actually tested in the same GWAS,
    never from model-effect SNPs or all annotated maize genes.
    """
    hit_rows: list[dict[str, object]] = []
    enrichment: dict[str, list[dict[str, object]]] = {'GO': [], 'KEGG': []}
    tested = 0
    for test in tests:
        batch, site, trait, model = (test[k] for k in ('Batch', 'Location', 'Trait', 'Model'))
        source = root/'results/07_gwas/associations'/batch/site/trait/f'{model}.tsv'
        if not source.is_file():
            raise FileNotFoundError(f'GWAS manifest says completed but association table is missing: {source}')
        association = pd.read_csv(source, sep='\t', usecols=['SNP', 'P_value'], dtype={'SNP': str})
        association['P_value'] = pd.to_numeric(association['P_value'], errors='coerce')
        if association.empty or association.SNP.duplicated().any() or not (
                np.isfinite(association.P_value).all() and
                association.P_value.gt(0).all() and association.P_value.le(1).all()):
            raise ValueError(f'Invalid GWAS association table: {source}')
        tested += 1
        threshold = 0.05/len(association)
        background = {str(hit['gene_id']) for marker in association.SNP
                      for hit in marker_map.get(marker, [])}
        foreground: set[str] = set()
        for marker, p_value in association.loc[association.P_value <= threshold,
                                               ['SNP', 'P_value']].itertuples(index=False):
            hits = marker_map.get(marker, [])
            if not hits:
                hit_rows.append({'batch': batch, 'site': site, 'trait': trait,
                                 'gwas_model': model, 'marker': marker, 'p_value': p_value,
                                 'bonferroni_p': threshold, 'gene_id': '', 'gene_name': '',
                                 'relation': 'no_gene_within_window', 'distance_bp': np.nan})
            for hit in hits:
                foreground.add(str(hit['gene_id']))
                hit_rows.append({'batch': batch, 'site': site, 'trait': trait,
                                 'gwas_model': model, 'marker': marker, 'p_value': p_value,
                                 'bonferroni_p': threshold, 'gene_id': hit['gene_id'],
                                 'gene_name': hit['gene_name'], 'relation': hit['relation'],
                                 'distance_bp': hit['distance_bp']})
        meta = {'batch': batch, 'site': site, 'trait': trait, 'gwas_model': model,
                'window_bp': window, 'significance_rule': 'Bonferroni P <= 0.05 / tested SNPs'}
        for database, mapping in (('GO', go_map), ('KEGG', kegg_map)):
            enrichment[database].extend(enrichment_rows(foreground, background, mapping,
                                                          meta, min_hits=min_hits))
    hit_columns = ['batch','site','trait','gwas_model','marker','p_value','bonferroni_p',
                   'gene_id','gene_name','relation','distance_bp']
    hits = pd.DataFrame(hit_rows, columns=hit_columns)
    hits.sort_values(['batch','site','trait','gwas_model','p_value','marker','distance_bp'],
                     na_position='last', inplace=True)
    hits.to_csv(outdir/'gwas_site_snp_gene_annotation.tsv', sep='\t', index=False)
    mapped = hits[hits.gene_id.ne('')]
    gene_columns = ['batch','site','trait','gwas_model','gene_id','gene_name',
                    'significant_snp_count','min_p_value','best_marker','bonferroni_p']
    genes = []
    for keys, group in mapped.groupby(['batch','site','trait','gwas_model','gene_id','gene_name']):
        best = group.sort_values(['p_value','distance_bp','marker']).iloc[0]
        genes.append(dict(zip(gene_columns[:6], keys),
                          significant_snp_count=group.marker.nunique(),
                          min_p_value=best.p_value, best_marker=best.marker,
                          bonferroni_p=best.bonferroni_p))
    pd.DataFrame(genes, columns=gene_columns).to_csv(
        outdir/'gwas_site_gene_summary.tsv', sep='\t', index=False)
    counts = {'gwas_tests': tested, 'gwas_significant_snp_gene_rows': len(hits),
              'gwas_site_genes': len(genes)}
    term_columns = ['batch','site','trait','gwas_model','window_bp','significance_rule',
                    'term','term_id','term_name','term_type','linked_pathways','term_display',
                    'foreground_hits','foreground_annotated','background_hits',
                    'background_annotated','fold_enrichment','p_value','fdr_bh','genes']
    for database in ('GO', 'KEGG'):
        frame = pd.DataFrame(enrichment[database])
        if not frame.empty:
            frame = decorate_enrichment_terms(frame, database,
                go_names if database == 'GO' else kegg_names,
                ko_pathways if database == 'KEGG' else None)
            frame = frame[term_columns].sort_values(
                ['batch','site','trait','gwas_model','fdr_bh','p_value'])
        else:
            frame = pd.DataFrame(columns=term_columns)
        frame.to_csv(outdir/f'gwas_site_{database.lower()}_enrichment.tsv',
                     sep='\t', index=False)
        counts[f'gwas_site_{database.lower()}_terms'] = len(frame)
    return counts


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root')
    p.add_argument('--config', default=str(Path(__file__).parent/'config/config.json'))
    p.add_argument('--gff')
    p.add_argument('--gene2go')
    p.add_argument('--gene2kegg')
    p.add_argument('--kegg-names', help='Optional two-column KEGG ID/name TSV')
    p.add_argument('--window', type=int)
    p.add_argument('--min-enrichment-hits', type=int, default=2)
    args = p.parse_args()

    # args.root is the active analysis root. In the current MaizeGS layout this is
    # usually runs/<run_id>, while reference annotations remain at the project root.
    analysis_root = Path(args.root).resolve()
    project_root = Path(__file__).resolve().parents[3]
    config_path = Path(args.config).expanduser().resolve()
    config = json.loads(config_path.read_text(encoding='utf-8'))
    declared_coordinate=(config.get('coordinate_version') in ('v3','v4','v5') and bool(str(config.get('coordinate_evidence','')).strip()))
    if config.get('analysis_mode') == 'chip' and not declared_coordinate:
        outdir = analysis_root/'results/08_prediction/explanation/gene_annotation'
        outdir.mkdir(parents=True, exist_ok=True)
        (outdir/'annotation_status.json').write_text(json.dumps({
            'status':'skipped', 'reference_status':'unverified',
            'reason':'Chip marker mode: genomic coordinates are unverified; candidate-gene mapping and GO/KEGG enrichment are disabled.'}, indent=2))
        log('SKIP: chip marker mode; reference coordinates unverified, no gene/enrichment claims.')
        return 0
    ann = config.get('annotation', {}) if isinstance(config.get('annotation', {}), dict) else {}
    refdir = project_root/'00_input/reference'
    assembly=config.get('coordinate_version') if config.get('analysis_mode')=='chip' else config.get('reference_version','v3')
    if assembly not in ('v3','v4','v5'):assembly='v3'
    resources=reference_paths(project_root,assembly)

    explicit_gff = args.gff or os.getenv('GS_GFF3') or ann.get('gff3')
    if explicit_gff:
        gff = resolve_annotation_path(project_root, explicit_gff)
    else:
        gff = resources['gff3']
    go_path = resolve_annotation_path(project_root, args.gene2go or os.getenv('GS_GENE2GO') or ann.get('gene2go'))
    kegg_path = resolve_annotation_path(project_root, args.gene2kegg or os.getenv('GS_GENE2KEGG') or ann.get('gene2kegg'))
    kegg_names_path = resolve_annotation_path(project_root, args.kegg_names or os.getenv('GS_KEGG_NAMES') or ann.get('kegg_names'))
    if go_path is None:
        candidate = resources['gene2go']
        go_path = candidate if candidate.is_file() else None
    if kegg_path is None:
        candidate = resources['gene2kegg']
        kegg_path = candidate if candidate.is_file() else None
    if kegg_names_path is None:
        candidate = refdir/'functional_annotation/KEGG_ID_TO_NAME.tsv'
        kegg_names_path = candidate if candidate.is_file() else None
    window = int(args.window if args.window is not None else ann.get('window_bp', 10000))
    if window < 0:
        p.error('--window must be >= 0')

    outdir = analysis_root/'results/08_prediction/explanation/gene_annotation'
    outdir.mkdir(parents=True, exist_ok=True)
    status_file = outdir/'annotation_status.json'
    if gff is None or not gff.is_file():
        status_file.write_text(json.dumps({'status':'skipped','reason':'No unique GFF/GFF3 found under 00_input/reference and no annotation.gff3/--gff supplied.'}, indent=2), encoding='utf-8')
        log('SKIP: no GFF3. Put the B73 RefGen_v3 GFF3 under 00_input/reference or configure annotation.gff3.')
        return 0

    effects_path = analysis_root/'results/08_prediction/explanation/top_additive_snp_effects.tsv'
    if not effects_path.is_file():
        status_file.write_text(json.dumps({'status':'skipped','reason':f'Missing {effects_path}'}, indent=2), encoding='utf-8')
        log('SKIP: top_additive_snp_effects.tsv not found; run 08_explain.py first.')
        return 0
    effects = pd.read_csv(effects_path, sep='\t', dtype={'marker':str})
    required = {'trait','model','component','marker','dosage_effect'}
    if effects.empty or not required <= set(effects):
        raise SystemExit(f'Invalid effects table, need {sorted(required)}: {effects_path}')
    effects['dosage_effect'] = pd.to_numeric(effects['dosage_effect'], errors='coerce')
    effects = effects[np.isfinite(effects['dosage_effect'])].copy()
    effects['abs_effect'] = effects['dosage_effect'].abs()

    go_names: dict[str, str] = {}
    go_map = read_functional_map(go_path, 'GO', term_names=go_names)
    kegg_names = read_kegg_names(kegg_names_path)
    ko_pathways: dict[str, dict[str, str]] = {}
    kegg_map = read_functional_map(kegg_path, 'KEGG', term_names=kegg_names,
                                   ko_pathways=ko_pathways)
    genes = read_gff(gff, functional_gene_ids(go_map, kegg_map))

    # Map the union of all model-retained markers once, then reuse for each trait/model background.
    used_cfg = analysis_root/'results/08_prediction/features/config_used.json'
    cfg_used = json.loads(used_cfg.read_text()) if used_cfg.is_file() else config
    train_batch = str(cfg_used.get('train_batch', config.get('train_batch', '2023')))
    backgrounds: dict[tuple[str,str], list[str]] = {}
    all_markers = set(effects['marker'].astype(str))
    for trait, model in effects[['trait','model']].drop_duplicates().itertuples(index=False):
        markers = model_background_markers(analysis_root, train_batch, str(trait), str(model))
        backgrounds[(str(trait), str(model))] = markers
        all_markers.update(markers)
    gwas_tests = available_gwas_tests(analysis_root)
    for batch in sorted({test['Batch'] for test in gwas_tests}):
        gm = analysis_root/'results/07_gwas/input'/batch/'GM.tsv'
        if not gm.is_file():
            raise FileNotFoundError(f'Completed GWAS requires its tested-marker map: {gm}')
        all_markers.update(pd.read_csv(gm, sep='\t', usecols=['SNP'], dtype=str).SNP)
    log(f'mapping unique SNPs to genes: markers={len(all_markers)}, window=±{window} bp')
    marker_map: dict[str, list[dict[str, object]]] = {}
    for i, marker in enumerate(sorted(all_markers), 1):
        try:
            marker_map[marker] = map_marker(marker, genes, window)
        except (ValueError, TypeError):
            marker_map[marker] = []
        if i % 5000 == 0:
            log(f'mapped {i}/{len(all_markers)} markers')

    ann_rows = []
    for row in effects.to_dict('records'):
        hits = marker_map.get(str(row['marker']), [])
        if not hits:
            chrom, pos, ref, alt = parse_marker(str(row['marker']))
            ann_rows.append({**row, 'chromosome':chrom, 'position':pos, 'ref':ref, 'alt':alt,
                             'gene_id':'', 'gene_name':'', 'relation':'no_gene_within_window',
                             'distance_bp':np.nan, 'gene_start':np.nan, 'gene_end':np.nan, 'strand':'',
                             'prior_informed_component': str(row['component']) == 'P'})
            continue
        for hit in hits:
            ann_rows.append({**row, 'chromosome':hit['chromosome'], 'position':hit['position'],
                             'ref':hit['ref'], 'alt':hit['alt'], 'gene_id':hit['gene_id'],
                             'gene_name':hit['gene_name'], 'relation':hit['relation'],
                             'distance_bp':hit['distance_bp'], 'gene_start':hit['start'],
                             'gene_end':hit['end'], 'strand':hit['strand'],
                             'prior_informed_component': str(row['component']) == 'P'})
    annotated = pd.DataFrame(ann_rows)
    annotated.sort_values(['trait','model','component','abs_effect','marker','distance_bp'],
                          ascending=[True,True,True,False,True,True], na_position='last', inplace=True)
    annotated.to_csv(outdir/'top_snp_gene_annotation.tsv', sep='\t', index=False)

    mapped = annotated[annotated['gene_id'].astype(str).ne('')].copy()
    if not mapped.empty:
        summary = (mapped.groupby(['trait','model','component','gene_id','gene_name'], as_index=False)
                   .agg(top_snp_count=('marker','nunique'), max_abs_effect=('abs_effect','max'),
                        sum_abs_effect=('abs_effect','sum'), min_distance_bp=('distance_bp','min'),
                        intragenic_snp_count=('relation', lambda s: int((s=='intragenic').sum())),
                        best_marker=('marker', lambda s: s.iloc[0])))
        # recover the actual max-effect marker deterministically
        best = (mapped.sort_values(['trait','model','component','gene_id','abs_effect','distance_bp','marker'],
                                   ascending=[True,True,True,True,False,True,True])
                .drop_duplicates(['trait','model','component','gene_id'])
                [['trait','model','component','gene_id','marker']]
                .rename(columns={'marker':'best_marker'}))
        summary = summary.drop(columns=['best_marker']).merge(best, on=['trait','model','component','gene_id'], how='left')
        summary['prior_informed_component'] = summary['component'].eq('P')
        summary.sort_values(['trait','model','component','max_abs_effect','top_snp_count','min_distance_bp'],
                            ascending=[True,True,True,False,False,True], inplace=True)
    else:
        summary = pd.DataFrame(columns=['trait','model','component','gene_id','gene_name','top_snp_count',
                                        'max_abs_effect','sum_abs_effect','min_distance_bp','intragenic_snp_count',
                                        'best_marker','prior_informed_component'])
    summary.to_csv(outdir/'candidate_gene_summary.tsv', sep='\t', index=False)

    gwas_counts = write_gwas_site_evidence(
        analysis_root, outdir, gwas_tests, marker_map, go_map, kegg_map,
        go_names, kegg_names, ko_pathways, window, args.min_enrichment_hits)

    enrich_outputs = {}
    for db_name, mapping in [('GO', go_map), ('KEGG', kegg_map)]:
        rows = []
        if mapping:
            for (trait, model, component), z in mapped.groupby(['trait','model','component']):
                fg = set(z['gene_id'].astype(str))
                bg_markers = backgrounds.get((str(trait), str(model)), [])
                bg = {str(hit['gene_id']) for marker in bg_markers for hit in marker_map.get(str(marker), []) if hit.get('gene_id')}
                meta = {'trait':trait, 'model':model, 'component':component, 'database':db_name,
                        'prior_informed_component': component == 'P', 'window_bp':window}
                rows.extend(enrichment_rows(fg, bg, mapping, meta, min_hits=args.min_enrichment_hits))
        frame = pd.DataFrame(rows)
        columns = ['trait','model','component','database','prior_informed_component','window_bp',
                   'term','term_id','term_name','term_type','linked_pathways','term_display',
                   'foreground_hits','foreground_annotated','background_hits','background_annotated',
                   'fold_enrichment','p_value','fdr_bh','genes']
        if frame.empty:
            frame = pd.DataFrame(columns=columns)
        else:
            frame = decorate_enrichment_terms(
                frame, db_name, go_names if db_name == 'GO' else kegg_names,
                ko_pathways if db_name == 'KEGG' else None)
            frame = frame[columns].sort_values(['trait','model','component','fdr_bh','p_value'])
        dest = outdir/f'{db_name.lower()}_enrichment.tsv'
        frame.to_csv(dest, sep='\t', index=False)
        enrich_outputs[db_name] = len(frame)
        plot_enrichment(frame, outdir, db_name)

    status = {
        'status':'completed', 'analysis_root':str(analysis_root), 'project_root':str(project_root),
        'coordinate_version':assembly,'coordinate_status':'source_declared' if config.get('analysis_mode')=='chip' else 'reference_mode',
        'coordinate_evidence':config.get('coordinate_evidence',''),
        'allele_reference_status':'unanchored_chip_coding' if config.get('analysis_mode')=='chip' else 'reference_mode',
        'gff3':str(gff), 'gene2go':str(go_path) if go_path else None,
        'gene2kegg':str(kegg_path) if kegg_path else None,
        'kegg_names':str(kegg_names_path) if kegg_names_path else None, 'window_bp':window,
        'top_effect_rows':int(len(effects)), 'annotated_rows':int(len(mapped)),
        'candidate_genes':int(summary['gene_id'].nunique()) if not summary.empty else 0,
        **gwas_counts,
        'go_terms_tested':enrich_outputs.get('GO',0), 'kegg_terms_tested':enrich_outputs.get('KEGG',0),
        'go_names_loaded':len(go_names), 'kegg_names_loaded':len(kegg_names),
        'note':'P-component (GP/FULL) is prior-weighted; its gene/enrichment results are descriptive, not independent confirmation.'
    }
    status_file.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding='utf-8')
    log(f"DONE: annotated={len(mapped)} candidate_genes={status['candidate_genes']} GO={status['go_terms_tested']} KEGG={status['kegg_terms_tested']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
