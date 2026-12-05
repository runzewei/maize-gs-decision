#!/usr/bin/env python3
"""Generate parent/check reports from an existing completed run."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from decision.parent_evidence import generate, read

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',type=Path,required=True)
    p.add_argument('--checks',type=Path)
    p.add_argument('--focus',default='',help='可选：仅在报告中展开指定亲本明细，不改变预测值、排名或全体统计')
    p.add_argument('--fraction',type=float,default=.2)
    p.add_argument('--direction',choices=['higher','lower'],default='higher')
    args=p.parse_args()
    generate(args.run,read(args.checks) if args.checks else None,args.fraction,args.direction,args.focus)
    print(args.run/'results/09_decision_report/parent_report.md')
