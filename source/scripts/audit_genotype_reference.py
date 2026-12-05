#!/usr/bin/env python3
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.genotype_audit import compare_exports,audit_reference

if __name__=='__main__':
    p=argparse.ArgumentParser(description='Read-only VCF/HapMap conversion and reference audit; never edits inputs.')
    p.add_argument('--vcf',type=Path);p.add_argument('--hapmap',type=Path);p.add_argument('--fasta',type=Path);p.add_argument('--output',type=Path)
    a=p.parse_args();result={}
    if a.vcf and a.hapmap:result['export_comparison']=compare_exports(a.vcf,a.hapmap)
    if a.fasta:
        for name,file in [('vcf',a.vcf),('hapmap',a.hapmap)]:
            if file:result[name+'_reference']=audit_reference(file,a.fasta)
    if not result:p.error('请提供VCF和HapMap，或提供至少一种基因型和FASTA')
    text=json.dumps(result,ensure_ascii=False,indent=2)
    if a.output:a.output.write_text(text)
    print(text)
