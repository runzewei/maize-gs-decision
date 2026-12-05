#!/usr/bin/env python3
"""Coordinate-free marker QC overview. Counts are not genomic/sequence coverage."""
import argparse
from collections import Counter
import csv
from html import escape
import json
from pathlib import Path


def draw(root, coordinates=False):
    root=Path(root);base=root/'results/01_genotype_qc';filtered=base/'common_filtered'
    summary=json.loads((filtered/'filter_summary.json').read_text())
    counts=Counter()
    with (filtered/'snp_positions.tsv').open() as handle:
        for row in csv.DictReader(handle,delimiter='\t'):counts[row['Chromosome']]+=1
    rows=list(summary['cohorts'].items());height=220+len(rows)*64+len(counts)*32
    svg=[f'<svg xmlns="http://www.w3.org/2000/svg" width="1100" height="{height}" viewBox="0 0 1100 {height}">',
         '<rect width="100%" height="100%" fill="white"/>',
         '<g font-family="sans-serif" fill="#243748">',
         '<text x="28" y="38" font-size="24">Marker QC overview</text>',
         '<text x="28" y="68" font-size="15">Training-only QC; exact shared markers; no genome-length or sequencing-coverage inference.</text>',
         '<text x="28" y="94" font-size="15">Coordinates: '+('source documented' if coordinates else 'unverified; physical SNP density not available')+'</text>']
    peak=max((int(v['input_markers']) for _,v in rows),default=1)
    y=126
    for name,record in rows:
        svg.append(f'<text x="28" y="{y}" font-size="16">{escape(name)}: input={record["input_markers"]}; retained={record["retained_markers"]}; samples={record["samples"]}</text>')
        svg.append(f'<rect x="28" y="{y+8}" width="{900*int(record["input_markers"])/max(1,peak):.2f}" height="18" fill="#d9e2e8"/>')
        svg.append(f'<rect x="28" y="{y+8}" width="{900*int(record["retained_markers"])/max(1,peak):.2f}" height="18" fill="#298575"/>');y+=64
    svg.append(f'<text x="28" y="{y}" font-size="18">Retained markers by supplied chromosome label (not physical density)</text>');y+=32
    largest=max(counts.values(),default=1)
    for label,count in sorted(counts.items()):
        svg.append(f'<text x="28" y="{y+15}" font-size="14">{escape(label[:30])}</text>')
        svg.append(f'<rect x="240" y="{y}" width="{650*count/largest:.2f}" height="20" fill="#4c86a8"/>')
        svg.append(f'<text x="910" y="{y+15}" font-size="14">{count}</text>');y+=32
    svg.append('</g></svg>')
    figures=base/'figures';figures.mkdir(parents=True,exist_ok=True)
    (figures/'marker_qc_overview.svg').write_text('\n'.join(svg))
    (filtered/'plot_status.json').write_text(json.dumps({'marker_qc_plot':'figures/marker_qc_overview.svg','coordinate_status':'source_documented' if coordinates else 'unknown',
        'physical_density_eligible':coordinates,'note':'标记数量图不是基因覆盖率或测序深度。物理SNP密度图需已明确的参考坐标和配套FAI。'},ensure_ascii=False,indent=2))
    return counts


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);p.add_argument('--coordinates',action='store_true');a=p.parse_args();draw(a.root,a.coordinates)
