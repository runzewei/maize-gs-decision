#!/usr/bin/env python3
"""Prepare literal-coded VCF from HapMap without FASTA or strand guessing."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.hapmap import convert

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--output-dir',type=Path,required=True)
    p.add_argument('--coordinate-version',choices=['v3','v4','v5'],required=True,help='User-declared coordinate version, not FASTA-verified alleles')
    p.add_argument('--reference-policy',choices=['compatible','strict'],default='compatible',help='Default: retain literal bases without FASTA; strict: anchor with FASTA')
    p.add_argument('--fasta',type=Path,help='Required only for strict reference anchoring')
    a=p.parse_args();a.output_dir.mkdir(parents=True,exist_ok=True)
    result=convert(a.input,a.output_dir/'genotype.vcf.gz',a.fasta,a.coordinate_version,analysis_mode='reference',reference_policy=a.reference_policy)
    result.update(source_sha256=hashlib.sha256(a.input.read_bytes()).hexdigest(),coordinate_version=a.coordinate_version,
                  coordinate_status='user_declared',note='Default compatible import retains literal bases. REF/ALT are counting labels unless strict FASTA anchoring was explicitly requested. Import VCF/HapMap using the same declared assembly as training.')
    (a.output_dir/'input_manifest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(result,ensure_ascii=False,indent=2))
