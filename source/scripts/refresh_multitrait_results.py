#!/usr/bin/env python3
"""Rebuild per-trait rankings/reports from existing predictions; never retrains."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from decision.ranking import save_rankings
from decision.report import main

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True);p.add_argument('--top-n',type=int,default=20);a=p.parse_args()
    if not 1<=a.top_n<=100:p.error('top-n须为1到100')
    print(save_rankings(a.run,top_n=a.top_n).to_string(index=False))
    main(a.run)
