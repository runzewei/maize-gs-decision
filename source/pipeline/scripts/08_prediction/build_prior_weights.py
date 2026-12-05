#!/usr/bin/env python3
"""Independent gene list + GFF3 + VCF -> aligned prior marker weights."""
import argparse, gzip, sys
from pathlib import Path
from urllib.parse import unquote
import numpy as np
import pandas as pd
from core import vcf
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--genes',required=True,help='One independent gene ID per line')
p.add_argument('--gff',required=True)
p.add_argument('--vcf',required=True)
p.add_argument('--output',required=True)
p.add_argument('--flank',type=int,default=10000)
p.add_argument('--weight',type=float,default=2.)
a=p.parse_args()
if a.flank<0 or a.weight<=0 or a.weight==1:p.error('flank>=0 and weight positive, unequal to 1')
genes={line.strip() for line in Path(a.genes).read_text().splitlines() if line.strip() and not line.startswith('#')}
intervals={};found=set();op=gzip.open if a.gff.endswith('.gz') else open
with op(a.gff,'rt') as f:
    for line in f:
        if line.startswith('#'):continue
        x=line.rstrip().split('\t')
        if len(x)!=9 or x[2]!='gene':continue
        attr=dict(v.split('=',1) for v in x[8].split(';') if '=' in v)
        ids={unquote(attr.get(k,'')) for k in ['ID','Name','gene_id']}
        hit=ids&genes
        if hit:
            found|=hit;intervals.setdefault(x[0],[]).append((max(1,int(x[3])-a.flank),int(x[4])+a.flank))
missing=genes-found
if missing:raise SystemExit(f'{len(missing)} genes absent from gene records in GFF3; examples={sorted(missing)[:10]}. Normalize gene IDs explicitly.')
_,markers,_=vcf(Path(a.vcf));weights=[]
for marker in markers:
    chrom,pos,_,_=marker.split(':');pos=int(pos)
    weights.append(a.weight if any(lo<=pos<=hi for lo,hi in intervals.get(chrom,[])) else 1.)
if not any(v!=1 for v in weights):raise SystemExit('No prior SNP hits; check exact chromosome labels and coordinates')
Path(a.output).parent.mkdir(parents=True,exist_ok=True)
pd.DataFrame({'marker':markers,'weight':weights}).to_csv(a.output,sep='\t',index=False)
print(f'Wrote {len(markers)} markers; prior hits={sum(v!=1 for v in weights)}; matched genes={len(found)}; flank={a.flank}; output={a.output}',flush=True)
