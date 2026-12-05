"""Inspect uploaded/registered phenotype parent identities without modifying the data."""
import argparse
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from decision.pedigree import inspect_parents, conflict_tsv


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phenotype',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True,help='新的冲突清单文件；不覆盖已有文件')
    args=parser.parse_args()
    report=inspect_parents(args.phenotype)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8',newline='') as stream:
        stream.write(conflict_tsv(report['conflict_rows']))
    print(json.dumps({'source':str(args.phenotype),'materials':report['material_count'],
                      'conflict_materials':report['conflict_materials'],'conflict_rows':len(report['conflict_rows']),
                      'encoding_warning_rows':len(report['encoding_warnings']),'report':str(args.output),
                      'offspring_ids':list(dict.fromkeys(row['offspring_id'] for row in report['conflict_rows'])),
                      'note':'No input data changed. Resolve identities against the cross map used to generate genotypes.'},ensure_ascii=False,indent=2))
