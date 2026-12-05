#!/usr/bin/env python3
"""Convert eggNOG protein annotations to same-assembly gene GO/KEGG tables."""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
from collections import defaultdict
from pathlib import Path

PREFIX = {'v3': 'GRMZM/accession_FG', 'v4': 'Zm00001d', 'v5': 'Zm00001eb'}
V3_GENE = re.compile(r'(?:GRMZM\dG\d+|[A-Z]{2}\d+\.\d+_FG\d+)')
GO = re.compile(r'GO:\d{7}')
KO = re.compile(r'K\d{5}')
PATHWAY = re.compile(r'(?:ko|map)\d{5}')


def opened(path: Path):
    return gzip.open(path, 'rt', encoding='utf-8', errors='replace') if path.suffix == '.gz' else path.open('r', encoding='utf-8', errors='replace')


def gene_id(value: str, version: str) -> str | None:
    match = V3_GENE.search(value) if version == 'v3' else re.search(re.escape(PREFIX[version]) + r'\d+', value)
    return match.group() if match else None


def go_terms(path: Path | None) -> dict[str, tuple[str, str]]:
    """Read GO names and namespaces from an official go-basic.obo file."""
    if path is None:
        return {}
    terms: dict[str, tuple[str, str]] = {}
    record: dict[str, str] = {}

    def save() -> None:
        ident = record.get('id', '')
        if GO.fullmatch(ident) and record.get('name') and record.get('is_obsolete') != 'true':
            namespace = {'biological_process': 'BP', 'molecular_function': 'MF',
                         'cellular_component': 'CC'}.get(record.get('namespace', ''), '')
            terms[ident] = (record['name'], namespace)

    with opened(path) as source:
        in_term = False
        for raw in source:
            line = raw.strip()
            if line == '[Term]':
                if in_term:
                    save()
                record = {}
                in_term = True
            elif line.startswith('['):
                if in_term:
                    save()
                record = {}
                in_term = False
            elif in_term and ': ' in line:
                key, value = line.split(': ', 1)
                if key in {'id', 'name', 'namespace', 'is_obsolete'}:
                    record[key] = value
        if in_term:
            save()
    if not terms:
        raise ValueError(f'GO OBO 文件没有有效术语：{path}')
    return terms


def kegg_names(path: Path | None) -> dict[str, str]:
    """Read the two-column KEGG_ID_TO_NAME.tsv produced by fetch_kegg_names.py."""
    if path is None:
        return {}
    names: dict[str, str] = {}
    with opened(path) as source:
        for line in source:
            cells = line.rstrip('\r\n').split('\t', 1)
            if len(cells) == 2 and PATHWAY.fullmatch(cells[0]):
                names[cells[0]] = cells[1]
    return names


def gff_genes(path: Path, version: str) -> set[str]:
    result = set()
    with opened(path) as source:
        for line in source:
            if line.startswith('#'):
                continue
            cells = line.rstrip('\n').split('\t')
            if len(cells) == 9 and cells[2].lower() == 'gene':
                found = gene_id(cells[8], version)
                if found:
                    result.add(found)
    if not result:
        raise ValueError(f'同版本 GFF3 中没有找到 {PREFIX[version]} 基因 ID：{path}')
    return result


def annotation_rows(path: Path):
    with opened(path) as source:
        header = None
        for line in source:
            if line.startswith('#query\t'):
                header = line[1:].rstrip('\r\n').split('\t')
                break
        if header is None:
            raise ValueError(f'eggNOG 文件缺少 #query 表头：{path}')
        needed = {'query', 'GOs', 'KEGG_ko', 'KEGG_Pathway'}
        if not needed.issubset(header):
            raise ValueError(f'eggNOG 文件缺少列：{sorted(needed - set(header))}')
        for row in csv.DictReader(source, fieldnames=header, delimiter='\t'):
            if row.get('query') and not row['query'].startswith('#'):
                yield row


def build(version: str, annotation: Path, gff: Path, output_dir: Path,
          go_obo: Path | None = None, kegg_name_map: Path | None = None) -> dict:
    valid = gff_genes(gff, version)
    term_names = go_terms(go_obo)
    pathway_names = kegg_names(kegg_name_map)
    go: dict[str, set[str]] = defaultdict(set)
    ko: dict[str, set[str]] = defaultdict(set)
    pathways: dict[str, set[str]] = defaultdict(set)
    stats = {'reference_version': version, 'gff_genes': len(valid), 'protein_rows': 0,
             'matched_protein_rows': 0, 'unmatched_examples': []}
    for row in annotation_rows(annotation):
        stats['protein_rows'] += 1
        found = gene_id(row['query'], version)
        if found not in valid:
            if len(stats['unmatched_examples']) < 20:
                stats['unmatched_examples'].append(row['query'])
            continue
        stats['matched_protein_rows'] += 1
        go_terms_found = GO.findall(row.get('GOs') or '')
        ko_terms_found = KO.findall(row.get('KEGG_ko') or '')
        # eggNOG often lists the same reference map twice as koNNNNN,mapNNNNN.
        # Use one KO-reference pathway identifier for enrichment.
        pathway_terms_found = {'ko' + term[-5:] for term in PATHWAY.findall(row.get('KEGG_Pathway') or '')}
        if go_terms_found:
            go[found].update(go_terms_found)
        if ko_terms_found:
            ko[found].update(ko_terms_found)
        if pathway_terms_found:
            pathways[found].update(pathway_terms_found)
    if stats['protein_rows'] == 0:
        raise ValueError('eggNOG 文件没有蛋白注释行')
    stats['mapping_rate'] = round(stats['matched_protein_rows'] / stats['protein_rows'], 4)
    if stats['mapping_rate'] < 0.8:
        raise ValueError(f"蛋白→同版本基因映射率只有 {stats['mapping_rate']:.1%}；请核对蛋白 FASTA、GFF3 与参考版本")
    stats['go_genes'] = len(go)
    stats['kegg_genes'] = len(set(ko) | set(pathways))
    stats['go_pairs'] = sum(map(len, go.values()))
    stats['kegg_ko_pairs'] = sum(map(len, ko.values()))
    stats['kegg_pathway_pairs'] = sum(map(len, pathways.values()))
    stats['go_terms_named'] = len({term for terms in go.values() for term in terms if term in term_names})
    stats['kegg_pathways_named'] = len({term for terms in pathways.values() for term in terms if term in pathway_names})
    if not stats['go_genes'] or not stats['kegg_genes']:
        raise ValueError('没有生成 GO 或 KEGG 注释；请核对 eggNOG 原始列内容')
    output_dir.mkdir(parents=True, exist_ok=True)
    go_path = output_dir / f'GENE2GO_RefGen_{version}.tsv'
    kegg_path = output_dir / f'GENE2KEGG_RefGen_{version}.tsv'
    with go_path.open('w', encoding='utf-8', newline='') as destination:
        writer = csv.writer(destination, delimiter='\t')
        writer.writerow(['GeneID', 'TermID', 'TermName', 'Ontology'])
        for gene in sorted(go):
            for term in sorted(go[gene]):
                name, ontology = term_names.get(term, ('', ''))
                writer.writerow([gene, term, name, ontology])
    with kegg_path.open('w', encoding='utf-8', newline='') as destination:
        writer = csv.writer(destination, delimiter='\t')
        writer.writerow(['GeneID', 'KO', 'PathwayID', 'PathwayName'])
        for gene in sorted(set(ko) | set(pathways)):
            for term in sorted(ko[gene]):
                writer.writerow([gene, term, '', ''])
            for term in sorted(pathways[gene]):
                writer.writerow([gene, '', term, pathway_names.get(term, '')])
    audit = output_dir / f'GENE2FUNCTION_RefGen_{version}.audit.json'
    audit.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding='utf-8')
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference-version', choices=sorted(PREFIX), required=True)
    parser.add_argument('--annotations', type=Path, required=True)
    parser.add_argument('--gff', type=Path, required=True)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--go-obo', type=Path, help='Official go-basic.obo for GO names and ontologies')
    parser.add_argument('--kegg-name-map', type=Path, help='Optional KEGG_ID_TO_NAME.tsv for pathway labels')
    args = parser.parse_args()
    print(json.dumps(build(args.reference_version, args.annotations, args.gff, args.output_dir,
                           args.go_obo, args.kegg_name_map), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
